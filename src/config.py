import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

BASE_DIR = Path(__file__).resolve().parent.parent
CITIES_CONFIG_FILE = BASE_DIR / "config" / "cities.yaml"


def _load_dotenv(path: Path) -> None:
    """Подгружает переменные из .env, не перезаписывая уже заданные в окружении (например, в Docker)."""
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


_load_dotenv(BASE_DIR / ".env")

DB_PARAMS = {
    "host": os.environ.get("POSTGRES_HOST", "localhost"),
    "port": int(os.environ.get("POSTGRES_PORT", "5432")),
    "user": os.environ.get("POSTGRES_USER", "transit"),
    "password": os.environ.get("POSTGRES_PASSWORD", "transit"),
    "dbname": os.environ.get("POSTGRES_DB", "transit_dwh"),
}

KAFKA_BOOTSTRAP_SERVERS = os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
KAFKA_TOPIC_POSITIONS = os.environ.get("KAFKA_TOPIC_POSITIONS", "transit.gtfs_rt.vehicle_positions")
KAFKA_TOPIC_DLQ = os.environ.get("KAFKA_TOPIC_DLQ", "transit.gtfs_rt.dlq")

MINIO_ENDPOINT = os.environ.get("MINIO_ENDPOINT", "http://localhost:9000")
MINIO_ROOT_USER = os.environ.get("MINIO_ROOT_USER", "minioadmin")
MINIO_ROOT_PASSWORD = os.environ.get("MINIO_ROOT_PASSWORD", "minioadmin")
MINIO_BUCKET = os.environ.get("MINIO_BUCKET", "warehouse")

ICEBERG_REST_URI = os.environ.get("ICEBERG_REST_URI", "http://localhost:8181")
ICEBERG_CATALOG = os.environ.get("TRINO_CATALOG", "iceberg")
ICEBERG_WAREHOUSE = f"s3://{MINIO_BUCKET}/"

TRINO_HOST = os.environ.get("TRINO_HOST", "localhost")
TRINO_PORT = int(os.environ.get("TRINO_PORT", "8081"))
TRINO_USER = os.environ.get("TRINO_USER", "transit")
TRINO_CATALOG = os.environ.get("TRINO_CATALOG", "iceberg")
TRINO_SCHEMA = os.environ.get("TRINO_SCHEMA", "dwh")


@dataclass(frozen=True)
class BoundingBox:
    """Географические границы города для валидации координат."""

    lat_min: float
    lat_max: float
    lon_min: float
    lon_max: float


@dataclass(frozen=True)
class CityConfig:
    """Конфигурация источника данных для одного города."""

    city_id: str
    gtfs_rt_url: str
    timezone: str
    bbox: BoundingBox
    gtfs_rt_params: dict[str, str] = field(default_factory=dict)
    gtfs_static_url: str | None = None
    ca_file: Path | None = None


def load_cities(path: Path = CITIES_CONFIG_FILE) -> dict[str, CityConfig]:
    """Загружает конфигурацию всех городов из YAML с дефолтами для опциональных полей."""
    raw_cities = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    cities: dict[str, CityConfig] = {}
    for key, raw in raw_cities.items():
        ca_rel = raw.get("ca_file")
        cities[key] = CityConfig(
            city_id=key,
            gtfs_rt_url=raw["gtfs_rt_url"],
            timezone=raw["timezone"],
            bbox=BoundingBox(**raw["bbox"]),
            gtfs_rt_params=dict(raw.get("gtfs_rt_params") or {}),
            gtfs_static_url=raw.get("gtfs_static_url"),
            ca_file=(BASE_DIR / ca_rel) if ca_rel else None,
        )
    return cities
