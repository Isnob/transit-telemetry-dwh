# TransitPulse

## 1. Идея

Картографические сервисы показывают транспорт только «в моменте», но не дают исторической аналитики регулярности. Цель проекта — построить потоково-исторический multi-city Lakehouse и DWH-пайплайн на открытых данных `GTFS-Realtime` и `GTFS Static`, который по сырым GPS-пингам восстанавливает:

- **фактические рейсы** (включая фиды вроде СПб, где у 100% пингов `trip_id = NULL`, на конечных GPS дрожит, а глушилки уводят координаты на десятки километров);
- **фактические прибытия на каждую остановку** и реальные интервалы движения (*headway*) в сравнении с планом с учётом календаря расписаний и часового пояса города;
- **«паровозики» (*bunching*)**, срывы интервалов (*gaps*) и узкие перегоны по скорости.

### Ключевой инженерный подход
Вся пространственная задача сведена к **1D-линейке (`0.0 .. 1.0`)**:
1. **Apache Spark + Shapely (`applyInPandas` + Apache Arrow)** распределённо строит 1D-треки маршрутов (`route_tracks`), проецирует остановки (`route_stops`) и GPS-пинги на линию маршрута с отсечкой выбросов вне коридора (`0.0015°`).
2. **State machine и линейная интерполяция** внутри Spark-воркеров по 1D-координате выделяют полные рейсы (гистерезис на конечных `0.03 -> 0.95`, отсечка телепортов и пауз > 20 мин) и восстанавливают время прохождения каждой остановки.
3. **Trino + dbt** поверх таблиц Apache Iceberg (слой `dwh` / Gold) через оконные функции (`LAG`) считают фактические интервалы, *bunching* и скорость перегонов.

---

## 2. Что есть сейчас

Проект находится в поэтапном переезде с PostgreSQL/PostGIS на стек **MinIO + Apache Iceberg + PySpark + Trino** (слои Bronze, Silver, `gtfs_static`, `facts` и Trino уже переведены; переключение `dbt` на `dbt-trino` и обновление DAG-ов Airflow — следующий этап).

### Текущая схема пайплайна

```mermaid
flowchart TD
    CFG["config/cities.yaml (spb, tampere)"]
    RT["GTFS-RT Protobuf"]
    ST["GTFS Static ZIP (gtfs_static.py)"]
    PROD["collector: produce_vehicles (валидация + DLQ)"]
    KAF["Apache Kafka KRaft (vehicle_positions / dlq)"]
    BR["PySpark: --step bronze (Iceberg bronze.vehicle_positions_raw)"]
    SL["PySpark: --step silver (Iceberg silver.vehicle_positions)"]
    RG["PySpark + Shapely: route_geometry (silver.route_tracks / route_stops)"]
    TRIPS["PySpark + Arrow: detect_trips (facts.fct_trips)"]
    ARR["PySpark + Arrow: detect_arrivals (facts.fct_stop_arrivals)"]
    TRINO["Trino 468 (SQL поверх Iceberg в MinIO)"]
    PG["PostgreSQL + PostGIS (каталог Iceberg REST + legacy dbt/Airflow)"]

    CFG --> PROD
    CFG --> ST
    RT --> PROD --> KAF
    KAF -->|"availableNow=True"| BR
    BR -->|"Iceberg stream + MERGE INTO (dt pruning)"| SL
    ST -->|"Iceberg gtfs_static"| RG
    SL --> TRIPS
    RG --> TRIPS --> ARR
    BR -.-> TRINO
    SL -.-> TRINO
    ARR -.-> TRINO
    PG -.->|"JdbcCatalog (метаданные Iceberg)"| BR
```

### Реализованные компоненты

- **Инфраструктура и конфигурация (`docker-compose.yml`, `.env.example`, `src/config.py`, `config/`):**
  - Единый строгий подход к конфигурации:
    - в `docker-compose.yml` логины, пароли и порты БД/MinIO защищены через `:?set ... in .env`, а несекретные имена (`KAFKA_TOPIC_*`, `MINIO_BUCKET`) имеют дефолты `:-`;
    - в `src/config.py` нет захардкоженных дефолтов — настройки читаются лениво функциями `get_db_params()`, `get_kafka_config()`, `get_lakehouse_config()`, `get_trino_config()`, чтобы unit-тесты и сервисы без `.env` не падали при импорте.
  - Базовые сервисы: `PostgreSQL 16 + PostGIS 3.4` (`transit_postgres`, том `pg_data`), `Apache Kafka 3.9.0` в режиме **KRaft** без Zookeeper (`transit_kafka`, том `kafka_data`, `-Xmx512m`).
  - Профиль `lakehouse`:
    - **MinIO** (`pgsty/minio:RELEASE.2026-08-04T00-00-00Z`) + `minio-init` (`pgsty/mc:RELEASE.2026-12-07T07-00-00Z`) — S3-совместимое хранилище (порты `9000` API / `9001` Web UI, бакет `warehouse`);
    - **Iceberg REST Catalog** (`tabulario/iceberg-rest:1.6.0`, порт `8181`) с хранением метаданных каталога в Postgres (`JdbcCatalog`) и файлов в MinIO (`S3FileIO`);
    - **Trino 468** (`trinodb/trino:468`, порт `8081:8080`, каталог [config/trino/catalog/iceberg.properties](config/trino/catalog/iceberg.properties) с `${ENV:...}`);
    - **PySpark 3.5.3** ([Dockerfile.spark](Dockerfile.spark), [requirements-lakehouse.txt](requirements-lakehouse.txt)) — предзагруженные JAR-ы для Iceberg 1.6.1, Kafka, S3A, плюс `pandas`, `pyarrow`, `shapely`.
  - Профиль `ingest`: `collector` (`produce_vehicles`) и legacy-`consumer` (`consume_vehicles`).
  - Профиль `airflow`: `Apache Airflow 2.10.5` (`Dockerfile.airflow`, пока на legacy `dbt-postgres`).
  - Декларативный мультигород в [config/cities.yaml](config/cities.yaml): подключены **Санкт-Петербург (`spb`)** и **Тампере (`tampere`)**.
- **Ingestion и Lakehouse Bronze/Silver (`src/ingestion/`, `src/lakehouse/`):**
  - `produce_vehicles.py` — опрос `GTFS-RT` каждые 20 сек, валидация (`missing_ids`, `out_of_bbox`, `invalid_speed`, `invalid_timestamp`), маршрутизация валидных пингов в `transit.gtfs_rt.vehicle_positions`, битых — в `transit.gtfs_rt.dlq`.
  - `spark_session.py` — создание `SparkSession` с Iceberg REST, S3A, Apache Arrow и `UTC` таймзоной сессии; инициализация схем (`gtfs_static`, `bronze`, `silver`, `facts`, `dwh`, `snapshots`).
  - `bronze_silver.py` — два **независимых** `Structured Streaming` (`availableNow=True`) со своими чекпоинтами (`--step bronze`, `--step silver`, или `--step all` в одной сессии):
    - `Kafka → Bronze`: нативный append-стрим в `bronze.vehicle_positions_raw` (`PARTITIONED BY (city_id, dt)`);
    - `Bronze → Silver`: инкрементальное чтение снимков Iceberg Bronze (без обращения к Kafka) и `MERGE INTO` в `silver.vehicle_positions` с *partition pruning* (`target.city_id = source.city_id AND target.dt = source.dt`).
  - `gtfs_static.py` + `geometry.py` + `route_geometry.py` — загрузка GTFS Static CSV в Iceberg (`gtfs_static.*`) и распределённый пересчёт `silver.route_tracks` / `silver.route_stops` через `applyInPandas`.
- **Обработка фактов (`src/processing/`):**
  - `detect_trips.py` — распределённая нарезка пингов на рейсы (`groupBy(city_id, route_id, vehicle_id).applyInPandas`), запись в `facts.fct_trips` (`PARTITIONED BY (city_id, dt)`), детерминированный `make_trip_id`, `MERGE INTO` с `dt` pruning.
  - `detect_arrivals.py` — инкрементальный отбор необработанных рейсов (`left_anti`), *partition pruning* по `(min_dt..max_end_dt)` при чтении пингов, распределённая интерполяция через `applyInPandas` и `MERGE INTO` в `facts.fct_stop_arrivals` (`PARTITIONED BY (city_id, dt)`).
- **Тесты и CI (`tests/`, `.github/workflows/ci.yml`):**
  - Unit-тесты на `pytest`: `test_config.py`, `test_ingestion.py`, `test_processing.py`, `test_lakehouse.py`.
  - В CI запускаются `ruff check`, `pytest` и `dbt parse`.

### Быстрый запуск Lakehouse-стека

```bash
# 1. Настроить .env (см. .env.example) и поднять базовые + Lakehouse сервисы
cp .env.example .env
docker compose --profile lakehouse up -d --build

# 2. Загрузить справочники GTFS Static и геометрию маршрутов в Iceberg
docker compose --profile lakehouse exec spark python -m src.ingestion.gtfs_static

# 3. Запустить сбор GPS-пингов в Kafka и прогнать Bronze -> Silver
docker compose --profile ingest up -d collector
docker compose --profile lakehouse exec spark python -m src.lakehouse.bronze_silver --step bronze
docker compose --profile lakehouse exec spark python -m src.lakehouse.bronze_silver --step silver

# 4. Восстановить рейсы и прибытия на остановки (facts)
docker compose --profile lakehouse exec spark python -m src.processing.detect_trips --since-hours 3
docker compose --profile lakehouse exec spark python -m src.processing.detect_arrivals

# 5. Проверить данные SQL-запросом через Trino (UI на http://localhost:8081)
docker compose --profile lakehouse exec trino trino --catalog iceberg --schema facts --execute "SELECT city_id, count(*) FROM fct_trips GROUP BY 1"
```

*(Веб-консоль MinIO доступна на `http://localhost:9001`, Trino UI — на `http://localhost:8081`.)*

---

## 3. Что осталось

### Завершение переезда на Lakehouse (Шаг 5)
- **Gold-слой (`dbt-trino`):** перевести модели, снимки SCD2 (`snapshots`) и тесты из `dbt/` на адаптер `dbt-trino` поверх Iceberg (`dwh.*`).
- **Оркестрация Airflow:** переключить DAG-и (`lakehouse_bronze_silver`, `gtfs_static_refresh`, `transit_processing`) так, чтобы лёгкий контейнер Airflow запускал задачи в выделенном Spark-контейнере и `dbt-trino` без установки Java/Spark внутрь Airflow.
- Удаление или архивация legacy Postgres-кода (`sql/`, `consumer` в `legacy-pg`).

### Обработка и качество данных
- Обработка неполных рейсов (`partial_start`, `incomplete_gap`), чтобы обрывы на середине маршрута не завышали `actual_headway_sec`.
- Расчёт отклонения от точного расписания по времени прибытия (`stop_times`) для маршрутов без интервального расписания (`frequencies`).
- Добавление `dbt source freshness` в Iceberg/Trino.

### Serving, Наблюдаемость и DevOps
- `FastAPI` (`/location-score`) и дашборды в `Apache Superset`.
- Метрики `Prometheus + Grafana` (`collector_dlq_messages_total`, lag консьюмера, свежесть фида).
- Автоматизация выкладки (`Terraform / Ansible`) для сбора данных 24/7.
