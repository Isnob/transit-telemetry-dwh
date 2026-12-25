# `TransitPulse Global` — Архитектура проекта

> **Платформа потоковой и исторической аналитики надёжности городского транспорта** на открытых данных `GTFS-Realtime` и `GTFS Static`, спроектированная под **масштабирование на 10–100+ городов** и стабильную работу на одном сервере / локальной машине с Docker Compose.

---

## 1. Цель и продуктовые сценарии

Картографические сервисы показывают транспорт «в моменте», но не дают исторической аналитики регулярности. `TransitPulse Global` строит единое Lakehouse/DWH-ядро и продуктовый веб-интерфейс, обслуживающие пять прикладных сценариев:

1. **Пассажиры и транспортные аналитики (маршруты):** паспорт надёжности каждого направления (AWT/SWT/EWT, Headway CV, Reliability Score 0–100), реальная трасса на карте, 1D-профиль накопления «паровозиков» вдоль маршрута (`0% → 100%`) и почасовой пульс сети.
2. **Аналитика остановочных пунктов и ТПУ (остановки и направления):** реестр всех платформ города (наблюдаемых и полных из GTFS) и паспорт каждой остановки — пиковая/дневная/средняя частота прибытий (`ТС/ч`, факт vs расписание), группировка потока по **конечным направлениям (коридорам)**, 24-часовой профиль прибытий и ожидания, а также переключение на соседние и противоположные платформы узла.
3. **Город и планировщики инфраструктуры:** карта узких перегонов с разделением на **хронические предсказуемые заторы** (высокий `TTI`, низкий `BTI` → кандидат на выделенную полосу / TSP) и **нестабильные узлы** (высокий `BTI` → всплески задержек и буферизация расписания).
4. **Перевозчики и B2G-аудит (брутто-контракты):** оценка регулярности по реальным перевозчикам (`operators.csv` для СПб, `Nysse` для Тампере) с динамическим порогом SLA и классификацией штрафных рисков.
5. **Ритейл, застройщики и ПВЗ:** REST API **`/api/v1/location-score`** и интерактивный пространственный скоринг доступности с дедупликацией маршрутов, коэффициентом уличной сети `×1.25` и разрывом *«Бумажный транспорт vs Факт»*.

---

## 2. Общая архитектура (High-Level)

```mermaid
flowchart TD
    subgraph Sources["Источники (Multi-City)"]
        RT["GTFS-RT (Protobuf, polling 20s)"]
        ST["GTFS Static (.zip + operators.csv)"]
    end

    subgraph Ingest["Ingestion и буфер"]
        COL["Python Collectors (валидация + DLQ)"]
        KAF["Apache Kafka 3.9 KRaft"]
        DLQ["Kafka DLQ (битые/невалидные)"]
    end

    subgraph Lakehouse["Lakehouse (MinIO S3 + Apache Iceberg 1.6 + PySpark 3.5)"]
        BR["Bronze: bronze.vehicle_positions_raw (append)"]
        SL["Silver: silver.vehicle_positions, route_tracks, route_stops, gtfs_static"]
        FA["Facts: facts.fct_trips, fct_stop_arrivals (applyInPandas + Arrow)"]
        CAT["Iceberg REST Catalog (метаданные в Postgres)"]
    end

    subgraph Serving["Gold DWH и продукт"]
        TR["Trino 468 + dbt-trino (9 витрин, incremental mart_headways, SCD2)"]
        API["FastAPI v2.2 Analytics API + Trino Repository"]
        UI["React 19 + TypeScript + Leaflet + Recharts SPA (:8000)"]
    end

    AF["Apache Airflow 2.10.5 (тонкий оркестратор)"] -.->|"docker exec -> transit_spark"| BR
    AF -.->|"docker exec -> transit_spark"| FA
    AF -.->|"dbt build"| TR

    RT --> COL
    COL --> KAF
    COL --> DLQ
    KAF -->|"Spark availableNow=True"| BR
    BR -->|"Iceberg stream + MERGE (dt pruning)"| SL
    ST -->|"Spark Batch + Shapely"| SL
    SL -->|"Spark applyInPandas"| FA
    FA --> TR --> API --> UI
    CAT -.-> BR
    CAT -.-> SL
    CAT -.-> FA
    CAT -.-> TR
```

---

## 3. Инженерные решения и критический аудит

### 3.1. Защита от ловушек геометрии и транспортной аналитики

- **Изотропная 1D-проекция на северных широтах (`MetricTrack`):** на широтах СПб и Тампере (`60°–61.5° N`) один градус долготы вдвое короче градуса широты (`cos(60°) ≈ 0.5`). В [src/utils.py](../src/utils.py) введена локально изотропная проекция `MetricTrack` (масштабирование долготы на `cos(lat_mid)`), благодаря чему коридор отсечки `MAX_DIST_DEG = 0.0015` (~167 м) и расчёт относительных позиций `stop_pos` одинаковы во всех направлениях.
- **Монотонная проекция остановок и fallback без `shapes.txt`:** `project_stops_along_track` гарантирует строгую монотонность `0 <= p_0 <= p_1 <= ... <= 1` на петлях и ответвлениях трассы; в [src/route_geometry.py](../src/route_geometry.py) при отсутствии `shapes.txt` трасса синтезируется по координатам упорядоченных остановок, а основная трасса направления (`is_primary` в [route_tracks.sql](../dbt/models/staging/route_tracks.sql)) выбирается по числу плановых рейсов (`trips_cnt DESC`), затем по длине (`length_m DESC`).
- **Кольцевые маршруты в 1D-линеаризации:** на замкнутых маршрутах старт и финиш физически совпадают, поэтому `Shapely.project` сбрасывает координату с `~0.92` сразу в `0.00`. Геометрический детектор `is_closed_loop` (`< 250 м` между концами) в [src/utils.py](../src/utils.py) позволяет `DirectionTracker` ([src/detect_trips.py](../src/detect_trips.py)) и `interpolate_arrivals` ([src/detect_arrivals.py](../src/detect_arrivals.py)) корректно замыкать круги (`>= 0.85 → <= 0.05`) и интерполировать финальные остановки, не ослабляя фильтр телепортов.
- **Гибридный план расписания (`frequencies` + `stop_times`):** в Тампере `frequencies.csv` отсутствует полностью, а в СПб покрывает ~65% маршрутов. В [route_headways_plan.sql](../dbt/models/staging/route_headways_plan.sql) приоритетно используются `frequencies`, а для остальных маршрутов плановые интервалы выводятся из первых отправлений рейсов в `stop_times` с нормализацией пост-полуночных GTFS-окон (`24:00–28:59`) в сутки `[0..86400)`.
- **Исключение парадокса смешивания дисперсий в EWT:** формула теории восстановления $AWT = \frac{\sum h^2}{2 \sum h}$ корректна только внутри однородного страта. Все витрины (`mart_route_reliability`, `mart_city_daily_kpis`, `mart_operator_sla`, `mart_stop_accessibility`) рассчитывают $AWT / SWT / EWT$ **стратифицированно по `(route_id, direction_id, time_band)`** и агрегируют вверх с весами по числу наблюдений, причём $EWT = AWT_{\text{matched}} - SWT$ считается строго apples-to-apples на подмножестве интервалов с известным расписанием.
- **Монотонность квантилей перегонов:** в [mart_bottleneck_segments.sql](../dbt/models/marts/mart_bottleneck_segments.sql) при расчёте приближённых квантилей `approx_percentile` (t-digest) явно гарантируется `P15 <= P50 <= P90`, отсекаются несмежные остановки (`stop_rank_diff = 1`) и физически невозможные скорости (`0.5..90 км/ч`).
- **Защита от двойного учёта в `/location-score` и на двунаправленных платформах:** в [src/api/metrics.py](../src/api/metrics.py) вклад маршрута в радиусе дедуплицируется по максимальному весу ближайшей остановки $w(d) = \max(0, 1 - (d/R)^{1.5})$ с учётом коэффициента уличной сети `×1.25` (75 м/мин) и точного разбора компактной строки `route_supply_encoded` из `mart_stop_accessibility`.

### 3.2. Инкрементальная материализация `mart_headways` в Trino + Apache Iceberg

Главная таблица интервалов [mart_headways.sql](../dbt/models/marts/mart_headways.sql) (2.3+ млн строк) переведена с полного пересчёта (`table`) на инкрементальную материализацию с партиционированием Iceberg `ARRAY['city_id', 'service_date']`:

- **Почему кастомная стратегия `partition_overwrite`, а не встроенная `delete+insert`:** встроенный `delete+insert` в `dbt-trino` генерирует `DELETE FROM target WHERE EXISTS (SELECT 1 FROM tmp ...)`. Из-за подзапроса Trino Iceberg не может выполнить metadata-only drop партиций — он создаёт position-delete файлы на каждом часовом прогоне (тысячи лишних файлов за месяц) и оставляет «призрачные» строки, если за какую-то дату в окне не осталось записей.
- **Как работает [dbt/macros/incremental_partition_overwrite.sql](../dbt/macros/incremental_partition_overwrite.sql):**
  1. `dbt-trino` сначала полностью материализует временную таблицу `mart_headways__dbt_tmp` (при ошибке или OOM целевая таблица остаётся нетронутой).
  2. Вычисляются per-city водяные знаки `MAX(service_date) - lookback_days` (по умолчанию `mart_headways_lookback_days = 1`, т.е. вчера + сегодня). При чтении `fct_stop_arrivals` используется статический partition pruning по `(city_id, dt)` с **+1 буферным UTC-днём** для корректного `LAG(arrival_ts)` на границе полуночи и DST; новые города подгружаются целиком автоматически.
  3. Выполняется статический `DELETE FROM target WHERE (city_id = '...' AND service_date >= '...')` — на партиционированной таблице Iceberg Trino выполняет мгновенное удаление по метаданным (**0** position-delete файлов), после чего вставляет пересчитанные партиции из `tmp`.
- **Один `Window`-оператор вместо двух:** CTE `observed_dates` читает уникальные даты напрямую из `fct_stop_arrivals` (а не из `arrivals_prepared`), что сократило количество тяжёлых `Window`-операторов (`LAG` / `ROW_NUMBER`) в плане Trino с 2 до 1.
- **Лимит открытых партиций:** в [config/trino/catalog/iceberg.properties](../config/trino/catalog/iceberg.properties) добавлено `iceberg.max-partitions-per-writer=500` (по умолчанию в Trino 468 — `100`), чтобы первичный `--full-refresh` на сотни дней × несколько городов не упирался в `ICEBERG_TOO_MANY_OPEN_PARTITIONS`.

---

## 4. Слои хранения и Serving

- **Bronze / Silver / Facts (Iceberg + PySpark):** `src/produce_vehicles.py` (GTFS-RT + DLQ + обработка `ProtobufDecodeError`), `src/gtfs_static.py`, `src/bronze_silver.py`, `src/route_geometry.py`, `src/detect_trips.py`, `src/detect_arrivals.py`. Общий SSL-helper `build_ssl_verify` вынесен в `src/config.py`.
- **Gold DWH (`dbt-trino`):**
  - `macros/`: `incremental_partition_overwrite.sql`;
  - `staging/` (4 view): `route_tracks`, `route_stops`, `route_catalog`, `route_headways_plan`;
  - `marts/` (9 таблиц): `mart_headways` (**incremental**), `mart_route_reliability`, `mart_route_stop_profile`, `mart_bottleneck_segments`, `mart_hourly_performance`, `mart_city_daily_kpis`, `mart_stop_accessibility`, `mart_operator_sla`, `mart_pipeline_health`;
  - `snapshots/` (3 SCD2): `snap_routes`, `snap_stops`, `snap_route_headways_plan`.
- **Оркестрация (`dags/`):** тонкий `Airflow 2.10.5` (`dags/_runner.py`) без JVM/Spark внутри, стримит логи из `transit_spark` и `dbt_venv` напрямую в Airflow (`DBT_TARGET_PATH=/tmp/dbt_target`, `DBT_LOG_PATH=/tmp/dbt_logs` изолируют артефакты dbt от bind mount `./dbt`):
  1. `lakehouse_bronze_silver` (`*/5 * * * *`) — `kafka_to_bronze >> bronze_to_silver`;
  2. `transit_processing` (`0 * * * *`) — `detect_trips >> detect_arrivals >> build_dbt_marts` (`dbt build --select staging marts assert_feed_freshness`);
  3. `gtfs_static_refresh` (`0 4 * * 1`) — `sync_gtfs_static >> run_dbt_build`.
- **Serving & Web (`src/api/` + `web/`):**
  - Один легковесный контейнер `transit_web` (`Dockerfile.web`, `mem_limit: 256m`) собирает React/TypeScript SPA на этапе build и раздаёт его вместе с FastAPI v2.2.0 (`src/api/app.py`, 11 эндпоинтов `/api/v1/*`) на порту `8000`.
  - Модуль `src/api/helpers.py` объединяет общие SQL-фрагменты (`sql_renewal_wait`, `sql_ewt`, `sql_wavg`, `sql_merge_csv`, `sql_page`), форматирование паспортов остановок/маршрутов, 24-часовой профиль и ограниченный `TTLCache`.
  - `TrinoAnalyticsRepository` (`src/api/repository.py`) использует параметризованные запросы, `TTLCache` (`maxsize=256`, `ttl=30s`), кеширование общегородской нормировки `city_hour_days` между кликами по остановкам, нормализацию `Decimal -> float` и обработку HTTP 503 (`RepositoryUnavailableError`).
  - Фронтенд выполнен в стиле **Material 3 Expressive** (`web/src/index.css`) с URL-роутером `web/src/lib/router.ts`, декомпозированными представлениями (`RouteDetailView.tsx`, `StopDetailView.tsx`, `StopMap.tsx`, `PaginationBar.tsx`) и защитой от гонок запросов (`AbortController`, `useDebouncedValue`).
  - Тюнинг Trino 468 вынесен в [config/trino/jvm.config](../config/trino/jvm.config) (`-Xms1G`, `-Xmx2G`, `MaxDirectMemorySize=256M`, `MaxMetaspaceSize=256M`, `-Xss512k`), [config/trino/config.properties](../config/trino/config.properties) (`query.max-memory=1GB`, `query.max-memory-per-node=1GB`, `memory.heap-headroom-per-node=512MB`, `task.concurrency=4`, `http-server.threads.max=40`), [config/trino/catalog/iceberg.properties](../config/trino/catalog/iceberg.properties) (`iceberg.max-partitions-per-writer=500`) и `MALLOC_ARENA_MAX=2` в [docker-compose.yml](../docker-compose.yml).

---

## 5. Бюджет ресурсов (Docker Compose)

| Сервисы | Лимит RAM | Назначение |
|---|---|---|
| `postgres`, `kafka` (`-Xmx512m`), `collector` (`256m`) | ~1.2 GB | Метаданные Iceberg, брокер Kafka KRaft и сбор `GTFS-RT` |
| `minio`, `iceberg-rest` (`512m`), `trino` (`4g`, `-Xmx2G`), `spark` (`3g`, `init: true`) | ~5.0–7.5 GB | S3-хранилище, REST Catalog, SQL-движок и батчевый Spark |
| `airflow` (`standalone`, `3g`, `workers=1`, `nofile=65536`) | ~2.0–3.0 GB | Оркестрация DAG-ов и запуск `dbt-trino` |
| `web` (`FastAPI + React SPA`, `256m`) | ~0.2 GB | Продуктовый веб-интерфейс и REST API `/api/v1/*` |

---

## 6. Качество и CI/CD

В [.github/workflows/ci.yml](../.github/workflows/ci.yml) настроены 4 независимые проверки (репозиторий использует `GIT_DEFAULT_HASH: sha256`):
1. `ruff check src tests dags` — строгий линтинг Python;
2. `pytest -v` — 64 теста (конфиг, валидация и парсинг Protobuf, изотропная 1D-геометрия и кольца, интерполяция, математика EWT/Location Score, статистика остановок, инварианты Trino SQL и все эндпоинты FastAPI);
3. `dbt parse` — валидация 13 моделей, 3 снапшотов, 17 источников, макросов и 103 тестов качества данных;
4. `npm run typecheck && npm run build` — строгая проверка TypeScript (`strict: true`) и сборка Vite-бандла.
