from __future__ import annotations

from collections import defaultdict

from pyspark.sql import SparkSession
from pyspark.sql.types import (
    DoubleType,
    IntegerType,
    StringType,
    StructField,
    StructType,
)

from src.config import ICEBERG_CATALOG
from src.lakehouse.geometry import build_track_line, linestring_length_m, project_point
from src.lakehouse.spark_session import create_spark_session, ensure_namespaces

ROUTE_TRACKS_TABLE = f"{ICEBERG_CATALOG}.silver.route_tracks"
ROUTE_STOPS_TABLE = f"{ICEBERG_CATALOG}.silver.route_stops"

ROUTE_TRACKS_SCHEMA = StructType(
    [
        StructField("city_id", StringType(), False),
        StructField("route_id", StringType(), False),
        StructField("direction_id", IntegerType(), False),
        StructField("shape_id", StringType(), False),
        StructField("wkt", StringType(), False),
        StructField("length_m", DoubleType(), False),
    ]
)

ROUTE_STOPS_SCHEMA = StructType(
    [
        StructField("city_id", StringType(), False),
        StructField("route_id", StringType(), False),
        StructField("direction_id", IntegerType(), False),
        StructField("shape_id", StringType(), False),
        StructField("stop_id", StringType(), False),
        StructField("stop_pos", DoubleType(), False),
    ]
)


def ensure_route_geometry_tables(spark: SparkSession) -> None:
    """Создаёт Iceberg-таблицы silver.route_tracks и silver.route_stops, если их ещё нет."""
    ensure_namespaces(spark)
    spark.sql(
        f"""
        CREATE TABLE IF NOT EXISTS {ROUTE_TRACKS_TABLE} (
            city_id STRING,
            route_id STRING,
            direction_id INT,
            shape_id STRING,
            wkt STRING,
            length_m DOUBLE
        )
        USING iceberg
        PARTITIONED BY (city_id)
        """
    )
    spark.sql(
        f"""
        CREATE TABLE IF NOT EXISTS {ROUTE_STOPS_TABLE} (
            city_id STRING,
            route_id STRING,
            direction_id INT,
            shape_id STRING,
            stop_id STRING,
            stop_pos DOUBLE
        )
        USING iceberg
        PARTITIONED BY (city_id)
        """
    )


def rebuild_route_geometry(spark: SparkSession, city_id: str | None = None) -> tuple[int, int]:
    """Пересчитывает геометрию треков и 1D-позиции остановок [0.0..1.0] в Iceberg Silver через Shapely."""
    ensure_route_geometry_tables(spark)
    city_filter = f"city_id = '{city_id}'" if city_id else "1 = 1"

    shape_rows = spark.sql(
        f"""
        SELECT city_id, shape_id, shape_pt_lon, shape_pt_lat, shape_pt_sequence
        FROM {ICEBERG_CATALOG}.gtfs_static.shapes
        WHERE {city_filter}
          AND shape_id IS NOT NULL
          AND shape_pt_lon IS NOT NULL
          AND shape_pt_lat IS NOT NULL
        ORDER BY city_id, shape_id, shape_pt_sequence
        """
    ).collect()

    shape_points: dict[tuple[str, str], list[tuple[float, float]]] = defaultdict(list)
    for r in shape_rows:
        shape_points[(str(r.city_id), str(r.shape_id))].append((float(r.shape_pt_lon), float(r.shape_pt_lat)))

    route_shape_rows = spark.sql(
        f"""
        SELECT DISTINCT city_id, route_id, COALESCE(direction_id, 0) AS direction_id, shape_id
        FROM {ICEBERG_CATALOG}.gtfs_static.trips
        WHERE {city_filter} AND shape_id IS NOT NULL AND route_id IS NOT NULL
        """
    ).collect()

    track_records: list[tuple[str, str, int, str, str, float]] = []
    track_lines: dict[tuple[str, str, int, str], object] = {}

    for r in route_shape_rows:
        c_id = str(r.city_id)
        r_id = str(r.route_id)
        d_id = int(r.direction_id)
        s_id = str(r.shape_id)
        coords = shape_points.get((c_id, s_id))
        if not coords or len(coords) < 2:
            continue
        length_m = linestring_length_m(coords)
        if length_m <= 0:
            continue
        line = build_track_line(coords)
        track_lines[(c_id, r_id, d_id, s_id)] = line
        track_records.append((c_id, r_id, d_id, s_id, line.wkt, float(length_m)))

    stop_rows = spark.sql(
        f"""
        SELECT DISTINCT
            t.city_id,
            t.route_id,
            COALESCE(t.direction_id, 0) AS direction_id,
            t.shape_id,
            st.stop_id,
            s.stop_lon,
            s.stop_lat
        FROM {ICEBERG_CATALOG}.gtfs_static.trips t
        JOIN {ICEBERG_CATALOG}.gtfs_static.stop_times st
            ON st.city_id = t.city_id AND st.trip_id = t.trip_id
        JOIN {ICEBERG_CATALOG}.gtfs_static.stops s
            ON s.city_id = st.city_id AND s.stop_id = st.stop_id
        WHERE {city_filter.replace('city_id', 't.city_id')}
          AND t.shape_id IS NOT NULL
          AND s.stop_lon IS NOT NULL
          AND s.stop_lat IS NOT NULL
        """
    ).collect()

    stop_records: list[tuple[str, str, int, str, str, float]] = []
    for r in stop_rows:
        key = (str(r.city_id), str(r.route_id), int(r.direction_id), str(r.shape_id))
        line = track_lines.get(key)
        if line is None:
            continue
        # Для остановок не отсекаем по MAX_DIST_DEG, проецируем на ближайшую точку трека как ST_LineLocatePoint
        pos = project_point(line, float(r.stop_lon), float(r.stop_lat), max_dist_deg=180.0)
        if pos is not None:
            stop_records.append((*key, str(r.stop_id), pos))

    if city_id:
        spark.sql(f"DELETE FROM {ROUTE_TRACKS_TABLE} WHERE city_id = '{city_id}'")
        spark.sql(f"DELETE FROM {ROUTE_STOPS_TABLE} WHERE city_id = '{city_id}'")
    else:
        spark.sql(f"TRUNCATE TABLE {ROUTE_TRACKS_TABLE}")
        spark.sql(f"TRUNCATE TABLE {ROUTE_STOPS_TABLE}")

    if track_records:
        spark.createDataFrame(track_records, schema=ROUTE_TRACKS_SCHEMA).writeTo(ROUTE_TRACKS_TABLE).append()
    if stop_records:
        spark.createDataFrame(stop_records, schema=ROUTE_STOPS_SCHEMA).writeTo(ROUTE_STOPS_TABLE).append()

    print(f"[route_geometry city={city_id or 'all'}] tracks={len(track_records)}, stops={len(stop_records)}")
    return len(track_records), len(stop_records)


def main() -> None:
    """Точка входа CLI для пересчёта 1D-геометрии маршрутов в Iceberg Silver."""
    spark = create_spark_session("TransitPulseRouteGeometry")
    try:
        rebuild_route_geometry(spark)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
