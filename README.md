<div align="center">

<img src="docs/assets/banner.gif" alt="TransitPulse — Multi-City Transit Telemetry Lakehouse & DWH" width="640" />

<br />
<br />

<img src="docs/assets/stack-badges.png" alt="Python 3.12 · PySpark 3.5.3 · Apache Iceberg 1.6 · Kafka 3.9 KRaft · Trino 468 · dbt-trino · Airflow 2.10.5 · FastAPI · React" width="100%" />

<br />
<br />

<p>
  <strong>Потоково-исторический multi-city Lakehouse, DWH и аналитическая веб-платформа на открытых данных GTFS-Realtime и GTFS Static.</strong><br />
  Восстанавливает фактические рейсы (включая кольцевые), прибытия на остановки, избыточное ожидание пассажиров (<em>EWT</em>), «паровозики» (<em>bunching</em>), заторы (<em>TTI / BTI</em>), аудит брутто-контрактов и пространственный скоринг <code>/location-score</code>.
</p>

<p>
  <a href="#о-проекте">О проекте</a> ·
  <a href="#ключевой-инженерный-подход-1d-линейка">1D-алгоритм</a> ·
  <a href="#аналитика-и-витрины-gold-dwh">Аналитика DWH</a> ·
  <a href="#веб-интерфейс-и-rest-api">Веб-платформа</a> ·
  <a href="#архитектура-lakehouse">Архитектура</a> ·
  <a href="#быстрый-запуск">Быстрый запуск</a>
</p>

</div>

---

## О проекте

Картографические сервисы показывают транспорт «в моменте», оставляя за кадром историческую аналитику регулярности. **TransitPulse** строит единое Lakehouse/DWH-ядро (спроектированное под масштабирование на десятки городов и локальный запуск на **Mac 16 GB RAM**) и продуктовый аналитический веб-интерфейс поверх него:

- **Фактические рейсы (вкл. кольцевые)** — работает даже на «грязных» фидах вроде Санкт-Петербурга, где у 100% пингов `trip_id = NULL`, на конечных GPS дрожит, а глушилки уводят координаты на десятки километров. Автоматически определяет замкнутые кольцевые трассы (`< 250 м` между стартом и финишем) и корректно замыкает круги без ложных телепортов.
- **Гибридный план расписания (`frequencies` + `stop_times`)** — закрывает 100% городов без `frequencies.csv` (например, Тампере) и ~35% маршрутов Санкт-Петербурга, нормализуя пост-полуночные GTFS-окна (`24:00–28:59`) в сутки `[0..86400)`.
- **Транспортная инженерия уровня TfL / TCQSM** — стратифицированное избыточное ожидание (**AWT / SWT / EWT** по теории восстановления), прозрачный 4-компонентный **Reliability Score (0–100)**, индексы заторов **TTI** и нестабильности **BTI** на соседних перегонах, аудит перевозчиков по брутто-контрактам и пространственный скоринг **`/api/v1/location-score`** с дедупликацией маршрутов и оценкой разрыва «бумажный транспорт vs факт».

---

## Ключевой инженерный подход: 1D-линейка

Вся пространственная задача сведена к одномерной координате маршрута **`0.0 .. 1.0`**:

<p align="center">
  <img src="docs/assets/1d-linearization.png" alt="1D-линеаризация GPS-телеметрии в TransitPulse" width="100%" />
</p>

1. **Проекция в 1D (`PySpark + Shapely` через `applyInPandas` + Apache Arrow)** — распределённо строит треки маршрутов (`route_tracks`), проецирует остановки (`route_stops`) и GPS-пинги на линию маршрута с отсечкой выбросов вне коридора `0.0015°`.
2. **State machine и линейная интерполяция** — внутри Spark-воркеров выделяет завершённые рейсы (гистерезис на конечных `0.03 → 0.95`, замыкание колец `≥0.85 → ≤0.05`, отсечка телепортов и пауз `> 20 мин`, детерминированный `make_trip_id`) и восстанавливает точное время прохождения каждой остановки.
3. **Аналитический слой (`Trino + dbt-trino`)** — поверх таблиц Apache Iceberg (слой `dwh`) рассчитывает 9 Gold-витрин, SCD2-снапшоты и 97 автотестов качества данных.

---

## Аналитика и витрины Gold DWH

В [dbt/models/marts/](dbt/models/marts/) реализовано 9 аналитических витрин поверх Trino / Apache Iceberg:

| Витрина (`iceberg.dwh.*`) | Зерно | Ключевые метрики и назначение |
|---|---|---|
| `mart_headways` | Прибытие на остановку | Фактический и плановый интервал, `is_service_break` (отсечка ночных перерывов), `is_bunched`, `is_gap`, `is_adherent` (`±25%` или `±90с`), `schedule_match_type` |
| `mart_route_reliability` | `(city, route, dir)` | Стратифицированные **AWT / SWT / EWT** (методика TfL/TCQSM), `headway_cv`, коммерческая скорость, P50/P90 рейса, прозрачный **Reliability Score (0–100)** + класс `A–F` и уровень достоверности выборки |
| `mart_route_stop_profile` | `(city, route, dir, stop)` | 1D-профиль накопления пачек и EWT от старта (`0.0`) к финишу (`1.0`) — визуализация эффекта Ньюэлла–Поттса |
| `mart_bottleneck_segments` | Соседняя пара остановок | Свободный поток (`P15`), медиана (`P50`), хвост заторов (`P90`), пик vs внепик, **TTI** (`P50/P15`), **BTI** (`(P90−P50)/P50`), потери времени и геокоординаты |
| `mart_hourly_performance` | `(route, dir, hour, day_type)` | Суточный профиль интервалов, EWT, пачек и разрывов (будни vs выходные) |
| `mart_city_daily_kpis` | `(city, date, mode)` | Ежедневные тренды надёжности, EWT, коммерческой скорости и объёма рейсов |
| `mart_stop_accessibility` | `(city, stop)` | Фактическая и плановая частота подвоза (`3600 / avg_headway`, инвариантно к окну сбора) — источник для `/location-score` |
| `mart_operator_sla` | `(city, operator, mode)` | Аудит перевозчиков по модели брутто-контрактов (реальные 10 перевозчиков СПб из `operators.csv` + Nysse Тампере) |
| `mart_pipeline_health` | `city` | Лаг телеметрии, покрытие маршрутов GTFS, доля точного матчинга расписания |

---

## Веб-интерфейс и REST API

Поверх Gold DWH работает **FastAPI + React 19 + TypeScript + Tailwind + Leaflet + Recharts** (`src/api/` + `web/`) с интерфейсом в стиле **Material 3 Expressive**, синхронизацией состояния и фильтров с URL (`/:city/:section?...`) и интерактивными графиками с плавным pan/zoom (`HourlyPulseChart`, `DailyTrendChart`):

1. **Обзор сети (*Network Pulse*)** — сводные KPI (Индекс надёжности, лишнее ожидание EWT, прибытие по графику, сбойные интервалы, средняя скорость), почасовая динамика по реальным наблюдаемым часам, сравнение видов транспорта, динамика по дням и кликабельные списки проблемных маршрутов и перегонов.
2. **Паспорта маршрутов** — фильтруемый рейтинг всех маршрутов + детальный паспорт каждого направления: реальная геометрия трассы на карте OpenStreetMap, 4-компонентная декомпозиция рейтинга, распределение интервалов, профиль деградации графика от старта к финишу (`0% → 100%`) и почасовой профиль.
3. **Карта узких перегонов (*Corridor Bottlenecks*)** — геопространственная карта с переключением метрики (`Скорость` / `Замедление (TTI)` / `Нестабильность (BTI)`), фильтром статистической значимости (`≥ N рейсов`), «лестницей скоростей» (`P85 → вне пика → медиана → час пик`) и правилом классификации узла.
4. **Оценка локации (`/api/v1/location-score`)** — клик в любую точку СПб или Тампере, настраиваемый радиус 250–1000 м, учёт непрямолинейности уличной сети (`×1.25`), дедупликация маршрутов, сравнение **«Реальный подвоз vs расписание»** и живой `curl`-пример B2B API.
5. **Перевозчики (SLA) и здоровье Lakehouse** — интерактивный симулятор целевого порога регулярности брутто-контракта (`70%–95%`), статус конвейера по городам и справочник формул.

> **Только реальные данные (`Live · Trino Iceberg`):** веб-интерфейс и REST API работают напрямую поверх живых Gold-витрин `iceberg.dwh.*` в Trino без синтетических и демо-подстановок.

---

## Архитектура Lakehouse

Полная схема и бюджет ресурсов под Mac 16 GB RAM — в [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

```mermaid
flowchart TD
    subgraph SRC["Источники · Multi-City (config/cities.yaml)"]
        RT["GTFS-RT Protobuf (polling 20s)"]
        ST["GTFS Static ZIP + operators.csv"]
    end

    subgraph ING["Ingestion & Buffer"]
        PROD["Collector (валидация + DLQ)"]
        KAF["Apache Kafka 3.9 KRaft"]
    end

    subgraph LH["Lakehouse · MinIO S3 + Apache Iceberg 1.6 + PySpark 3.5"]
        BR["Bronze: vehicle_positions_raw"]
        SL["Silver: vehicle_positions · route_tracks · route_stops · gtfs_static.*"]
        FA["Facts (applyInPandas + Arrow): fct_trips · fct_stop_arrivals"]
        CAT[("Iceberg REST + PostgreSQL JdbcCatalog")]
    end

    subgraph GOLD["Gold DWH, Orchestration & Serving"]
        TR["Trino 468 + dbt-trino (9 витрин dwh.* + SCD2 + 97 тестов)"]
        AF["Airflow 2.10.5 (тонкий оркестратор)"]
        WEB["FastAPI + React/TypeScript SPA (:8000)"]
    end

    RT --> PROD --> KAF -->|"availableNow=True"| BR
    BR -->|"Iceberg stream + MERGE"| SL
    ST -->|"Spark Batch + Shapely"| SL
    SL --> FA --> TR --> WEB
    CAT -.-> BR
    CAT -.-> SL
    CAT -.-> FA
    AF -.->|"docker exec → spark / dbt"| BR
```

---

## Подключённые города (Multi-City)

Новые города добавляются декларативно в [config/cities.yaml](config/cities.yaml) без правки Python-кода.

| `city_id` | Город | Источник | Таймзона | Особенности |
|---|---|---|---|---|
| `spb` | **Санкт-Петербург** | `transport.orgp.spb.ru` (`GTFS-RT` + Static) | `Europe/Moscow` | Корневой CA `certs/Russian_Trusted_CA.pem`, `trip_id = NULL`, 10 перевозчиков (`operators.csv`), 33 кольцевых маршрута |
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
| **TransitPulse Web UI** | `http://localhost:8000` | Аналитический веб-интерфейс (Обзор, Маршруты, Заторы, Location Score, SLA) |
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

# Юнит- и API-тесты (55 тестов: ingestion, 1D-геометрия, кольцевые рейсы, математика EWT/Location Score, FastAPI)
python -m pytest -v

# Запуск API локально против работающего Trino (:8081)
TRINO_HOST=127.0.0.1 TRINO_PORT=8081 uvicorn src.api.app:app --host 127.0.0.1 --port 8000

# Полная пересборка Gold-витрин и прогон всех 113 шагов dbt в Docker
docker exec transit_airflow /opt/airflow/dbt_venv/bin/dbt build --threads 2 \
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
│   └── trino/                       # Настройки JVM/памяти Trino 468 и Iceberg-каталога
├── dags/                            # Airflow DAGs (bronze_silver, transit_processing, gtfs_static)
├── dbt/
│   ├── models/staging/              # route_tracks, route_stops, route_catalog, гибридный route_headways_plan
│   ├── models/marts/                # 9 Gold-витрин (headways, reliability, 1D stop_profile, bottlenecks, hourly, daily, stop_accessibility, operator_sla, pipeline_health)
│   ├── snapshots/                   # SCD2: snap_routes, snap_stops, snap_route_headways_plan
│   └── tests/                       # Автотесты свежести, интервалов, геометрии, скоринга и TTI/BTI
├── src/
│   ├── config.py, utils.py          # Ленивая конфигурация, 1D-геометрия (вкл. is_closed_loop), Spark/Iceberg
│   ├── produce_vehicles.py          # GTFS-RT коллектор (+ DLQ)
│   ├── gtfs_static.py               # Загрузчик GTFS Static (+ operators.csv, безопасная эволюция схемы)
│   ├── bronze_silver.py             # Раздельные стримы Kafka → Bronze и Bronze → Silver (availableNow=True)
│   ├── route_geometry.py            # Распределённое построение треков и 1D-проекций остановок
│   ├── detect_trips.py              # State machine полных и кольцевых рейсов (applyInPandas + Arrow)
│   ├── detect_arrivals.py           # Интерполяция прибытий на остановки
│   └── api/                         # FastAPI serving layer, математика EWT/Location Score и Trino-репозиторий
├── web/                             # React 19 + TypeScript + Vite + Tailwind + Leaflet + Recharts SPA (Material 3 Expressive, URL routing)
├── tests/                           # 55 тестов (config, ingestion, lakehouse, processing, api + math)
├── .github/workflows/ci.yml         # CI: Ruff + Pytest + dbt parse + Web TypeScript/Vite build
├── docker-compose.yml               # Полный стек в одном файле (включая web :8000)
└── Dockerfile{,.spark,.airflow,.web}
```

---

<div align="center">
  <sub>Автор: Богдан Леонов · Подробная архитектура: <a href="docs/ARCHITECTURE.md">docs/ARCHITECTURE.md</a> · Лицензия: <a href="LICENSE">MIT</a></sub>
</div>
