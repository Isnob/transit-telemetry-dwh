# `TransitPulse Global` — Архитектура проекта

> **Платформа потоковой и исторической аналитики надёжности городского транспорта** на открытых данных `GTFS-Realtime` и `GTFS Static`, спроектированная под **масштабирование на 10–100+ городов** и локальную разработку на **Mac 16 GB RAM**.

---

## 1. Цель и продуктовые сценарии

Картографические сервисы показывают транспорт «в моменте», но не дают исторической аналитики регулярности. `TransitPulse Global` строит единое Lakehouse/DWH-ядро и продуктовый веб-интерфейс, обслуживающие четыре прикладных сценария:

1. **Пассажиры и транспортные аналитики:** паспорт надёжности маршрутов (AWT/SWT/EWT, Headway CV, Reliability Score 0–100), 1D-профиль накопления «паровозиков» вдоль маршрута (`0% → 100%`) и почасовой пульс сети.
2. **Город и планировщики инфраструктуры:** карта узких перегонов с разделением на **хронические предсказуемые заторы** (высокий `TTI`, низкий `BTI` → кандидат на выделенную полосу / TSP) и **нестабильные узлы** (высокий `BTI` → всплески задержек и буферизация расписания).
3. **Перевозчики и B2G-аудит (брутто-контракты):** оценка регулярности по реальным перевозчикам (`operators.csv` для СПб, `Nysse` для Тампере) с динамическим порогом SLA и классификацией штрафных рисков.
4. **Ритейл, застройщики и ПВЗ:** REST API **`/api/v1/location-score`** и интерактивный пространственный скоринг доступности с дедупликацией маршрутов, коэффициентом уличной сети `×1.25` и разрывом *«Бумажный транспорт vs Факт»*.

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
        KAF["Apache Kafka KRaft"]
        DLQ["Kafka DLQ (битые/невалидные)"]
    end

    subgraph Lakehouse["Lakehouse (MinIO S3 + Apache Iceberg + PySpark)"]
        BR["Bronze: bronze.vehicle_positions_raw (append)"]
        SL["Silver: silver.vehicle_positions, route_tracks, route_stops, gtfs_static.*"]
        FA["Facts: facts.fct_trips, fct_stop_arrivals (applyInPandas + Arrow)"]
        CAT["Iceberg REST Catalog (метаданные в Postgres)"]
    end

    subgraph Serving["Gold DWH и продукт"]
        TR["Trino 468 + dbt-trino (9 витрин dwh.* и SCD2)"]
        API["FastAPI Analytics API + Trino Repository"]
        UI["React + TypeScript + Leaflet + Recharts SPA (:8000)"]
    end

    AF["Apache Airflow 2.10.5 (тонкий оркестратор)"] -.->|"docker exec → transit_spark"| BR
    AF -.->|"docker exec → transit_spark"| FA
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

### 3.1. Защита от ловушек транспортной аналитики

- **Проблема отсутствующего `frequencies.csv`:** в Тампере файл `frequencies.csv` полностью отсутствует, а в Санкт-Петербурге покрывает лишь 357 из 548 маршрутов (65%). В [dbt/models/staging/route_headways_plan.sql](../dbt/models/staging/route_headways_plan.sql) реализован **гибридный план**: приоритетно используются `frequencies`, а для всех непокрытых маршрутов плановые интервалы выводятся из первых отправлений рейсов в `stop_times` (в один агрегационный проход `MIN(departure_time)` на рейс, чтобы не перегружать 2 GB RAM Trino).
- **Пост-полуночные GTFS-времена (`24:00–28:59`):** все временные окна нормализуются в секунды суток `[0..86400)` с аккуратным разбиением переходов через полночь и последующей агрегацией, сохраняя уникальность ключей для SCD2-снапшота `snap_route_headways_plan`.
- **Исключение парадокса смешивания дисперсий в EWT:** формула теории восстановления $AWT = \frac{\sum h^2}{2 \sum h}$ корректна только внутри однородного страта. Смешивание разных маршрутов (4 мин и 40 мин) или пиковых и ночных часов искусственно завышает $AWT$ в 2–3 раза. Поэтому все витрины (`mart_route_reliability`, `mart_city_daily_kpis`, `mart_operator_sla`, `mart_stop_accessibility`) рассчитывают $AWT / SWT / EWT$ **стратифицированно по `(route_id, direction_id, time_band)`** и агрегируют вверх с весами по числу наблюдений, причём $EWT = AWT_{\text{matched}} - SWT$ считается строго apples-to-apples на подмножестве интервалов с известным расписанием.
- **Кольцевые маршруты в 1D-линеаризации:** на замкнутых маршрутах (33 маршрута в СПб) старт и финиш совпадают физически, поэтому `Shapely.project` сбрасывает координату с `~0.92` сразу в `0.00`. В [src/utils.py](../src/utils.py) добавлена геометрическая детекция `is_closed_loop` (`< 250 м` между концами), а `DirectionTracker` в [src/detect_trips.py](../src/detect_trips.py) распознаёт легитимное замыкание круга (`max_pos >= 0.85` → `pos <= 0.05`), сохраняя фильтр телепортов для ранних скачков.
- **Защита от двойного учёта в `/location-score`:** если 2–3 последовательные остановки одного маршрута попали в радиус 500 м, их частоты не суммируются — вклад маршрута дедуплицируется по максимальному весу ближайшей остановки $w(d) = \max(0, 1 - (d/R)^{1.5})$, а пешее время учитывает коэффициент непрямолинейности уличной сети `×1.25` при скорости 75 м/мин (4.5 км/ч).
- **Отсечка ложных сегментов и ночных разрывов:** `mart_headways` маркирует ночные перерывы (`is_service_break`) и фильтрует артефакты повторного проезда одного борта `< 180с`; `mart_bottleneck_segments` требует строго смежных остановок (`stop_rank_diff = 1`) и физически допустимых скоростей (`0.5..90 км/ч`).

---

## 4. Слои хранения и Serving

- **Bronze / Silver / Facts (Iceberg + PySpark):** модули `src/produce_vehicles.py`, `src/gtfs_static.py`, `src/bronze_silver.py`, `src/route_geometry.py`, `src/detect_trips.py`, `src/detect_arrivals.py`.
- **Gold DWH (`dbt-trino`):**
  - `staging/`: `route_tracks`, `route_stops`, `route_catalog`, `route_headways_plan`;
  - `marts/`: `mart_headways`, `mart_route_reliability`, `mart_route_stop_profile`, `mart_bottleneck_segments`, `mart_hourly_performance`, `mart_city_daily_kpis`, `mart_stop_accessibility`, `mart_operator_sla`, `mart_pipeline_health`;
  - `snapshots/`: SCD2 `snap_routes`, `snap_stops`, `snap_route_headways_plan`.
- **Оркестрация (`dags/`):** тонкий `Airflow 2.10.5` (`dags/_runner.py`) без JVM/Spark внутри, стримит логи из `transit_spark` и `dbt_venv` напрямую в Airflow (в `docker-compose.yml` заданы `DBT_TARGET_PATH=/tmp/dbt_target` и `DBT_LOG_PATH=/tmp/dbt_logs` для изоляции артефактов и логов dbt от bind mount `./dbt`):
  1. `lakehouse_bronze_silver` (`*/5 * * * *`) — `kafka_to_bronze >> bronze_to_silver`;
  2. `transit_processing` (`0 * * * *`) — `detect_trips >> detect_arrivals >> build_dbt_marts`;
  3. `gtfs_static_refresh` (`0 4 * * 1`) — `sync_gtfs_static >> run_dbt_build`.
- **Serving & Web (`src/api/` + `web/`):**
  - Один легковесный контейнер `transit_web` (`Dockerfile.web`, `mem_limit: 256m`) собирает React/TypeScript SPA на этапе build и раздаёт его вместе с FastAPI v2.1.0 (`src/api/app.py`, 9 эндпоинтов `/api/v1/*`) на порту `8000`.
  - Параметризованный `TrinoAnalyticsRepository` использует ограниченный `TTLCache` (`maxsize=256`, `ttl=30s`, `cachetools` с локальным fallback), нормализацию `Decimal -> float` и обработку HTTP 503 (`RepositoryUnavailableError`) при перезапуске Trino.
  - Фронтенд выполнен в стиле **Material 3 Expressive** (`web/src/index.css`: тональные поверхности, цветовые темы по секциям, spring/calm motion), с URL-роутером `web/src/lib/router.ts` (`/:city/:section` и query-фильтры) и интерактивными графиками с плавным pan/zoom (`HourlyPulseChart`, `DailyTrendChart`, `useSmoothViewport.ts`).
  - Тюнинг Trino 468 под Mac 16 GB RAM вынесен в `config/trino/jvm.config` (`-Xmx1024M`, `MaxDirectMemorySize=256M`, `MaxMetaspaceSize=256M`, `-Xss512k`), `config/trino/config.properties` (`query.max-memory=640MB`, `task.concurrency=4`, `http-server.threads.max=40`) и `MALLOC_ARENA_MAX=2` в `docker-compose.yml`.

---

## 5. Бюджет ресурсов под Mac 16 GB RAM

| Сервисы | Лимит RAM | Назначение |
|---|---|---|
| `postgres`, `kafka` (`-Xmx512m`), `collector` (`256m`) | ~1.2 GB | Метаданные Iceberg, брокер Kafka KRaft и сбор `GTFS-RT` |
| `minio`, `iceberg-rest` (`512m`), `trino` (`3g`, `-Xmx1024M`), `spark` (`3g`) | ~4.0–5.5 GB | S3-хранилище, REST Catalog, SQL-движок и батчевый Spark |
| `airflow` (`standalone`, `2g`) | ~2.0 GB | Оркестрация DAG-ов и запуск `dbt-trino` |
| `web` (`FastAPI + React SPA`, `256m`) | ~0.2 GB | Продуктовый веб-интерфейс и REST API `/api/v1/*` |

---

## 6. Качество и CI/CD

В [.github/workflows/ci.yml](../.github/workflows/ci.yml) настроены 4 независимые проверки:
1. `ruff check src tests dags` — строгий линтинг Python;
2. `pytest -v` — 55 тестов (конфиг, валидация и парсинг Protobuf, 1D-геометрия и кольца, интерполяция, математика EWT/Location Score и все эндпоинты FastAPI);
3. `dbt parse` — валидация 13 моделей, 3 снапшотов, 17 источников и 97 тестов качества данных;
4. `npm run typecheck && npm run build` — строгая проверка TypeScript (`strict: true`) и сборка Vite-бандла.
