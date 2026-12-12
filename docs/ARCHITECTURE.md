# `TransitPulse Global` — Архитектура проекта

> **Платформа потоковой и исторической аналитики надёжности городского транспорта** на открытых данных `GTFS-Realtime` и `GTFS Static`, спроектированная под локальную разработку на **Mac 16 GB RAM** и последующий перенос на сервер.

---

## 1. Цель и продуктовые сценарии

Картографические сервисы показывают транспорт «в моменте», но не дают исторической аналитики регулярности. `TransitPulse Global` строит единое DWH-ядро, обслуживающее три прикладных сценария:

1. **Пассажиры и арендаторы жилья:** паспорт надёжности маршрутов, фактические интервалы, алерты о сбоях в Telegram-боте и дашборд в Superset.
2. **Перевозчики и город (академический / B2G-сценарий):** аудит выполнения рейсов и регулярности (95–98%) для оценки рисков штрафов по модели брутто-контрактов, поиск «паровозиков» (*bunching*) и узких перегонов.
3. **Ритейл, застройщики и ПВЗ:** REST API (`/location-score`) на базе `PostGIS` — оценка фактической частоты подвоза пассажиров в радиусе 500 м от точки.

---

## 2. Общая архитектура (High-Level)

```mermaid
flowchart LR
    subgraph Sources["Источники (Multi-City)"]
        RT["GTFS-RT (Protobuf, 15-30s polling)"]
        ST["GTFS Static (.zip, daily / ETag)"]
    end

    subgraph Ingest["Ingestion & Buffer"]
        COL["Python Collectors"]
        KAF["Apache Kafka (KRaft)"]
        DLQ["Kafka DLQ (битые/невалидные)"]
    end

    subgraph Lakehouse["Lakehouse (MinIO + Iceberg)"]
        SP["PySpark (availableNow=True)"]
        BR["Iceberg Bronze (raw pings)"]
        SL["Iceberg Silver (clean, dedup)"]
    end

    subgraph DWH["DWH & Serving"]
        TR["Trino + dbt (SCD2 & Kimbal)"]
        PG["PostgreSQL + PostGIS (Serving)"]
    end

    subgraph Consumers["Потребители"]
        SUP["Apache Superset"]
        API["FastAPI (/location-score)"]
        TG["Telegram Bot (alerts)"]
    end

    AF["Apache Airflow + Cosmos"] -.->|orchestrates| SP
    AF -.->|orchestrates| TR
    AF -.->|syncs| PG

    RT --> COL
    ST --> COL
    COL --> KAF
    COL --> DLQ
    KAF --> SP
    SP --> BR --> SL --> TR --> PG
    PG --> SUP
    PG --> API
    PG --> TG
```

---

## 3. Источники данных и стратегия Ingestion

### 3.1. Поддерживаемые города (конфигурируются декларативно)

Подключение нового города не требует правки кода — параметры описываются в `config/cities.yaml` (`gtfs_rt_url`, `gtfs_rt_params`, `gtfs_static_url`, `timezone`, `ca_file`, `bbox`).

| Город | Источник | Формат | Авторизация | Статус / примечание |
|---|---|---|---|---|
| **Санкт-Петербург** (`spb`) | `orgp.spb.ru` | `GTFS-RT` (`internalapi`) + `GTFS Static` | Корневой CA (`certs/Russian_Trusted_CA.pem`) | Подключён в `config/cities.yaml`, работает в пайплайне |
| **Тампере** (`tampere`) | `data.itsfactory.fi` | `GTFS-RT` (Protobuf) + `GTFS Static` | Без ключа | Подключён в `config/cities.yaml`, работает в пайплайне |
| **Прага** (`prague`) | `api.golemio.cz` | `GTFS-RT` + `GTFS Static` | Бесплатный API-ключ (`GOLEMIO_API_KEY`) | В планах (резервный источник) |

### 3.2. Принципы сбора данных
- **Почему `Kafka` здесь нужна:** не для мифического «миллиона событий в секунду», а для **decoupling’а** коллекторов разных городов от тяжёлой обработки, **буферизации** на время перезапуска Spark/Iceberg, **дедупликации** и маршрутизации битых пакетов в **Dead-Letter Queue (`DLQ`)**.
- **Контроль `GTFS-RT` (polling 15–30 сек):**
  - Валидация Protobuf (`gtfs-realtime-bindings`) на стороне коллектора.
  - Проверка координат на физическую адекватность (bounding box города, скорость, timestamp не из далёкого будущего/прошлого).
  - Невалидные записи не роняют пайплайн, а отправляются в `transit.gtfs_rt.dlq` с причиной ошибки (`error_reason`, `raw_payload_b64`).
  - В сообщение добавляются метаданные (`city_id`, `ingested_at_utc`, `feed_timestamp_utc`, `source_hash` для идемпотентности).
- **Контроль `GTFS Static`:**
  - Скачивается по расписанию (раз в сутки/неделю) с проверкой обновлений архива.
  - При переходе на `dbt` каждая новая ревизия справочников будет версионироваться через `SCD2`.

---

## 4. Слои хранения и модель данных

*(Актуальная ER-схема текущей PostgreSQL-базы описана в [docs/schema.dbml](schema.dbml).)*

### 4.1. Топики Apache Kafka (режим KRaft)
- `transit.gtfs_rt.vehicle_positions` — координаты, скорость, курс, `trip_id`, `route_id`, `vehicle_id`.
- `transit.gtfs_rt.trip_updates` — прогнозы прибытия на остановки и отклонения от расписания (*delay*).
- `transit.gtfs_rt.dlq` — битый Protobuf, пустые `vehicle_id`/`trip_id`, GPS-выбросы за пределы города.
- Ключ партиционирования: `city_id:vehicle_id` (или `city_id:route_id`) для сохранения порядка событий по конкретной единице транспорта.

### 4.2. Lakehouse: `MinIO + Apache Iceberg`
- **Bronze (`iceberg.bronze.vehicle_positions_raw`, `trip_updates_raw`):**
  - Append-only сырые события из Kafka, партиционированные по `(city_id, days(feed_timestamp_utc))`.
  - Чтение из Kafka выполняется через `PySpark Structured Streaming` с триггером **`availableNow=True`** по расписанию из Airflow — Spark не держит RAM 24/7.
- **Silver (`iceberg.silver.vehicle_positions`, `gtfs_static_*`):**
  - Дедупликация одинаковых снимков (один и тот же `vehicle_id` с неизменным `feed_timestamp_utc` между опросами).
  - Фильтрация телепортаций/GPS-спайков (скачок > 150 км/ч между соседними точками).
  - Типизация, приведение времени к UTC и локальному времени города.

### 4.3. DWH и Serving: `Trino + dbt` → `PostgreSQL + PostGIS`

Моделирование по **Кимбаллу** с историчностью **`SCD Type 2`** для меняющихся расписаний и трасс маршрутов:

- **Измерения (`Dimensions`):**
  - `dim_city` — метаданные городов, часовые пояса, bounding box.
  - `dim_route_scd2` — маршруты (`route_short_name`, тип транспорта, период действия версии).
  - `dim_stop_scd2` — остановки с `PostGIS` геометрией (`POINT` в `EPSG:4326` и метрическая проекция для радиусов).
  - `dim_trip_schedule_scd2` — плановое расписание (`stop_times`, плановые интервалы).
- **Факты (`Facts`):**
  - `fct_stop_arrival` — привязанное к остановке фактическое прибытие (из `trip_updates` и/или геопривязки `vehicle_positions` к буферу 50 м вокруг остановки), `delay_sec`.
  - `fct_headway_event` — фактический интервал между двумя последовательными машинами одного маршрута и направления на остановке (`actual_headway_sec`, `scheduled_headway_sec`, флаг `is_bunched`).
- **Витрины (`Marts` в `PostgreSQL + PostGIS`):**
  - `mart_route_reliability_daily` — регулярность выполнения рейсов (%), доля опозданий > 5 мин, доля *bunching*, p50/p95 отклонения от графика.
  - `mart_bottleneck_segments` — проблемные перегоны между остановками (медианная скорость vs норматив по часам суток).
  - `mart_location_score` — пространственная сетка (H3 / квадраты) с фактической частотой прибытия транспорта в радиусе 500 м (обслуживает `FastAPI /location-score`).

---

## 5. Оркестрация и качество данных (`Airflow + Astronomer Cosmos`)

**Реализовано в `dags/` (Airflow 2.10.5 `standalone`):**
1. **`transit_processing`** (`0 * * * *`): почасовая нарезка `detect_trips` (окно 3 часа с перекрытием) → `detect_arrivals`.
2. **`gtfs_static_refresh`** (`0 4 * * 1`): еженедельная загрузка `GTFS Static` по всем городам из `config/cities.yaml` → `REFRESH MATERIALIZED VIEW` (`route_tracks` → `route_stops` → `route_headways_plan`).

**Целевое расширение (Lakehouse + dbt):**
3. **`dag_stream_bronze_to_silver`** (каждые 5–10 минут): запуск `PySpark` (`availableNow=True`) для переноса батча из `Kafka` в `Iceberg Bronze → Silver`.
4. **`dag_dwh_marts_build`** (каждые 30–60 минут): запуск `dbt` моделей через `Astronomer Cosmos` (построение фактов/витрин в `Trino` + выгрузка актуальных витрин в `PostgreSQL + PostGIS`).
5. **Data Quality (DQ-гейты):**
   - `dbt tests`: `not_null`, `unique`, `accepted_values`, проверка референсной целостности `trip_id`/`stop_id` и допустимого диапазона `delay_sec`.
   - Проверка свежести источников (*source freshness*): если по городу > 5 минут нет новых сообщений в `Kafka`, триггерится алерт (а не тихая деградация витрин).

---

## 6. Бюджет ресурсов под Mac 16 GB RAM

Локальный `docker-compose.yml` разделён на **профили** (`profiles`), чтобы не запускать всё одновременно без необходимости:

| Профиль | Сервисы | Лимит RAM (ориентир) | Назначение | Статус |
|---|---|---|---|---|
| *(базовый)* | `postgres` (PostGIS 3.4), `kafka` (KRaft, `-Xmx512m`) | ~1.0 GB | БД фактов/витрин и брокер Kafka | Реализовано |
| `ingest` | `collector` (256 MB), `consumer` (256 MB) | ~0.5 GB | Непрерывный сбор `GTFS-RT`, DLQ и запись в Postgres | Реализовано |
| `airflow` | `airflow` (`standalone`, 2 воркера Gunicorn, `mem_limit: 2g`) | ~2.0 GB | Оркестрация `transit_processing` и `gtfs_static_refresh` | Реализовано |
| `lakehouse` | `minio`, `trino` (`-Xmx1536m`), `spark` (`availableNow`) | ~2.5 GB (пик ~4 GB) | Хранение Iceberg и SQL-трансформации | В планах |
| `serving` | `superset`, `fastapi` | ~1.2 GB | Дашборды и API `/location-score` | В планах |
| `monitoring` | `prometheus`, `grafana` | ~0.5 GB | Метрики Kafka, lag, DLQ rate, свежесть фидов | В планах |

> **Правило:** в `v1` не используется отдельный `ClickHouse` — все serving-витрины компактно живут в `PostgreSQL + PostGIS`. `ClickHouse` добавляется только при росте объёмов как отдельный профиль.

---

## 7. Наблюдаемость и DevOps

- **Метрики (`Prometheus + Grafana`):**
  - `collector_poll_duration_seconds`, `collector_http_errors_total` по `city_id`.
  - `collector_dlq_messages_total` по причине отбраковки (`invalid_coords`, `bad_protobuf`, `stale_ts`).
  - `kafka_consumergroup_lag` и свежесть данных (`now() - max(feed_timestamp_utc)`).
- **CI/CD (`GitHub Actions`):**
  - Линтинг (`ruff check`), типизация, unit-тесты парсера Protobuf и логики расчёта `headway`/`bunching` (`pytest` — базовый набор уже реализован в `tests/`).
  - Валидация SQL-моделей (`dbt parse` / `dbt test` на тестовом семпле).
- **Инфраструктура (`Terraform` + `Ansible`):** воспроизводимое развёртывание стека на облачный VPS (минимально 8–16 GB RAM) с секретами через `.env` / GitHub Secrets.

---

## 8. Дорожная карта (Phases)

- **Phase 0 — Source Validation & Contracts *(выполнено)*:**
  - Проверены и подключены `spb` и `tampere` (`GTFS-RT + GTFS Static`), зафиксирован `config/cities.yaml` и multi-city схема в `sql/01_init.sql` (ER-схема в `docs/schema.dbml`).
- **Phase 1 — Ingestion, Processing & Local Airflow *(выполнено)*:**
  - `docker-compose.yml` с профилями `ingest` (`collector`, `consumer` + `Kafka KRaft` + `DLQ`) и `airflow` (`Airflow 2.10.5 standalone`, DAG-и `transit_processing` и `gtfs_static_refresh`).
  - Восстановление рейсов (`fct_trips`), прибытий (`fct_stop_arrivals`), витрины `mart_headways` и `mart_bottleneck_segments`, unit-тесты (`tests/`).
- **Phase 2 — Lakehouse (`Spark + MinIO + Iceberg`):**
  - `PySpark` джоба `availableNow=True`, слои Bronze/Silver, дедупликация и фильтрация GPS-спайков.
- **Phase 3 — DWH (`Trino + dbt + Astronomer Cosmos`):**
  - `SCD2` по `GTFS Static`, `dbt tests`, перенос SQL-витрин в модели dbt и оркестрация через Cosmos.
- **Phase 4 — Serving, Product & Observability:**
  - Дашборды в `Superset`, `FastAPI /location-score`, `Telegram`-алерты, `Grafana`-дашборд мониторинга пайплайна, `Terraform` / `GitHub Actions` CI.
