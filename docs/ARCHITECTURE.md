# `TransitPulse Global` — Архитектура проекта

> **Платформа потоковой и исторической аналитики надёжности городского транспорта** на открытых данных `GTFS-Realtime` и `GTFS Static`, спроектированная под **масштабирование на 10–100+ городов** и локальную разработку на **Mac 16 GB RAM**.

---

## 1. Цель и продуктовые сценарии

Картографические сервисы показывают транспорт «в моменте», но не дают исторической аналитики регулярности. `TransitPulse Global` строит единое Lakehouse/DWH-ядро, обслуживающее три прикладных сценария:

1. **Пассажиры и арендаторы жилья:** паспорт надёжности маршрутов, фактические интервалы, алерты о сбоях в Telegram-боте и дашборд в Superset.
2. **Перевозчики и город (академический / B2G-сценарий):** аудит выполнения рейсов и регулярности (95–98%) для оценки рисков штрафов по модели брутто-контрактов, поиск «паровозиков» (*bunching*) и узких перегонов.
3. **Ритейл, застройщики и ПВЗ:** REST API (`/location-score`) — оценка фактической частоты подвоза пассажиров в радиусе 500 м от точки.

---

## 2. Общая архитектура (High-Level)

```mermaid
flowchart TD
    subgraph Sources["Источники (Multi-City)"]
        RT["GTFS-RT (Protobuf, polling 20s)"]
        ST["GTFS Static (.zip)"]
    end

    subgraph Ingest["Ingestion и буфер"]
        COL["Python Collectors (валидация + DLQ)"]
        KAF["Apache Kafka KRaft"]
        DLQ["Kafka DLQ (битые/невалидные)"]
    end

    subgraph Lakehouse["Lakehouse (MinIO S3 + Apache Iceberg + PySpark)"]
        BR["Bronze: bronze.vehicle_positions_raw (append)"]
        SL["Silver: silver.vehicle_positions, route_tracks, route_stops, gtfs_static.*"]
        FA["Facts: facts.fct_trips, fct_stop_arrivals (applyInPandas + Arrow)"]
        CAT["Iceberg REST Catalog (метаданные в Postgres)"]
    end

    subgraph Serving["Gold DWH и потребители"]
        TR["Trino 468 + dbt-trino (dwh.* и SCD2)"]
        CONS["Superset / FastAPI / Telegram Bot"]
    end

    AF["Apache Airflow (лёгкий оркестратор)"] -.->|"запускает Spark-задачи"| BR
    AF -.->|"запускает Spark-задачи"| FA
    AF -.->|"запускает dbt-trino"| TR

    RT --> COL
    COL --> KAF
    COL --> DLQ
    KAF -->|"Spark availableNow=True"| BR
    BR -->|"Iceberg stream + MERGE (dt pruning)"| SL
    ST -->|"Spark Batch + Shapely"| SL
    SL -->|"Spark applyInPandas"| FA
    FA --> TR --> CONS
    CAT -.->|"управление таблицами"| BR
    CAT -.-> SL
    CAT -.-> FA
    CAT -.-> TR
```

---

## 3. Источники данных и стратегия Ingestion

### 3.1. Поддерживаемые города (конфигурируются декларативно)

Подключение нового города не требует правки кода — параметры описываются в [config/cities.yaml](../config/cities.yaml) (`gtfs_rt_url`, `gtfs_rt_params`, `gtfs_static_url`, `timezone`, `ca_file`, `bbox`).

| Город | Источник | Формат | Авторизация | Статус / примечание |
|---|---|---|---|---|
| **Санкт-Петербург** (`spb`) | `orgp.spb.ru` | `GTFS-RT` (`internalapi`) + `GTFS Static` | Корневой CA (`certs/Russian_Trusted_CA.pem`) | Подключён и работает |
| **Тампере** (`tampere`) | `data.itsfactory.fi` | `GTFS-RT` (Protobuf) + `GTFS Static` | Без ключа | Подключён и работает |
| **Прага** (`prague`) | `api.golemio.cz` | `GTFS-RT` + `GTFS Static` | Бесплатный API-ключ (`GOLEMIO_API_KEY`) | В планах (резервный источник) |

### 3.2. Принципы сбора данных
- **Зачем `Kafka`:** для **decoupling’а** коллекторов от обработки, **буферизации** на время перезапуска Spark/Iceberg, сохранения порядка по ключу `<city_id>:<vehicle_id>` и маршрутизации битых пакетов в **Dead-Letter Queue (`DLQ`)**.
- **Контроль `GTFS-RT` (polling 20 сек):**
  - Проверка обязательных полей (`vehicle_id`, `route_id`), географических границ (`bbox`), скорости (`0..45 м/с`) и актуальности `event_ts`.
  - Невалидные записи не роняют пайплайн, а отправляются в `transit.gtfs_rt.dlq` с кодом причины (`error_reason`).
- **Контроль `GTFS Static`:**
  - Скачивается по расписанию, загружается через Spark в `gtfs_static.*` с атомарной заменой данных по `city_id` (`DELETE ... WHERE city_id = :city_id` + `append`), после чего пересчитываются `silver.route_tracks` и `silver.route_stops`.

---

## 4. Слои хранения и модель данных

*(Историческая ER-схема legacy PostgreSQL-версии сохранена в [docs/schema.dbml](schema.dbml).)*

### 4.1. Топики Apache Kafka (режим KRaft)
- `transit.gtfs_rt.vehicle_positions` — валидированные координаты, скорость, `trip_id`, `route_id`, `vehicle_id`, `event_ts`, `ingested_at`.
- `transit.gtfs_rt.dlq` — отбракованные события с причиной `error_reason`.
- Ключ партиционирования: `<city_id>:<vehicle_id>`.

### 4.2. Lakehouse: `MinIO + Apache Iceberg + PySpark`

Все таблицы хранятся в Parquet поверх MinIO S3 (`warehouse`) под управлением `tabulario/iceberg-rest:1.6.0` (каталог `JdbcCatalog` в Postgres):

- **Bronze (`iceberg.bronze.vehicle_positions_raw`):**
  - Append-only сырые события из Kafka, партиционированные по `(city_id, dt)` (UTC).
  - Чтение из Kafka выполняется отдельным `Structured Streaming` с `trigger(availableNow=True)` и собственным чекпоинтом (`data/checkpoints/kafka_to_bronze`).
- **Silver (`iceberg.silver.vehicle_positions`, `route_tracks`, `route_stops`, `gtfs_static.*`):**
  - `silver.vehicle_positions` читает новые снимки напрямую из `bronze.vehicle_positions_raw` (независимо от Kafka, со своим чекпоинтом `data/checkpoints/bronze_to_silver`), фильтрует битые поля, дедуплицирует по `(city_id, vehicle_id, event_ts)` и сливает через `MERGE INTO` с *partition pruning* (`target.city_id = source.city_id AND target.dt = source.dt`).
  - `silver.route_tracks` и `silver.route_stops` строятся распределённо в Spark (`applyInPandas` + Apache Arrow + `Shapely`) без `.collect()` на драйвер.
- **Facts (`iceberg.facts.fct_trips`, `iceberg.facts.fct_stop_arrivals`):**
  - Партиционированы по `(city_id, dt)`.
  - `detect_trips.py` выделяет завершённые рейсы параллельно по `(city_id, route_id, vehicle_id)` через `applyInPandas` и сливает через `MERGE INTO` с `dt` pruning.
  - `detect_arrivals.py` отбирает необработанные рейсы (`left_anti`), ограничивает окно чтения пингов по `(min_dt..max_end_dt)` и интерполирует прибытия параллельно по `(city_id, route_id, direction_id, trip_dt)`.

### 4.3. Gold DWH и Serving: `Trino + dbt-trino`

- **Trino 468** ([config/trino/catalog/iceberg.properties](../config/trino/catalog/iceberg.properties)) выступает единым SQL-движком для аналитики и `dbt-trino`:
  - `snapshots/` — SCD Type 2 по меняющимся маршрутам, остановкам и плановым интервалам;
  - `dwh.mart_headways` — фактические интервалы, сравнение с планом, *bunching* и срывы интервалов;
  - `dwh.mart_bottleneck_segments` — узкие перегоны между остановками по медианной скорости.

---

## 5. Оркестрация и качество данных

- **Тонкий Airflow без Spark внутри ([Dockerfile.airflow](../Dockerfile.airflow), [src/lakehouse/airflow_runner.py](../src/lakehouse/airflow_runner.py)):**
  - В образе Airflow установлены только `docker` SDK и `dbt-trino` (без Java и PySpark);
  - Spark-задачи запускаются в выделенном контейнере `transit_spark` с трансляцией логов в UI Airflow, а витрины и тесты качества (`dbt build`) выполняются через `dbt-trino`.
- **Реализованные DAG-и (`dags/`):**
  1. `lakehouse_bronze_silver` (`*/5 * * * *`) — `kafka_to_bronze >> bronze_to_silver`;
  2. `transit_processing` (`0 * * * *`) — `detect_trips >> detect_arrivals >> build_dbt_marts`;
  3. `gtfs_static_refresh` (`0 4 * * 1`) — `sync_gtfs_static >> run_dbt_build`.

---

## 6. Бюджет ресурсов под Mac 16 GB RAM

В [docker-compose.yml](../docker-compose.yml) основной стек запускается одной командой (`docker compose up -d`), а будущие необязательные слои (`serving`, `monitoring`) будут подключаться отдельно:

| Слой / профиль | Сервисы | Лимит RAM (ориентир) | Назначение | Статус |
|---|---|---|---|---|
| *(основной стек)* | `postgres`, `kafka`, `collector` (256 MB) | ~1.2 GB | Метаданные Iceberg, брокер Kafka и сбор `GTFS-RT` | Реализовано |
| *(основной стек)* | `minio`, `minio-init`, `iceberg-rest` (512 MB), `trino` (2 GB), `spark` (3 GB) | ~3.0–5.0 GB | S3-хранилище, Iceberg REST, SQL-движок и Spark-обработка | Реализовано |
| *(основной стек)* | `airflow` (`standalone`, `mem_limit: 2g`) | ~2.0 GB | Оркестрация всех DAG-ов и `dbt-trino` | Реализовано |
| `serving` | `superset`, `fastapi` | ~1.2 GB | Дашборды и API `/location-score` | В планах |
| `monitoring` | `prometheus`, `grafana` | ~0.5 GB | Метрики Kafka, lag, DLQ rate, свежесть фидов | В планах |

---

## 7. Наблюдаемость и DevOps

- **CI/CD (`GitHub Actions`, [.github/workflows/ci.yml](../.github/workflows/ci.yml)):**
  - Линтинг (`ruff check src tests dags`), unit-тесты (`pytest`), проверка SQL-моделей (`dbt parse`).
- **Планируемые улучшения:** `Prometheus + Grafana`, `Terraform + Ansible` для развёртывания на облачный сервер.

---

## 8. Дорожная карта (Phases)

- **Phase 0–1 — Source Validation, Kafka Ingestion & Legacy Postgres DWH *(выполнено)*:**
  - Подключены `spb` и `tampere`, Kafka KRaft + DLQ, базовый пайплайн и тесты.
- **Phase 2 — Lakehouse Core (`MinIO + Iceberg + PySpark + Trino`) *(выполнено)*:**
  - Разделённые `availableNow=True` стримы `Kafka → Bronze` и `Bronze → Silver` (с `dt` pruning), распределённые `route_geometry`, `detect_trips`, `detect_arrivals` через `applyInPandas` + Apache Arrow, партиционирование `facts` по `(city_id, dt)`, Trino 468.
- **Phase 3 — Gold DWH & Decoupled Orchestration *(выполнено)*:**
  - Перевод `dbt` на `dbt-trino`, обновление DAG-ов Airflow без Spark внутри Airflow и удаление legacy Postgres DWH кода.
- **Phase 4 — Serving, Product & Observability:**
  - `Superset`, `FastAPI /location-score`, `Telegram`-алерты, `Prometheus + Grafana`, `Terraform`.
