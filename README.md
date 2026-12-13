# TransitPulse

## 1. Идея

Картографические сервисы показывают транспорт только «в моменте», но не дают исторической аналитики регулярности. Цель проекта — построить потоково-исторический multi-city DWH-пайплайн на открытых данных `GTFS-Realtime` и `GTFS Static`, который по сырым GPS-пингам восстанавливает:

- **фактические рейсы** (включая фиды вроде СПб, где у 100% пингов `trip_id = NULL`, на конечных GPS дрожит, а глушилки уводят координаты на десятки километров);
- **фактические прибытия на каждую остановку** и реальные интервалы движения (*headway*) в сравнении с планом с учётом календаря расписаний и часового пояса города;
- **«паровозики» (*bunching*)**, срывы интервалов (*gaps*) и узкие перегоны по скорости.

### Ключевой инженерный подход
Вместо сложной 2D-геометрии в цикле Python вся задача сведена к **1D-линейке (`0.0 .. 1.0`)**:
1. **PostGIS** проецирует точки остановок и GPS-пинги на нормализованную линию маршрута (`ST_LineLocatePoint`), отсекая выбросы вне коридора маршрута (`ST_DWithin`).
2. **Python** по 1D-координате выделяет полные рейсы (гистерезис на конечных `0.03 -> 0.95`, отсечка телепортов и пауз > 20 мин) и линейно интерполирует время прохождения каждой остановки.
3. **SQL-витрины** поверх готовых прибытий через оконные функции (`LAG`) считают интервалы, *bunching* и скорость перегонов.

---

## 2. Что есть сейчас

### Текущая схема пайплайна

```mermaid
flowchart TD
    CFG["config/cities.yaml (spb, tampere)"]
    RT["GTFS-RT Protobuf"]
    ST["GTFS Static ZIP (расписания, остановки, треки)"]
    PROD["collector: produce_vehicles (валидация + DLQ)"]
    KAF["Apache Kafka KRaft (vehicle_positions / dlq)"]
    CONS["consumer: consume_vehicles (батчи в БД)"]
    PG["PostgreSQL + PostGIS (01_init.sql)"]
    TRIPS["detect_trips (fct_trips)"]
    ARR["detect_arrivals (fct_stop_arrivals)"]
    DBT["dbt (snapshots, staging, marts, tests)"]
    AF["Apache Airflow 2.10.5 (dags/)"]

    CFG --> PROD
    CFG --> ST
    RT --> PROD --> KAF --> CONS --> PG
    ST -->|"gtfs_static"| PG
    PG --> TRIPS --> ARR --> DBT
    ST -->|"dbt build"| DBT
    AF -.->|"еженедельно"| ST
    AF -.->|"каждый час"| TRIPS
    AF -.->|"после detect_trips"| ARR
```

### Реализованные компоненты

- **Инфраструктура и контейнеризация (`docker-compose.yml`, `.env.example`, `Dockerfile`, `Dockerfile.airflow`, `config/cities.yaml`):**
  - Конфигурация через `.env` (шаблон в `.env.example`): `docker-compose.yml` требует обязательного задания `POSTGRES_*`, а `src/config.py` подгружает `.env` при локальном запуске без перезаписи переменных окружения контейнера.
  - Базовые сервисы: `PostgreSQL 16 + PostGIS 3.4` (`transit_postgres`, том `pg_data`, `healthcheck`) и `Apache Kafka 3.9.0` в режиме **KRaft** без Zookeeper (`transit_kafka`, том `kafka_data`, `-Xmx512m`, `healthcheck`, раздельные listener'ы `INTERNAL://kafka:29092` и `EXTERNAL://localhost:9092`).
  - Профиль `ingest`: контейнеры `collector` (`produce_vehicles`) и `consumer` (`consume_vehicles`), оба с `mem_limit: 256m`.
  - Профиль `airflow`: `Apache Airflow 2.10.5` (`Dockerfile.airflow` с установленным `dbt-postgres`, режим `standalone`, 2 воркера Gunicorn, `mem_limit: 2g`, том `airflow_logs`, монтирование `./dbt`).
  - Декларативный мультигород в `config/cities.yaml` и `src/config.py`: подключены **Санкт-Петербург (`spb`)** и **Тампере (`tampere`)** с индивидуальными URL, `bbox`, `timezone` и CA-сертификатами.
- **Ingestion (`src/ingestion/`):**
  - `gtfs_static.py` — загрузка справочников GTFS Static по всем городам из `config/cities.yaml` в PostgreSQL через `COPY` + расчёт `stops.geom` и заполнение `cities`.
  - `produce_vehicles.py` — опрос `GTFS-RT` каждые 20 сек по настроенным городам, валидация (`missing_ids`, `out_of_bbox`, `invalid_speed`, `invalid_timestamp`), партиционирование по ключу `<city_id>:<vehicle_id>`, маршрутизация валидных событий в `transit.gtfs_rt.vehicle_positions`, битых — в `transit.gtfs_rt.dlq`.
  - `consume_vehicles.py` — чтение батчами до 500 сообщений, запись в `vehicle_positions` через `executemany`, ручной `consumer.commit()` (`enable.auto.commit=False`) строго после коммита транзакции в PostgreSQL.
- **SQL и dbt-слой (`sql/`, `dbt/`, ER-схема в [docs/schema.dbml](docs/schema.dbml)):**
  - `sql/01_init.sql` — multi-city DDL-схема: `cities`, сырые таблицы GTFS Static, `vehicle_positions`, таблицы фактов (`fct_trips`, `fct_stop_arrivals`) с `PK`/`FK` и композитными B-tree индексами.
  - `dbt/models/staging/` — физические таблицы (`materialized: table`) с индексами: `route_tracks` (линии маршрутов + `GIST`-индекс), `route_stops` (позиции остановок `0.0..1.0`), `route_headways_plan` (плановые интервалы из `frequencies` в разрезе `service_id`).
  - `dbt/models/marts/` — витрины (`materialized: view`): `mart_headways` (фактический и плановый интервал с учётом `calendar`, `calendar_dates` и `cities.timezone`, флаги `is_bunched` и `is_gap`) и `mart_bottleneck_segments` (медианное время и скорость на перегонах).
  - `dbt/snapshots/` — SCD Type 2 снимки истории в схеме `snapshots`: `snap_routes`, `snap_stops`, `snap_route_headways_plan`.
  - Тесты качества данных (`dbt/models/sources.yml`, `schema.yml`, `dbt/tests/`): `not_null` на таблицы без DDL-ограничений (`stop_times`, `frequencies`, `shapes`) и выходные модели, а также кастомные SQL-проверки (`assert_positive_headways`, `assert_valid_track_length`, `assert_valid_stop_pos_range`).
- **Processing и оркестрация (`src/processing/`, `dags/`):**
  - `detect_trips.py` — нарезка пингов на рейсы по всем городам и маршрутам (включая кольцевые с одним `direction_id`), адаптивный порог длительности по длине трека, планарный фильтр `ST_DWithin(geom, ..., 0.0015)`, идемпотентная вставка `ON CONFLICT DO NOTHING`, флаги `--route` и `--since-hours`.
  - `detect_arrivals.py` — инкрементальная интерполяция прибытий на остановки для необработанных рейсов (`NOT EXISTS`).
  - `dags/transit_processing.py` — почасовой DAG (`0 * * * *`): `detect_trips` (окно 3 часа с перекрытием) → `detect_arrivals`.
  - `dags/gtfs_static_refresh.py` — еженедельный DAG (`0 4 * * 1`): обновление GTFS Static по всем городам → `dbt build` (пересборка `staging` и `marts`, обновление SCD2-снимков `snapshots` и прогон автотестов).
- **Тесты (`tests/`):**
  - Unit-тесты на `pytest`: `test_config.py`, `test_ingestion.py`, `test_processing.py`.

### Быстрый запуск

```bash
# 1. Конфигурация окружения и базовая инфраструктура (Postgres + Kafka)
cp .env.example .env
docker compose up -d postgres kafka
uv pip install -r requirements.txt

# 2. Инициализация схемы, справочников и dbt-слоя
docker exec -i transit_postgres psql -U transit -d transit_dwh < sql/01_init.sql
.venv/bin/python -m src.ingestion.gtfs_static

# 3. Стриминг в контейнерах (профиль ingest)
docker compose --profile ingest up -d --build
# остановка только стриминга без остановки Postgres/Kafka:
# docker compose stop collector consumer

# 4. Оркестрация в Airflow (профиль airflow, UI на http://localhost:8080)
docker compose --profile airflow up -d --build
docker exec transit_airflow cat /opt/airflow/standalone_admin_password.txt
# первичная сборка моделей, снимков и тестов dbt внутри контейнера Airflow:
docker exec transit_airflow /opt/airflow/dbt_venv/bin/dbt build --project-dir /opt/airflow/app/dbt --profiles-dir /opt/airflow/app/dbt

# 5. Ручной запуск обработки и unit-тесты
.venv/bin/python -m src.processing.detect_trips --since-hours 3
.venv/bin/python -m src.processing.detect_arrivals
.venv/bin/python -m pytest -v
```

---

## 3. Что осталось

### Обработка и качество данных
- Обработка неполных рейсов (`partial_start`, `incomplete_gap`), чтобы обрывы на середине маршрута не завышали `actual_headway_sec`.
- Расчёт отклонения от точного расписания по конкретному времени прибытия на остановку (по данным `stop_times`, для маршрутов без интервального расписания `frequencies`) и, при необходимости, версионирование `stop_times`.

### Lakehouse и DWH (целевая архитектура в [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md))
- **Lakehouse:** `MinIO + Apache Iceberg + PySpark` (`availableNow=True`) для слоёв Bronze / Silver.
- **DWH:** перевод `dbt` с Postgres на `Trino + Iceberg`, интеграция с Airflow через `Astronomer Cosmos` и добавление `dbt source freshness`.

### Serving, Наблюдаемость и DevOps
- `FastAPI` (`/location-score` поверх `PostGIS`) и дашборды в `Apache Superset`.
- Метрики `Prometheus + Grafana` (`collector_dlq_messages_total`, lag консьюмера, свежесть фида).
- CI (`GitHub Actions`: `ruff`, `pytest`, `dbt parse`) и выкладка на сервер (`Terraform / Ansible`) для сбора данных 24/7.
