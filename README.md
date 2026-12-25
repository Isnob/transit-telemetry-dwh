<div align="center">

<img src="docs/assets/banner.gif" alt="TransitPulse — Multi-City Transit Telemetry Lakehouse & DWH" width="640" />

<br />
<br />

<img src="docs/assets/stack-badges.png" alt="Python 3.12 · PySpark 3.5.3 · Apache Iceberg 1.6 · Kafka 3.9 KRaft · Trino 468 · dbt-trino · Airflow 2.10.5 · FastAPI · React" width="100%" />

<br />
<br />

<p>
  <strong>Потоково-исторический multi-city Lakehouse, DWH и аналитическая веб-платформа на открытых данных GTFS-Realtime и GTFS Static.</strong><br />
  Восстанавливает фактические рейсы (включая кольцевые), прибытия на остановки, статистику каждой платформы по направлениям, избыточное ожидание пассажиров (<em>EWT</em>), «паровозики» (<em>bunching</em>), заторы (<em>TTI / BTI</em>), аудит брутто-контрактов и пространственный скоринг <code>/location-score</code>.
</p>

<p>
  <a href="#о-проекте">О проекте</a> ·
  <a href="#веб-интерфейс-и-скриншоты">Интерфейс</a> ·
  <a href="#ключевой-инженерный-подход-1d-линейка">1D-алгоритм</a> ·
  <a href="#аналитика-и-витрины-gold-dwh">Витрины DWH</a> ·
  <a href="#архитектура-lakehouse">Архитектура</a> ·
  <a href="#быстрый-запуск">Быстрый запуск</a>
</p>

</div>

---

## О проекте

Картографические сервисы показывают транспорт «в моменте», оставляя за кадром историческую аналитику регулярности. **TransitPulse** строит единое Lakehouse/DWH-ядро (спроектированное под масштабирование на десятки городов и локальный/серверный запуск в Docker Compose) и продуктовый аналитический веб-интерфейс поверх него:

- **Фактические рейсы (вкл. кольцевые и маршруты без `shapes.txt`)** — работает даже на «грязных» фидах вроде Санкт-Петербурга, где у 100% пингов `trip_id = NULL`, на конечных GPS дрожит, а глушилки уводят координаты на десятки километров. Использует локально изотропную проекцию `MetricTrack` (масштабирование долготы на `cos(lat)`), автоматически определяет замкнутые кольцевые трассы (`< 250 м` между стартом и финишем) и корректно замыкает круги без ложных телепортов.
- **Гибридный план расписания (`frequencies` + `stop_times`)** — закрывает 100% городов без `frequencies.csv` (например, Тампере) и ~35% маршрутов Санкт-Петербурга, нормализуя пост-полуночные GTFS-окна (`24:00–28:59`) в сутки `[0..86400)`.
- **Инкрементальный Iceberg DWH (`partition_overwrite`)** — главная таблица интервалов `mart_headways` партиционирована по `(city_id, service_date)` и пересчитывает только окно последних дней (`mart_headways_lookback_days`) с metadata-only удалением партиций в Trino 468 (**0** position-delete файлов, один `Window`-оператор в плане, кратное снижение пиковой RAM).
- **Транспортная инженерия уровня TfL / TCQSM** — стратифицированное избыточное ожидание (**AWT / SWT / EWT** по теории восстановления), прозрачный 4-компонентный **Reliability Score (0–100)**, статистика каждой остановки по направлениям и часам суток, индексы заторов **TTI / BTI** на соседних перегонах, аудит перевозчиков по брутто-контрактам и пространственный скоринг **`/api/v1/location-score`** с дедупликацией маршрутов и оценкой разрыва «бумажный транспорт vs факт».

---

## Веб-интерфейс и скриншоты

Поверх Gold DWH работает **FastAPI v2.2.0 + React 19 + TypeScript + Tailwind + Leaflet + Recharts** (`src/api/` + `web/`) с интерфейсом в стиле **Material 3 Expressive** (адаптивные цветовые темы разделов, переключатель анимаций `Expressive / Спокойный`, синхронизация всех фильтров с URL `/:city/:section?...` и графики с плавным pan/zoom).

> **Только реальные данные (`Live · Trino Iceberg`):** веб-интерфейс и REST API работают напрямую поверх живых Gold-витрин `iceberg.dwh.*` в Trino без синтетических и демо-подстановок.

### 1. Обзор транспортной сети (*Network Pulse*)
Сводные KPI города, интерактивная почасовая хронология ожидания и сбоев графика (с ползунком масштаба и панорамированием), сравнение видов транспорта и динамика по дням с фильтрацией «Будни / Выходные».

<p align="center">
  <img src="docs/assets/ui-overview.png" alt="Обзор транспортной сети — Санкт-Петербург" width="100%" />
</p>

### 2. Статистика остановок и направлений
Реестр всех платформ города (с переключением между наблюдаемыми и полным каталогом GTFS) и детальный паспорт каждой остановки: средняя интенсивность прибытий (пик / днём / средняя в ТС/ч, факт vs план), **поток транспорта по конечным направлениям**, 24-часовой профиль прибытий и ожидания, переключение на противоположные/соседние платформы узла и прямой переход к оценке доступности района.

<p align="center">
  <img src="docs/assets/ui-stop-detail.png" alt="Паспорт остановки — поток транспорта по направлениям и часам" width="100%" />
</p>

<details>
<summary><strong>Показать реестр остановок города (7 875 активных платформ СПб)</strong></summary>
<br />
<p align="center">
  <img src="docs/assets/ui-stops.png" alt="Реестр остановок с фильтрацией и сортировкой" width="100%" />
</p>
</details>

### 3. Паспорта и надёжность маршрутов
Рейтинг всех маршрутов (включая ненаблюдавшиеся линии GTFS с пагинацией) и разбор каждого направления: реальная трасса и скорости по перегонам на карте OpenStreetMap, кликабельные остановки с переходом в их статистику, 4-компонентная декомпозиция рейтинга, гистограмма интервалов и 1D-профиль деградации графика от старта к финишу (`0% → 100%`).

<p align="center">
  <img src="docs/assets/ui-routes.png" alt="Паспорт маршрута №24 — география трассы, декомпозиция рейтинга и интервалы" width="100%" />
</p>

### 4. Карта узких перегонов (*Corridor Bottlenecks*)
Геопространственная карта медленных и нестабильных перегонов с переключением раскраски (`Скорость` / `Замедление TTI` / `Нестабильность BTI`), фильтром статистической значимости (`≥ N рейсов`), «лестницей скоростей» (`P85 → вне пика → медиана → час пик`) и прозрачным правилом классификации узла.

<p align="center">
  <img src="docs/assets/ui-bottlenecks.png" alt="Карта узких перегонов и заторов Санкт-Петербурга" width="100%" />
</p>

### 5. Оценка транспортной доступности (`/api/v1/location-score`)
Клик в любую точку города на карте, настраиваемый радиус 150–1500 м, учёт непрямолинейности уличной сети (`×1.25`), дедупликация маршрутов по ближайшей остановке, сравнение **«Реальный подвоз vs расписание»** и готовый `curl`-пример B2B API.

<p align="center">
  <img src="docs/assets/ui-location-score.png" alt="Пространственная оценка доступности локации — Невский пр. / Гостиный двор" width="100%" />
</p>

### 6. Перевозчики (SLA) и здоровье Lakehouse
Аудит реальных перевозчиков по брутто-контрактам с интерактивным симулятором целевого порога регулярности (`60%–99%`), оценкой штрафного риска, вкладкой свежести телеметрии по городам и справочником формул.

<p align="center">
  <img src="docs/assets/ui-carriers.png" alt="Аудит перевозчиков по брутто-контрактам (SLA)" width="100%" />
</p>

### REST API (`/api/v1/*`, OpenAPI Swagger на `/api/docs`)

| Метод и путь | Назначение |
|---|---|
| `GET /api/v1/health` | Статус API, метаданные источника (`trino_live`) и список подключённых городов |
| `GET /api/v1/cities` | Список городов с агрегированными KPI, центром карты и ориентирами |
| `GET /api/v1/overview` | Сводные KPI, почасовой пульс/хронология, сравнение видов транспорта, тренд по дням и топ проблем (`mode`, `day_type`) |
| `GET /api/v1/routes` | Фильтруемый и пагинируемый реестр маршрутов (`mode`, `grade`, `operator`, `search`, `include_unobserved`) |
| `GET /api/v1/routes/{route_id}` | Паспорт маршрута: WKT-геометрия, 4-компонентная оценка, 1D-профиль остановок, распределение интервалов и перегоны |
| `GET /api/v1/stops` | Реестр остановок с поиском, фильтрацией по видам транспорта, сортировкой по интенсивности/EWT и пагинацией |
| `GET /api/v1/stops/{stop_id}` | Паспорт остановки: поток по направлениям и маршрутам (пик/день/среднее), 24ч профиль, виды транспорта и соседние платформы |
| `GET /api/v1/bottlenecks` | Узкие перегоны с метриками `TTI`, `BTI`, потерями времени и фильтрами (`bottleneck_class`, `min_trips`, `search`) |
| `GET /api/v1/location-score` | Пространственный скоринг произвольной точки `(lat, lon, radius_m)` с дедупликацией маршрутов и разрывом план/факт |
| `GET /api/v1/operators` | Аудит перевозчиков с динамическим порогом `sla_target_pct` |
| `GET /api/v1/pipeline-health` | Лаг телеметрии, покрытие маршрутов GTFS и доля точного матчинга расписания |

---

## Ключевой инженерный подход: 1D-линейка

Вся пространственная задача сведена к одномерной координате маршрута **`0.0 .. 1.0`**:

<p align="center">
  <img src="docs/assets/1d-linearization.png" alt="1D-линеаризация GPS-телеметрии в TransitPulse" width="100%" />
</p>

1. **Проекция в 1D (`PySpark + Shapely` через `applyInPandas` + Apache Arrow)** — распределённо строит треки маршрутов (`route_tracks`, включая синтетические треки по остановкам при отсутствии `shapes.txt`), выбирает основную трассу по числу плановых рейсов и длине, монотонно проецирует остановки (`route_stops`) и GPS-пинги в локально изотропной метрике `MetricTrack` с коридором отсечки `0.0015°` (~167 м).
2. **State machine и линейная интерполяция** — внутри Spark-воркеров выделяет завершённые рейсы (гистерезис на конечных `0.03 → 0.95`, замыкание колец `≥0.85 → ≤0.05`, отсечка телепортов и пауз `> 20 мин`, детерминированный `make_trip_id`) и линейно интерполирует время прохождения каждой остановки (включая замыкание кольцевых маршрутов).
3. **Аналитический слой (`Trino 468 + dbt-trino`)** — поверх таблиц Apache Iceberg (слой `dwh`) рассчитывает 4 staging-модели, 9 Gold-витрин (с инкрементальной `mart_headways`), 3 SCD2-снапшота и 103 автотеста качества данных.

---

## Аналитика и витрины Gold DWH

В [dbt/models/marts/](dbt/models/marts/) реализовано 9 аналитических витрин поверх Trino / Apache Iceberg:

| Витрина (`iceberg.dwh.*`) | Материализация / Зерно | Ключевые метрики и назначение |
|---|---|---|
| `mart_headways` | **Incremental (`partition_overwrite`)** · Прибытие на остановку | Партиционирование `(city_id, service_date)`, пересчёт окна `lookback_days` с metadata-only drop в Iceberg; `is_service_break`, `is_bunched`, `is_gap`, `is_adherent`, `schedule_match_type` |
| `mart_route_reliability` | Table · `(city, route, dir)` | Стратифицированные **AWT / SWT / EWT** (TfL/TCQSM), `headway_cv`, коммерческая скорость, P50/P90 рейса, конечные остановки, **Reliability Score (0–100)** и класс `A–F` |
| `mart_route_stop_profile` | Table · `(city, route, dir, stop)` | 1D-профиль накопления пачек и EWT от старта (`0.0`) к финишу (`1.0`) — визуализация эффекта Ньюэлла–Поттса |
| `mart_bottleneck_segments` | Table · Соседняя пара остановок | Монотонные квантили `P15 ≤ P50 ≤ P90`, пик vs внепик, **TTI** (`P50/P15`), **BTI** (`(P90−P50)/P50`), потери времени и геокоординаты |
| `mart_hourly_performance` | Table · `(route, dir, hour, day_type)` | Суточный профиль интервалов, `matched_headways_cnt`, EWT, пачек и разрывов (будни vs выходные) |
| `mart_city_daily_kpis` | Table · `(city, date, mode)` | Ежедневные тренды надёжности, EWT, коммерческой скорости и объёма рейсов |
| `mart_stop_accessibility` | Table · `(city, stop)` | Фактическая и плановая частота подвоза (пик / день / средняя, `3600 / avg_headway`), EWT/регулярность платформы, закодированный вклад маршрутов — источник для `/stops` и `/location-score` |
| `mart_operator_sla` | Table · `(city, operator, mode)` | Аудит перевозчиков по брутто-контрактам (реальные перевозчики СПб из `operators.csv` + Nysse Тампере) |
| `mart_pipeline_health` | Table · `city` | Лаг телеметрии, покрытие маршрутов GTFS, доля точного матчинга расписания |

---

## Архитектура Lakehouse

Подробный разбор инженерных решений, инкрементальной стратегии Iceberg и бюджета ресурсов — в [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

```mermaid
flowchart TD
    subgraph SRC["Источники Multi-City (config/cities.yaml)"]
        RT["GTFS-RT Protobuf (polling 20s)"]
        ST["GTFS Static ZIP + operators.csv"]
    end

    subgraph ING["Ingestion и буфер"]
        PROD["Collector (валидация + DLQ)"]
        KAF["Apache Kafka 3.9 KRaft"]
    end

    subgraph LH["Lakehouse: MinIO S3 + Apache Iceberg 1.6 + PySpark 3.5"]
        BR["Bronze: vehicle_positions_raw"]
        SL["Silver: vehicle_positions, route_tracks, route_stops, gtfs_static"]
        FA["Facts (applyInPandas + Arrow): fct_trips, fct_stop_arrivals"]
        CAT[("Iceberg REST + PostgreSQL JdbcCatalog")]
    end

    subgraph GOLD["Gold DWH, оркестрация и продукт"]
        TR["Trino 468 + dbt-trino (9 витрин, incremental mart_headways, SCD2, 103 теста)"]
        AF["Airflow 2.10.5 (тонкий оркестратор)"]
        WEB["FastAPI v2.2 + React/TypeScript SPA (:8000)"]
    end

    RT --> PROD --> KAF -->|"availableNow=True"| BR
    BR -->|"Iceberg stream + MERGE"| SL
    ST -->|"Spark Batch + Shapely"| SL
    SL --> FA --> TR --> WEB
    CAT -.-> BR
    CAT -.-> SL
    CAT -.-> FA
    AF -.->|"docker exec -> spark / dbt"| BR
```

---

## Подключённые города (Multi-City)

Новые города добавляются декларативно в [config/cities.yaml](config/cities.yaml) без правки Python-кода.

| `city_id` | Город | Источник | Таймзона | Особенности |
|---|---|---|---|---|
| `spb` | **Санкт-Петербург** | `transport.orgp.spb.ru` (`GTFS-RT` + Static) | `Europe/Moscow` | Корневой CA `certs/Russian_Trusted_CA.pem`, `trip_id = NULL`, 10 перевозчиков (`operators.csv`), кольцевые маршруты |
| `tampere` | **Тампере** | `data.itsfactory.fi` (`GTFS-RT` + Static) | `Europe/Helsinki` | Открытый фид без `frequencies.csv` — расписание восстанавливается из `stop_times.csv` |

---

## Быстрый запуск

### Вариант 1. Полный Lakehouse-стек + веб-платформа (Docker Compose)

```bash
# 1. Создать .env из шаблона
cp .env.example .env

# 2. Поднять весь стек (Kafka, MinIO, Iceberg REST, Spark, Trino, Airflow, Web UI)
docker compose up -d --build
```

| Сервис | Адрес | Назначение |
|---|---|---|
| **TransitPulse Web UI** | `http://localhost:8000` | Аналитический веб-интерфейс (Обзор, Маршруты, Остановки, Заторы, Location Score, SLA) |
| **OpenAPI / Swagger** | `http://localhost:8000/api/docs` | Интерактивная документация REST API (`/api/v1/*`) |
| **Airflow UI** | `http://localhost:8080` | Мониторинг DAG-ов (`lakehouse_bronze_silver`, `transit_processing`, `gtfs_static_refresh`) |
| **Trino UI** | `http://localhost:8081` | SQL-движок поверх Iceberg |
| **MinIO Console** | `http://localhost:9001` | Обзор S3-бакета `warehouse` |

### Локальная разработка: тесты, линтер, dbt и фронтенд

<details>
<summary><strong>Команды для разработчиков</strong></summary>

```bash
# Линтинг кода (как в CI)
ruff check src tests dags

# Юнит- и API-тесты (64 теста: ingestion, 1D-геометрия, кольца, математика EWT/Location Score, FastAPI, Trino SQL)
python -m pytest -v

# Запуск API локально против работающего Trino (:8081)
TRINO_HOST=127.0.0.1 TRINO_PORT=8081 uvicorn src.api.app:app --host 127.0.0.1 --port 8000

# Инкрементальная сборка Gold-витрин и прогон тестов dbt в Docker
docker exec transit_airflow /opt/airflow/dbt_venv/bin/dbt build --select staging marts assert_feed_freshness \
  --project-dir /opt/airflow/app/dbt --profiles-dir /opt/airflow/app/dbt

# Разовый полный пересчёт mart_headways (например, при первичном создании партиционированной таблицы)
docker exec transit_airflow /opt/airflow/dbt_venv/bin/dbt run --select mart_headways --full-refresh \
  --project-dir /opt/airflow/app/dbt --profiles-dir /opt/airflow/app/dbt

# Проверка TypeScript и сборка фронтенда
cd web && npm run typecheck && npm run build
```

</details>

---

## Структура репозитория

```text
transit-telemetry-dwh/
├── config/
│   ├── cities.yaml                  # Декларативная конфигурация городов, bbox и ориентиров
│   └── trino/                       # JVM/память Trino 468 и настройки Iceberg-каталога (max-partitions-per-writer)
├── dags/                            # Airflow DAGs (bronze_silver, transit_processing, gtfs_static)
├── dbt/
│   ├── macros/                      # Кастомная стратегия partition_overwrite и водяные знаки для Iceberg
│   ├── models/staging/              # route_tracks (is_primary), route_stops, route_catalog, гибридный route_headways_plan
│   ├── models/marts/                # 9 Gold-витрин (инкрементальная mart_headways + reliability, stop_profile, bottlenecks, hourly, daily, stop_accessibility, operator_sla, pipeline_health)
│   ├── snapshots/                   # SCD2: snap_routes, snap_stops, snap_route_headways_plan
│   └── tests/                       # 103 автотеста свежести, интервалов, геометрии, скоринга и TTI/BTI
├── docs/
│   ├── ARCHITECTURE.md              # Подробная архитектура, аудит формул и бюджет ресурсов
│   └── assets/                      # Баннер, 1D-схема и живые скриншоты всех разделов интерфейса
├── src/
│   ├── config.py, utils.py          # Конфигурация, SSL-helper, изотропный MetricTrack, is_closed_loop, Spark/Iceberg
│   ├── produce_vehicles.py          # GTFS-RT коллектор (+ DLQ и защита от ProtobufDecodeError)
│   ├── gtfs_static.py               # Загрузчик GTFS Static (+ operators.csv, безопасная эволюция схемы)
│   ├── bronze_silver.py             # Раздельные стримы Kafka -> Bronze и Bronze -> Silver (availableNow=True)
│   ├── route_geometry.py            # Распределённое построение треков (+ fallback без shapes.txt) и 1D-проекций остановок
│   ├── detect_trips.py              # State machine полных и кольцевых рейсов (applyInPandas + Arrow)
│   ├── detect_arrivals.py           # Интерполяция прибытий на остановки (включая замыкание колец)
│   └── api/                         # FastAPI v2.2, helpers (SQL/CSV/кэш), математика EWT/Location Score и Trino-репозиторий
├── web/
│   └── src/
│       ├── pages/                   # 6 разделов: Overview, Routes, Stops, Bottlenecks, LocationScore, CarriersHealth
│       ├── components/              # RouteDetailView, StopDetailView, карты Leaflet, графики Recharts, WavyProgress, PaginationBar
│       └── lib/                     # Типизированный API-клиент, URL-роутер, форматтеры, useSmoothViewport, useDebouncedValue
├── tests/                           # 64 теста (config, ingestion, lakehouse, processing, api + math + SQL invariants)
├── .github/workflows/ci.yml         # CI: Ruff + Pytest + dbt parse + Web TypeScript/Vite build (SHA-256 git)
├── docker-compose.yml               # Полный стек в одном файле (включая web :8000)
└── Dockerfile{,.spark,.airflow,.web}
```

---

<div align="center">
  <sub>Автор: Богдан Леонов · Подробная архитектура: <a href="docs/ARCHITECTURE.md">docs/ARCHITECTURE.md</a> · Лицензия: <a href="LICENSE">MIT</a></sub>
</div>
