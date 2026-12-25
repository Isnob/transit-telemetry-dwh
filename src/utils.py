from __future__ import annotations

import itertools
import math
import os
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from src.config import env

if TYPE_CHECKING:
    from pyspark.sql import SparkSession
    from shapely.geometry import LineString

EARTH_RADIUS_M = 6_371_008.8
MAX_DIST_DEG = 0.0015      # Изотропный коридор ~167 м (в эквиваленте градусов широты)
MAX_JUMP_POS = 0.15        # Скачок > 15% маршрута — вероятный телепорт GPS
MAX_JUMP_SEC = 120         # Окно (2 мин), в котором скачок считается телепортом
CIRCULAR_WRAP_MIN = 0.85   # Для кольцевых: прохождение >= 85% перед возвратом к старту
CIRCULAR_END_MAX = 0.05    # Для кольцевых: зона замыкания кольца у общей конечной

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


@dataclass(frozen=True)
class MetricTrack:
    """Локально изотропная проекция трассы (долгота масштабирована на cos(lat_mid)).

    Устраняет искажение градусов WGS84 на северных широтах (cos(60°..61.5°) ≈ 0.48..0.50),
    делая коридор отсечки MAX_DIST_DEG одинаковым во всех направлениях и координату [0..1]
    пропорциональной реальным метрам трассы.
    """

    scaled_line: LineString
    cos_lat: float

    def project(self, lon: float, lat: float, max_dist_deg: float = MAX_DIST_DEG) -> float | None:
        from shapely.geometry import Point

        pt = Point(lon * self.cos_lat, lat)
        if self.scaled_line.distance(pt) > max_dist_deg:
            return None
        return float(self.scaled_line.project(pt, normalized=True))


def prepare_metric_track(line: LineString) -> MetricTrack:
    """Предварительно масштабирует LineString маршрута в локально изотропные координаты."""
    from shapely.geometry import LineString

    _, min_lat, _, max_lat = line.bounds
    cos_lat = max(0.05, math.cos(math.radians((min_lat + max_lat) * 0.5)))
    scaled_coords = [(float(x) * cos_lat, float(y)) for x, y in line.coords]
    return MetricTrack(scaled_line=LineString(scaled_coords), cos_lat=cos_lat)


def project_point(
    line: LineString,
    lon: float,
    lat: float,
    max_dist_deg: float = MAX_DIST_DEG,
) -> float | None:
    """Проецирует точку (lon, lat) на линию маршрута в диапазон [0.0, 1.0] с изотропной отсечкой."""
    return prepare_metric_track(line).project(lon, lat, max_dist_deg=max_dist_deg)


def _project_onto_segment(
    px: float,
    py: float,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
) -> tuple[float, float]:
    """Возвращает параметр проекции t ∈ [0, 1] на отрезок и расстояние до проекции."""
    dx, dy = x2 - x1, y2 - y1
    slen2 = dx * dx + dy * dy
    t = 0.0 if slen2 == 0.0 else max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / slen2))
    dist = math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))
    return t, dist


def project_stops_along_track(
    line: LineString,
    ordered_stops: Sequence[tuple[str, float, float]],
    corridor_deg: float = MAX_DIST_DEG,
) -> list[tuple[str, float]]:
    """Монотонно проецирует упорядоченные по stop_sequence остановки [(stop_id, lon, lat), ...] на [0..1].

    На заездах-ответвлениях («туда-обратно» по одной улице) и петлях отдаёт приоритет
    последовательному продвижению вперёд по полилинии, исключая инверсии порядка остановок.
    """
    if not ordered_stops:
        return []

    _, min_lat, _, max_lat = line.bounds
    cos_lat = max(0.05, math.cos(math.radians((min_lat + max_lat) * 0.5)))
    scaled = [(float(x) * cos_lat, float(y)) for x, y in line.coords]
    if len(scaled) < 2:
        return []

    seg_lens: list[float] = []
    cum = [0.0]
    for (x1, y1), (x2, y2) in itertools.pairwise(scaled):
        d = math.hypot(x2 - x1, y2 - y1)
        seg_lens.append(d)
        cum.append(cum[-1] + d)
    total_len = cum[-1]
    if total_len <= 0:
        return []

    cur_seg = 0
    cur_pos = 0.0
    max_fallback_deg = corridor_deg * 3.0
    results: list[tuple[str, float]] = []

    for stop_id, lon, lat in ordered_stops:
        px, py = lon * cos_lat, lat
        best_pos: float | None = None
        best_score = float("inf")
        best_seg = cur_seg

        ext_pos: float | None = None
        ext_dist = float("inf")
        ext_score = float("inf")
        ext_seg = cur_seg

        for i in range(cur_seg, len(seg_lens)):
            x1, y1 = scaled[i]
            x2, y2 = scaled[i + 1]
            t, dist = _project_onto_segment(px, py, x1, y1, x2, y2)
            pos = (cum[i] + t * seg_lens[i]) / total_len
            if pos + 1e-9 < cur_pos:
                continue
            score = dist + 0.002 * (pos - cur_pos)
            if dist <= corridor_deg and score < best_score:
                best_score = score
                best_pos = pos
                best_seg = i
            elif score < ext_score:
                ext_score = score
                ext_dist = dist
                ext_pos = pos
                ext_seg = i

        if best_pos is not None:
            cur_seg = best_seg
            cur_pos = best_pos
            results.append((stop_id, float(best_pos)))
        elif ext_pos is not None and ext_dist <= max_fallback_deg:
            # Расширенный монотонный коридор (~500 м) для крупных вокзальных площадей и съездов GTFS
            cur_seg = ext_seg
            cur_pos = ext_pos
            results.append((stop_id, float(ext_pos)))
        else:
            # Аномально далёкая координата в GTFS: сохраняем монотонность, не сдвигая курсор к финишу
            results.append((stop_id, float(cur_pos)))

    return results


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
