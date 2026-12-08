# TransitPulse

## 1. Идея

Картографические сервисы показывают транспорт только «в моменте», но не дают исторической аналитики регулярности. Цель проекта — построить потоково-исторический DWH-пайплайн на открытых данных `GTFS-Realtime` и `GTFS Static`, который по сырым GPS-пингам восстанавливает:

- **фактические рейсы** (в условиях, когда в фиде СПб у 100% пингов `trip_id = NULL`, на конечных GPS дрожит, а глушилки уводят координаты на десятки километров);
- **фактические прибытия на каждую остановку** и реальные интервалы движения (*headway*) в сравнении с планом;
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
    RT["GTFS-RT Protobuf (orgp.spb.ru)"]
    ST["GTFS Static ZIP (расписания, остановки, треки)"]
    PROD["src.ingestion.produce_vehicles (валидация + DLQ)"]
    KAF["Apache Kafka KRaft (vehicle_positions / dlq)"]
    CONS["src.ingestion.consume_vehicles (батчи в БД)"]
    PG["PostgreSQL + PostGIS (01_init.sql + 02_views.sql)"]
    TRIPS["src.processing.detect_trips (fct_trips)"]
    ARR["src.processing.detect_arrivals (fct_stop_arrivals)"]
    MARTS["SQL-витрины (03_marts.sql)"]
    MAP["src.analytics.build_map (output/transit_map.html)"]

    RT --> PROD --> KAF --> CONS --> PG
    ST -->|"src.ingestion.gtfs_static"| PG
    PG --> TRIPS --> ARR --> MARTS --> MAP
```

### Реализованные компоненты

- **Инфраструктура (`docker-compose.yml`, `src/config.py`):**
  - `PostgreSQL 16 + PostGIS 3.4` (`transit_postgres`, том `pg_data`).
  - `Apache Kafka 3.9.0` в режиме **KRaft** без Zookeeper (`transit_kafka`, том `kafka_data`, `-Xmx512m`, раздельные listener'ы `INTERNAL://kafka:29092` и `EXTERNAL://localhost:9092`).
- **Ingestion (`src/ingestion/`):**
  - `gtfs_static.py` — загрузка справочников GTFS Static в PostgreSQL через `COPY` + расчёт `stops.geom`.
  - `produce_vehicles.py` — опрос `GTFS-RT` каждые 20 сек, валидация (`missing_ids`, `out_of_bbox`, `invalid_speed`, `invalid_timestamp`), партиционирование по ключу `spb:<vehicle_id>`, маршрутизация валидных событий в `transit.gtfs_rt.vehicle_positions`, битых — в `transit.gtfs_rt.dlq`.
  - `consume_vehicles.py` — чтение батчами до 500 сообщений, запись в `vehicle_positions` через `executemany`, ручной `consumer.commit()` (`enable.auto.commit=False`) строго после коммита транзакции в PostgreSQL.
- **SQL-слой (`sql/`):**
  - `01_init.sql` — таблицы сырых данных, фактов (`fct_trips`, `fct_stop_arrivals`) и композитные B-tree индексы на `vehicle_positions`.
  - `02_views.sql` — `MATERIALIZED VIEW`: `route_tracks` (линии маршрутов + `GIST`-индекс), `route_stops` (позиции остановок `0.0..1.0`), `route_headways_plan` (плановые интервалы из `frequencies`).
  - `03_marts.sql` — `mart_headways` (фактический и плановый интервал, относительный `is_bunched` `< 0.5x` и `is_gap` `> 1.5x`) и `mart_bottleneck_segments` (медианное время и скорость на перегонах).
- **Processing и аналитика (`src/processing/`, `src/analytics/`):**
  - `detect_trips.py` — нарезка пингов на рейсы по всем маршрутам (включая кольцевые с одним `direction_id`), адаптивный порог длительности по длине трека, планарный фильтр `ST_DWithin(geom, ..., 0.0015)`, идемпотентная вставка `ON CONFLICT DO NOTHING`, флаги `--route` и `--since-hours`.
  - `detect_arrivals.py` — инкрементальная интерполяция прибытий на остановки для необработанных рейсов (`NOT EXISTS`).
  - `build_map.py` — генератор автономной Leaflet-карты `output/transit_map.html` (4 слоя: пинги, интенсивность движения, средняя скорость, *bunching* по остановкам с реальной геометрией дорог через `ST_LineSubstring`).

### Быстрый запуск

```bash
docker compose up -d postgres kafka
uv pip install -r requirements.txt

docker exec -i transit_postgres psql -U transit -d transit_dwh < sql/01_init.sql
.venv/bin/python -m src.ingestion.gtfs_static
docker exec -i transit_postgres psql -U transit -d transit_dwh < sql/02_views.sql
docker exec -i transit_postgres psql -U transit -d transit_dwh < sql/03_marts.sql

.venv/bin/python -m src.ingestion.produce_vehicles   # терминал 1
.venv/bin/python -m src.ingestion.consume_vehicles   # терминал 2

.venv/bin/python -m src.processing.detect_trips
.venv/bin/python -m src.processing.detect_arrivals
.venv/bin/python -m src.analytics.build_map
```

---

## 3. Что осталось

### Контейнеризация и Ingestion
- Добавить `healthcheck` для `kafka` в `docker-compose.yml`, перевести `collector` на работу с Kafka и добавить сервис `consumer` (разбить сервисы на `profiles` под бюджет Mac 16 GB RAM).
- Вынести параметры источников в декларативный `config/cities.yaml` и подключить второй город (Тампере / Прага).

### Обработка и качество данных
- Обработка неполных рейсов (`partial_start`, `incomplete_gap`), чтобы обрывы на середине маршрута не завышали `actual_headway_sec`.
- Unit-тесты (`pytest`) на `DirectionTracker`, `validate_ping`, `parse_message` и `interpolate_arrivals`.

### Lakehouse, DWH и Оркестрация (целевая архитектура в [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md))
- **Lakehouse:** `MinIO + Apache Iceberg + PySpark` (`availableNow=True`) для слоёв Bronze / Silver.
- **DWH:** `Trino + dbt` (`SCD Type 2` для версионирования расписаний и трасс `GTFS Static`, `dbt tests` на целостность и свежесть данных).
- **Оркестрация:** `Apache Airflow + Astronomer Cosmos` для регулярного запуска `gtfs_static` → `detect_trips` → `detect_arrivals` → витрины.

### Serving, Наблюдаемость и DevOps
- `FastAPI` (`/location-score` поверх `PostGIS`) и дашборды в `Apache Superset`.
- Метрики `Prometheus + Grafana` (`collector_dlq_messages_total`, lag консьюмера, свежесть фида).
- CI (`GitHub Actions`: `ruff`, `pytest`, `dbt parse`) и выкладка на сервер (`Terraform / Ansible`) для сбора данных 24/7.
