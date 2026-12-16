<div align="center">

<img src="docs/assets/banner.png" alt="TransitPulse — Multi-City Transit Telemetry Lakehouse & DWH" width="100%" />

<br />
<br />

<img src="docs/assets/stack-badges.png" alt="Python 3.12 · PySpark 3.5.3 · Apache Iceberg 1.6 · Kafka 3.9 KRaft · Trino 468 · dbt-trino · Airflow 2.10.5 · MIT License" width="100%" />

<br />
<br />

<p>
  <strong>Потоково-исторический multi-city Lakehouse и DWH-пайплайн на открытых данных GTFS-Realtime и GTFS Static.</strong><br />
  Восстанавливает фактические рейсы, прибытия на остановки, «паровозики» (<em>bunching</em>), срывы интервалов и скоростные <em>bottlenecks</em> из сырых GPS-пингов.
</p>

<p>
  <a href="#о-проекте">О проекте</a> ·
  <a href="#ключевой-инженерный-подход-1d-линейка">1D-алгоритм</a> ·
  <a href="#архитектура-lakehouse">Архитектура</a> ·
  <a href="#технологический-стек">Стек</a> ·
  <a href="#быстрый-запуск">Быстрый запуск</a> ·
  <a href="#оркестрация-airflow-dags">Оркестрация</a> ·
  <a href="#дорожная-карта">Roadmap</a>
</p>

</div>

---

## О проекте

Картографические сервисы показывают транспорт «в моменте», оставляя за кадром историческую аналитику регулярности. **TransitPulse** строит единое Lakehouse/DWH-ядро (спроектированное под масштабирование на десятки городов и комфортный локальный запуск на 16 GB RAM), которое по сырому потоку `GTFS-Realtime` и расписаниям `GTFS Static` восстанавливает:

- **Фактические рейсы** — работает даже на «грязных» фидах вроде Санкт-Петербурга, где у 100% пингов `trip_id = NULL`, на конечных GPS дрожит, а глушилки уводят координаты на десятки километров.
- **Фактические прибытия и реальные интервалы (*headway*)** — сопоставляет реальное движение на каждой остановке с плановым расписанием с учётом календаря и часового пояса города.
- **Аномалии и узкие места** — выявляет «паровозики» (*bunching*), срывы интервалов (*gaps*) и перегоны с просадкой медианной скорости.

---

## Ключевой инженерный подход: 1D-линейка

Вся пространственная задача сведена к одномерной координате маршрута **`0.0 .. 1.0`**:

<p align="center">
  <img src="docs/assets/1d-linearization.png" alt="1D-линеаризация GPS-телеметрии в TransitPulse" width="100%" />
</p>

1. **Проекция в 1D (`PySpark + Shapely` через `applyInPandas` + Apache Arrow)** — распределённо строит треки маршрутов (`route_tracks`), проецирует остановки (`route_stops`) и GPS-пинги на линию маршрута с отсечкой выбросов вне коридора `0.0015°`.
2. **State machine и линейная интерполяция** — внутри Spark-воркеров выделяет завершённые рейсы (гистерезис на конечных `0.03 → 0.95`, отсечка телепортов и пауз `> 20 мин`, детерминированный `make_trip_id`) и восстанавливает точное время прохождения каждой остановки.
3. **Аналитический слой (`Trino + dbt-trino`)** — поверх таблиц Apache Iceberg (слой `dwh`) через оконные функции (`LAG`) рассчитывает фактические интервалы, флаги `is_bunched` / `is_gap` и медианную скорость по перегонам.

---

## Архитектура Lakehouse

Стек полностью построен на **MinIO + Apache Iceberg + PySpark + Trino + dbt-trino + Airflow**. Подробное описание проектных решений и бюджета памяти — в [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

```mermaid
flowchart LR
    subgraph SRC["Источники · Multi-City"]
        direction TB
        CFG["config/cities.yaml<br/>(spb · tampere)"]
        RT["GTFS-RT Protobuf<br/>(polling 20s)"]
        ST["GTFS Static ZIP<br/>(gtfs_static.py)"]
    end

    subgraph ING["Ingestion & Buffer"]
        direction TB
        PROD["Collector<br/>валидация + DLQ"]
        KAF["Apache Kafka KRaft<br/>vehicle_positions / dlq"]
    end

    subgraph LH["Lakehouse · MinIO S3 + Apache Iceberg + PySpark"]
        direction TB
        BR["Bronze<br/>bronze.vehicle_positions_raw"]
        SL["Silver<br/>silver.vehicle_positions<br/>route_tracks · route_stops"]
        FA["Facts (applyInPandas + Arrow)<br/>facts.fct_trips<br/>facts.fct_stop_arrivals"]
        CAT[("Iceberg REST + Postgres<br/>JdbcCatalog")]
    end

    subgraph GOLD["Gold DWH & Orchestration"]
        direction TB
        TR["Trino 468<br/>SQL поверх Iceberg"]
        DBT["dbt-trino<br/>SCD2 snapshots + dwh.*"]
        AF["Airflow 2.10.5<br/>тонкий оркестратор"]
    end

    CFG --> PROD
    CFG --> ST
    RT --> PROD --> KAF
    KAF -->|"availableNow=True"| BR
    BR -->|"Iceberg stream + MERGE"| SL
    ST -->|"Iceberg gtfs_static"| SL
    SL --> FA
    FA --> TR --> DBT
    CAT -.->|"метаданные"| BR
    CAT -.->|"метаданные"| SL
    CAT -.->|"метаданные"| FA
    AF -.->|"docker exec → spark"| BR
    AF -.->|"docker exec → spark"| FA
    AF -.->|"dbt build"| DBT

    style SRC fill:#0F172A,stroke:#38BDF8,color:#F8FAFC
    style ING fill:#0F172A,stroke:#60A5FA,color:#F8FAFC
    style LH fill:#0F172A,stroke:#818CF8,color:#F8FAFC
    style GOLD fill:#0F172A,stroke:#F59E0B,color:#F8FAFC
```

### Слои данных (Medallion + Iceberg)

| Слой | Таблицы Iceberg (`catalog: iceberg`) | Партиционирование | Стратегия записи и детали |
|---|---|---|---|
| **Bronze** | `bronze.vehicle_positions_raw` | `(city_id, dt)` | Нативный append-стрим из Kafka (`availableNow=True`, собственный чекпоинт) |
| **Silver** | `silver.vehicle_positions`<br/>`silver.route_tracks`, `silver.route_stops`<br/>`gtfs_static.*` | `(city_id, dt)` | Инкрементальное чтение снимков Bronze + `MERGE INTO` с *partition pruning*; геометрия маршрутов через `applyInPandas` + `Shapely` |
| **Facts** | `facts.fct_trips`<br/>`facts.fct_stop_arrivals` | `(city_id, dt)` | Распределённая нарезка рейсов и интерполяция прибытий (`left_anti` по необработанным рейсам + `MERGE INTO` с `dt` pruning) |
| **Gold (DWH)** | `dwh.mart_headways`<br/>`dwh.mart_bottleneck_segments`<br/>`snapshots.snap_*` (SCD2) | Trino / Iceberg | `dbt-trino`: `staging` views, SCD2-снимки маршрутов/остановок/плановых интервалов, Gold-витрины и тесты качества |

---

## Технологический стек

Весь стек поднимается одной командой (`docker compose up -d --build`) без профилей и укладывается в бюджет **Mac 16 GB RAM**.

| Компонент | Технология | Роль в системе |
|---|---|---|
| **Ingestion & Buffer** | `Python 3.12`, `Apache Kafka 3.9.0` (KRaft) | Опрос `GTFS-RT` каждые 20 сек, валидация (`missing_ids`, `out_of_bbox`, `invalid_speed`, `invalid_timestamp`), маршрутизация битых событий в `DLQ` |
| **Storage & Table Format** | `MinIO` (S3), `Apache Iceberg 1.6.0` (REST + `PostgreSQL 16` JdbcCatalog) | Хранение Parquet-таблиц в бакете `warehouse`, ACID-транзакции, *partition pruning*, снапшоты |
| **Distributed Compute** | `PySpark 3.5.3`, `Apache Arrow`, `Shapely`, `Pandas` | Независимые стримы `Kafka → Bronze` и `Bronze → Silver`, 1D-геометрия, state machine рейсов и интерполяция прибытий |
| **SQL Engine & DWH** | `Trino 468`, `dbt-trino` | Единый SQL-движок поверх Iceberg, SCD Type 2 snapshots, аналитические витрины и автотесты качества данных |
| **Orchestration** | `Apache Airflow 2.10.5` (thin image) | Лёгкий оркестратор без JVM/Spark внутри: запускает Spark-джобы в `transit_spark` через Docker SDK и собирает `dbt` |
| **Quality & CI** | `pytest`, `ruff`, `GitHub Actions` | Линтинг (`ruff check`), unit-тесты модулей (`config`, `ingestion`, `lakehouse`, `processing`) и валидация графа `dbt parse` |

---

## Подключённые города (Multi-City)

Новые города добавляются декларативно в [config/cities.yaml](config/cities.yaml) без изменения Python-кода.

| `city_id` | Город | Источник | Таймзона | Особенности |
|---|---|---|---|---|
| `spb` | **Санкт-Петербург** | `transport.orgp.spb.ru` (`GTFS-RT` + Static) | `Europe/Moscow` | Корневой сертификат `certs/Russian_Trusted_CA.pem`, `trip_id = NULL` в 100% пингов |
| `tampere` | **Тампере** | `data.itsfactory.fi` (`GTFS-RT` + Static) | `Europe/Helsinki` | Открытый фид без ключа, проверка мультигородской независимости |

---

## Оркестрация (Airflow DAGs)

| DAG | Расписание | Граф задач |
|---|---|---|
| `lakehouse_bronze_silver` | `*/5 * * * *` *(каждые 5 мин)* | `kafka_to_bronze` → `bronze_to_silver` |
| `transit_processing` | `0 * * * *` *(каждый час)* | `detect_trips` → `detect_arrivals` → `build_dbt_marts` |
| `gtfs_static_refresh` | `0 4 * * 1` *(еженедельно, Пн 04:00)* | `sync_gtfs_static` → `run_dbt_build` |

---

## Быстрый запуск

### 1. Конфигурация и старт стека

Все секреты в `docker-compose.yml` защищены через `:?set ... in .env`, а `src/config.py` читает настройки лениво, чтобы unit-тесты запускались без `.env`.

```bash
# 1. Создать .env из шаблона и при необходимости задать свои креды
cp .env.example .env

# 2. Собрать образы и поднять весь Lakehouse-стек
docker compose up -d --build
```

### 2. Интерфейсы и эндпоинты

| Сервис | Адрес | Назначение |
|---|---|---|
| **Airflow UI** | `http://localhost:8080` | Запуск и мониторинг DAG-ов (логин/пароль из `.env` → `AIRFLOW_WWW_USER_*`) |
| **Trino UI** | `http://localhost:8081` | Мониторинг SQL-запросов и выполнение аналитики поверх Iceberg |
| **MinIO Console** | `http://localhost:9001` | Обзор S3-бакета `warehouse` и Parquet-файлов Iceberg |
| **Iceberg REST** | `http://localhost:8181` | REST Catalog API (метаданные в PostgreSQL) |
| **Kafka External** | `localhost:9092` | Внешний listener брокера Kafka KRaft |

<details>
<summary><strong>Локальная разработка: тесты, линтер и проверка dbt</strong></summary>

```bash
# Установка зависимостей для тестов и линтера
pip install -r requirements.txt pytest ruff

# Линтинг кода (как в CI)
ruff check src tests dags

# Юнит-тесты
python -m pytest -v

# Проверка компиляции моделей dbt (dbt-trino)
TRINO_HOST=localhost TRINO_PORT=8081 TRINO_USER=transit TRINO_CATALOG=iceberg TRINO_SCHEMA=dwh \
  dbt parse --project-dir dbt --profiles-dir dbt
```

</details>

---

## Структура репозитория

```text
transit-telemetry-dwh/
├── config/
│   ├── cities.yaml                  # Декларативная конфигурация городов (spb, tampere)
│   └── trino/catalog/               # Конфиг Iceberg-каталога для Trino 468
├── dags/                            # Airflow DAGs (bronze_silver, processing, gtfs_static)
├── dbt/
│   ├── models/staging/              # Views над Silver + route_headways_plan
│   ├── models/marts/                # Gold-витрины: mart_headways, mart_bottleneck_segments
│   ├── snapshots/                   # SCD2: snap_routes, snap_stops, snap_route_headways_plan
│   └── tests/                       # Автотесты свежести фида, интервалов и геометрии
├── docs/
│   ├── ARCHITECTURE.md              # Полная архитектурная документация и бюджет ресурсов
│   └── assets/                      # Визуальные схемы и баннер репозитория
├── src/
│   ├── config.py                    # Ленивая загрузка конфигурации без хардкода
│   ├── ingestion/                   # GTFS-RT коллектор (+ DLQ) и загрузчик GTFS Static
│   ├── lakehouse/                   # SparkSession, Bronze/Silver стримы, 1D-геометрия, Airflow runner
│   └── processing/                  # detect_trips, detect_arrivals, time_utils
├── tests/                           # Unit-тесты (config, ingestion, lakehouse, processing)
├── .github/workflows/ci.yml         # CI: Ruff lint + Pytest + dbt parse
├── docker-compose.yml               # Весь Lakehouse-стек в одном файле
└── Dockerfile{,.spark,.airflow}     # Образы коллектора, Spark и тонкого Airflow
```

---

## Дорожная карта

- [x] **Phase 0–1:** Мультигородской сбор (`spb`, `tampere`), `Kafka KRaft` + `DLQ`, базовые тесты и CI.
- [x] **Phase 2:** Перевод на Lakehouse (`MinIO + Apache Iceberg + PySpark + Trino`), раздельные `availableNow=True` стримы, распределённая 1D-геометрия, `detect_trips` и `detect_arrivals` через `applyInPandas` + Arrow.
- [x] **Phase 3:** Миграция Gold DWH на `dbt-trino`, SCD2-снимки, тонкий `Airflow 2.10.5` без Spark внутри.
- [ ] **Phase 4 — Качество данных:** обработка неполных рейсов (`partial_start`, `incomplete_gap`), отклонение от точного расписания `stop_times`, `dbt source freshness` в Iceberg/Trino.
- [ ] **Phase 5 — Serving & Observability:** `FastAPI` (`/location-score`), дашборды `Apache Superset`, метрики `Prometheus + Grafana` (`DLQ rate`, lag, свежесть фида), выкладка 24/7 через `Terraform / Ansible`.

---

<div align="center">
  <sub>Автор: Богдан Леонов · Подробная архитектура: <a href="docs/ARCHITECTURE.md">docs/ARCHITECTURE.md</a> · Лицензия: <a href="LICENSE">MIT</a></sub>
</div>
