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
    PG["PostgreSQL + PostGIS (01_init.sql + 02_views.sql)"]
    TRIPS["detect_trips (fct_trips)"]
    ARR["detect_arrivals (fct_stop_arrivals)"]
    MARTS["SQL-витрины (03_marts.sql)"]
    AF["Apache Airflow 2.10.5 (dags/)"]

    CFG --> PROD
    CFG --> ST
    RT --> PROD --> KAF --> CONS --> PG
    ST -->|"gtfs_static + REFRESH MV"| PG
    PG --> TRIPS --> ARR --> MARTS
    AF -.->|"еженедельно"| ST
    AF -.->|"каждый час"| TRIPS
    AF -.->|"после detect_trips"| ARR
```

### Реализованные компоненты

- **Инфраструктура и контейнеризация (`docker-compose.yml`, `Dockerfile`, `Dockerfile.airflow`, `config/cities.yaml`):**
  - Базовые сервисы: `PostgreSQL 16 + PostGIS 3.4` (`transit_postgres`, том `pg_data`, `healthcheck`) и `Apache Kafka 3.9.0` в режиме **KRaft** без Zookeeper (`transit_kafka`, том `kafka_data`, `-Xmx512m`, `healthcheck`, раздельные listener'ы `INTERNAL://kafka:29092` и `EXTERNAL://localhost:9092`).
  - Профиль `ingest`: контейнеры `collector` (`produce_vehicles`) и `consumer` (`consume_vehicles`), оба с `mem_limit: 256m`.
  - Профиль `airflow`: `Apache Airflow 2.10.5` (`Dockerfile.airflow`, режим `standalone`, 2 воркера Gunicorn, `mem_limit: 2g`, том `airflow_logs`).
  - Декларативный мультигород в `config/cities.yaml` и `src/config.py`: подключены **Санкт-Петербург (`spb`)** и **Тампере (`tampere`)** с индивидуальными URL, `bbox`, `timezone` и CA-сертификатами.
- **Ingestion (`src/ingestion/`):**
  - `gtfs_static.py` — загрузка справочников GTFS Static по всем городам из `config/cities.yaml` в PostgreSQL через `COPY` + расчёт `stops.geom` и заполнение `cities`.
  - `produce_vehicles.py` — опрос `GTFS-RT` каждые 20 сек по настроенным городам, валидация (`missing_ids`, `out_of_bbox`, `invalid_speed`, `invalid_timestamp`), партиционирование по ключу `<city_id>:<vehicle_id>`, маршрутизация валидных событий в `transit.gtfs_rt.vehicle_positions`, битых — в `transit.gtfs_rt.dlq`.
  - `consume_vehicles.py` — чтение батчами до 500 сообщений, запись в `vehicle_positions` через `executemany`, ручной `consumer.commit()` (`enable.auto.commit=False`) строго после коммита транзакции в PostgreSQL.
- **SQL-слой (`sql/`, ER-схема в [docs/schema.dbml](docs/schema.dbml)):**
  - `01_init.sql` — multi-city схема с `city_id` и таблицей `cities`, сырые таблицы GTFS Static, `vehicle_positions`, таблицы фактов (`fct_trips`, `fct_stop_arrivals`) и композитные B-tree индексы.
  - `02_views.sql` — `MATERIALIZED VIEW`: `route_tracks` (линии маршрутов + `GIST`-индекс), `route_stops` (позиции остановок `0.0..1.0`), `route_headways_plan` (плановые интервалы из `frequencies` в разрезе `service_id`).
  - `03_marts.sql` — `mart_headways` (фактический и плановый интервал с учётом `calendar`, `calendar_dates` и локальной `timezone` города, `is_bunched` `< 0.5x` и `is_gap` `> 1.5x`) и `mart_bottleneck_segments` (медианное время и скорость на перегонах).
- **Processing и оркестрация (`src/processing/`, `dags/`):**
  - `detect_trips.py` — нарезка пингов на рейсы по всем городам и маршрутам (включая кольцевые с одним `direction_id`), адаптивный порог длительности по длине трека, планарный фильтр `ST_DWithin(geom, ..., 0.0015)`, идемпотентная вставка `ON CONFLICT DO NOTHING`, флаги `--route` и `--since-hours`.
  - `detect_arrivals.py` — инкрементальная интерполяция прибытий на остановки для необработанных рейсов (`NOT EXISTS`).
  - `dags/transit_processing.py` — почасовой DAG (`0 * * * *`): `detect_trips` (окно 3 часа с перекрытием) → `detect_arrivals`.
  - `dags/gtfs_static_refresh.py` — еженедельный DAG (`0 4 * * 1`): обновление GTFS Static по всем городам → `REFRESH MATERIALIZED VIEW` (`route_tracks` → `route_stops` → `route_headways_plan`).
- **Тесты (`tests/`):**
  - Unit-тесты на `pytest`: `test_config.py`, `test_ingestion.py`, `test_processing.py`.

### Быстрый запуск

```bash
# 1. Базовая инфраструктура (Postgres + Kafka)
docker compose up -d postgres kafka
uv pip install -r requirements.txt

# 2. Инициализация схемы, справочников и витрин
docker exec -i transit_postgres psql -U transit -d transit_dwh < sql/01_init.sql
.venv/bin/python -m src.ingestion.gtfs_static
docker exec -i transit_postgres psql -U transit -d transit_dwh < sql/02_views.sql
docker exec -i transit_postgres psql -U transit -d transit_dwh < sql/03_marts.sql

# 3. Стриминг в контейнерах (профиль ingest)
docker compose --profile ingest up -d --build
# остановка только стриминга без остановки Postgres/Kafka:
# docker compose stop collector consumer

# 4. Оркестрация в Airflow (профиль airflow, UI на http://localhost:8080)
docker compose --profile airflow up -d --build
docker exec transit_airflow cat /opt/airflow/standalone_admin_password.txt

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
- **DWH:** `Trino + dbt` (`SCD Type 2` для версионирования расписаний и трасс `GTFS Static`, `dbt tests` на целостность и свежесть данных, интеграция с Airflow через `Astronomer Cosmos`).

### Serving, Наблюдаемость и DevOps
- `FastAPI` (`/location-score` поверх `PostGIS`) и дашборды в `Apache Superset`.
- Метрики `Prometheus + Grafana` (`collector_dlq_messages_total`, lag консьюмера, свежесть фида).
- CI (`GitHub Actions`: `ruff`, `pytest`, `dbt parse`) и выкладка на сервер (`Terraform / Ansible`) для сбора данных 24/7.
