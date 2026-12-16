import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

BASE_DIR = Path(__file__).resolve().parent.parent
CITIES_CONFIG_FILE = BASE_DIR / "config" / "cities.yaml"


@dataclass(frozen=True)
class KafkaConsumerConfig:
    """Параметры подключения к Kafka для чтения позиций."""

    bootstrap_servers: str
    topic_positions: str


@dataclass(frozen=True)
class KafkaProducerConfig(KafkaConsumerConfig):
    """Параметры подключения к Kafka для записи позиций и DLQ."""

    topic_dlq: str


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


def get_kafka_consumer_config() -> KafkaConsumerConfig:
    """Читает параметры подключения к Kafka для консьюмера из переменных окружения."""
    return KafkaConsumerConfig(
        bootstrap_servers=os.environ["KAFKA_BOOTSTRAP_SERVERS"],
        topic_positions=os.environ["KAFKA_TOPIC_POSITIONS"],
    )


def get_kafka_producer_config() -> KafkaProducerConfig:
    """Читает параметры подключения к Kafka для продюсера из переменных окружения."""
    return KafkaProducerConfig(
        bootstrap_servers=os.environ["KAFKA_BOOTSTRAP_SERVERS"],
        topic_positions=os.environ["KAFKA_TOPIC_POSITIONS"],
        topic_dlq=os.environ["KAFKA_TOPIC_DLQ"],
    )


def get_lakehouse_config() -> LakehouseConfig:
    """Читает параметры MinIO и Iceberg REST Catalog из переменных окружения."""
    return LakehouseConfig(
        minio_endpoint=os.environ["MINIO_ENDPOINT"],
        minio_root_user=os.environ["MINIO_ROOT_USER"],
        minio_root_password=os.environ["MINIO_ROOT_PASSWORD"],
        minio_bucket=os.environ["MINIO_BUCKET"],
        iceberg_rest_uri=os.environ["ICEBERG_REST_URI"],
        iceberg_catalog=os.environ["ICEBERG_CATALOG"],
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
