from __future__ import annotations

import itertools
import math
import os
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from src.config import env

if TYPE_CHECKING:
    from pyspark.sql import SparkSession
    from shapely.geometry import LineString

EARTH_RADIUS_M = 6_371_008.8
MAX_DIST_DEG = 0.0015  # ~85-165 м от линии трека
MAX_JUMP_POS = 0.15    # Скачок > 15% маршрута — вероятный телепорт GPS
MAX_JUMP_SEC = 120     # Окно (2 мин), в котором скачок считается телепортом

ICEBERG_PACKAGES = (
    "org.apache.iceberg:iceberg-spark-runtime-3.5_2.12:1.6.1,"
    "org.apache.iceberg:iceberg-aws-bundle:1.6.1,"
    "org.apache.spark:spark-sql-kafka-0-10_2.12:3.5.3,"
    "org.apache.hadoop:hadoop-aws:3.3.4"
)

NAMESPACES = ("gtfs_static", "bronze", "silver", "facts", "dwh", "snapshots")


# --- Время ---


def utc_dt(ts: int) -> str:
    """Переводит Unix-метку в дату YYYY-MM-DD в UTC для партиционирования."""
    return datetime.fromtimestamp(ts, tz=UTC).strftime("%Y-%m-%d")


# --- 1D-геометрия ---


def haversine_m(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """Вычисляет геодезическое расстояние между двумя WGS84-точками в метрах."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2.0) ** 2
    return 2.0 * EARTH_RADIUS_M * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def linestring_length_m(coords: Sequence[tuple[float, float]]) -> float:
    """Вычисляет длину полилинии [(lon, lat), ...] в метрах по формуле гаверсинусов."""
    return sum(haversine_m(lon1, lat1, lon2, lat2) for (lon1, lat1), (lon2, lat2) in itertools.pairwise(coords))


def build_track_line(coords: Sequence[tuple[float, float]]) -> LineString:
    """Строит геометрию маршрута LineString в координатах (lon, lat)."""
    from shapely.geometry import LineString

    if len(coords) < 2:
        raise ValueError("Track requires at least 2 coordinate pairs")
    return LineString(coords)


def line_from_wkt(wkt_str: str) -> LineString:
    """Восстанавливает Shapely LineString из WKT-строки."""
    from shapely import wkt
    from shapely.geometry import LineString

    geom = wkt.loads(wkt_str)
    if not isinstance(geom, LineString):
        raise TypeError(f"Expected LineString WKT, got {geom.geom_type}")
    return geom


def is_closed_loop(line: LineString, max_gap_m: float = 250.0) -> bool:
    """Определяет, является ли трасса кольцевой (старт и финиш ближе max_gap_m)."""
    coords = line.coords
    if len(coords) < 3:
        return False
    start_lon, start_lat = float(coords[0][0]), float(coords[0][1])
    end_lon, end_lat = float(coords[-1][0]), float(coords[-1][1])
    return haversine_m(start_lon, start_lat, end_lon, end_lat) <= max_gap_m


def project_point(
    line: LineString,
    lon: float,
    lat: float,
    max_dist_deg: float = MAX_DIST_DEG,
) -> float | None:
    """Проецирует точку (lon, lat) на линию маршрута в диапазон [0.0, 1.0] с отсечкой по расстоянию."""
    from shapely.geometry import Point

    pt = Point(lon, lat)
    if line.distance(pt) > max_dist_deg:
        return None
    return float(line.project(pt, normalized=True))


# --- Spark + Iceberg ---


def create_spark_session(app_name: str = "TransitPulseLakehouse") -> SparkSession:
    """Создаёт SparkSession, подключённый к Iceberg REST Catalog и MinIO S3."""
    from pyspark.sql import SparkSession

    catalog = env("ICEBERG_CATALOG")
    iceberg_rest_uri = env("ICEBERG_REST_URI")
    minio_endpoint = env("MINIO_ENDPOINT")
    minio_root_user = env("MINIO_ROOT_USER")
    minio_root_password = env("MINIO_ROOT_PASSWORD")
    warehouse = f"s3://{env('MINIO_BUCKET')}/"

    builder = (
        SparkSession.builder.appName(app_name)
        .master(os.environ.get("SPARK_MASTER", "local[*]"))
        .config("spark.driver.memory", os.environ.get("SPARK_DRIVER_MEMORY", "1g"))
        .config("spark.sql.shuffle.partitions", os.environ.get("SPARK_SHUFFLE_PARTITIONS", "4"))
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.execution.arrow.pyspark.enabled", "true")
        .config("spark.sql.extensions", "org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions")
        .config(f"spark.sql.catalog.{catalog}", "org.apache.iceberg.spark.SparkCatalog")
        .config(f"spark.sql.catalog.{catalog}.type", "rest")
        .config(f"spark.sql.catalog.{catalog}.uri", iceberg_rest_uri)
        .config(f"spark.sql.catalog.{catalog}.warehouse", warehouse)
        .config(f"spark.sql.catalog.{catalog}.io-impl", "org.apache.iceberg.io.ResolvingFileIO")
        .config(f"spark.sql.catalog.{catalog}.s3.endpoint", minio_endpoint)
        .config(f"spark.sql.catalog.{catalog}.s3.path-style-access", "true")
        .config(f"spark.sql.catalog.{catalog}.s3.access-key-id", minio_root_user)
        .config(f"spark.sql.catalog.{catalog}.s3.secret-access-key", minio_root_password)
        .config(f"spark.sql.catalog.{catalog}.client.region", "us-east-1")
        .config("spark.hadoop.fs.s3a.endpoint", minio_endpoint)
        .config("spark.hadoop.fs.s3a.access.key", minio_root_user)
        .config("spark.hadoop.fs.s3a.secret.key", minio_root_password)
        .config("spark.hadoop.fs.s3a.path.style.access", "true")
        .config("spark.hadoop.fs.s3a.impl", "org.apache.hadoop.fs.s3a.S3AFileSystem")
    )

    jars_dir = os.environ.get("SPARK_JARS_DIR")
    jars_path = Path(jars_dir) if jars_dir else None
    if jars_path and jars_path.is_dir():
        jar_paths = sorted(str(p) for p in jars_path.glob("*.jar"))
        if jar_paths:
            builder = builder.config("spark.jars", ",".join(jar_paths))
    else:
        builder = builder.config("spark.jars.packages", ICEBERG_PACKAGES)

    return builder.getOrCreate()


def ensure_namespaces(spark: SparkSession, catalog: str | None = None) -> None:
    """Создаёт все рабочие схемы (namespaces) в Iceberg Catalog, если их ещё нет."""
    target_catalog = catalog or env("ICEBERG_CATALOG")
    for ns in NAMESPACES:
        spark.sql(f"CREATE NAMESPACE IF NOT EXISTS {target_catalog}.{ns}")
