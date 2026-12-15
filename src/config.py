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


def _require_env(name: str) -> str:
    """Возвращает значение обязательной переменной окружения или падает с понятной ошибкой."""
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Required environment variable {name} is not set")
    return value


@dataclass(frozen=True)
class KafkaConfig:
    """Параметры подключения к Kafka."""

    bootstrap_servers: str
    topic_positions: str
    topic_dlq: str | None = None


@dataclass(frozen=True)
class LakehouseConfig:
    """Параметры подключения к MinIO и Iceberg REST Catalog."""

    minio_endpoint: str
    minio_root_user: str
    minio_root_password: str
    minio_bucket: str
    iceberg_rest_uri: str
    iceberg_catalog: str

    @property
    def iceberg_warehouse(self) -> str:
        """Возвращает S3-путь к корневой директории хранилища Iceberg."""
        return f"s3://{self.minio_bucket}/"


@dataclass(frozen=True)
class TrinoConfig:
    """Параметры подключения к Trino."""

    host: str
    port: int
    user: str
    catalog: str
    schema: str


def get_db_params() -> dict[str, str | int]:
    """Читает параметры подключения к PostgreSQL из переменных окружения."""
    return {
        "host": _require_env("POSTGRES_HOST"),
        "port": int(_require_env("POSTGRES_PORT")),
        "user": _require_env("POSTGRES_USER"),
        "password": _require_env("POSTGRES_PASSWORD"),
        "dbname": _require_env("POSTGRES_DB"),
    }


def get_kafka_config(*, require_dlq: bool = False) -> KafkaConfig:
    """Читает параметры подключения к Kafka из переменных окружения."""
    return KafkaConfig(
        bootstrap_servers=_require_env("KAFKA_BOOTSTRAP_SERVERS"),
        topic_positions=_require_env("KAFKA_TOPIC_POSITIONS"),
        topic_dlq=_require_env("KAFKA_TOPIC_DLQ") if require_dlq else os.environ.get("KAFKA_TOPIC_DLQ") or None,
    )


def get_lakehouse_config() -> LakehouseConfig:
    """Читает параметры MinIO и Iceberg REST Catalog из переменных окружения."""
    return LakehouseConfig(
        minio_endpoint=_require_env("MINIO_ENDPOINT"),
        minio_root_user=_require_env("MINIO_ROOT_USER"),
        minio_root_password=_require_env("MINIO_ROOT_PASSWORD"),
        minio_bucket=_require_env("MINIO_BUCKET"),
        iceberg_rest_uri=_require_env("ICEBERG_REST_URI"),
        iceberg_catalog=_require_env("ICEBERG_CATALOG"),
    )


def get_trino_config() -> TrinoConfig:
    """Читает параметры подключения к Trino из переменных окружения."""
    return TrinoConfig(
        host=_require_env("TRINO_HOST"),
        port=int(_require_env("TRINO_PORT")),
        user=_require_env("TRINO_USER"),
        catalog=_require_env("TRINO_CATALOG"),
        schema=_require_env("TRINO_SCHEMA"),
    )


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
