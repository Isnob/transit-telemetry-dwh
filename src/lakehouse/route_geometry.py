from __future__ import annotations

import pandas as pd
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import (
    DoubleType,
    IntegerType,
    StringType,
    StructField,
    StructType,
)

from src.config import get_lakehouse_config
from src.lakehouse.geometry import (
    build_track_line,
    line_from_wkt,
    linestring_length_m,
    project_point,
)
from src.lakehouse.spark_session import create_spark_session, ensure_namespaces

SHAPE_GEOM_SCHEMA = StructType(
    [
        StructField("city_id", StringType(), False),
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


def _table_names(catalog: str) -> tuple[str, str]:
    """Возвращает имена таблиц silver.route_tracks и silver.route_stops."""
    return (
        f"{catalog}.silver.route_tracks",
        f"{catalog}.silver.route_stops",
    )


def ensure_route_geometry_tables(spark: SparkSession, catalog: str) -> tuple[str, str]:
    """Создаёт Iceberg-таблицы silver.route_tracks и silver.route_stops, если их ещё нет."""
    ensure_namespaces(spark, catalog)
    tracks_table, stops_table = _table_names(catalog)
    spark.sql(
        f"""
        CREATE TABLE IF NOT EXISTS {tracks_table} (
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
        CREATE TABLE IF NOT EXISTS {stops_table} (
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
    return tracks_table, stops_table


def _build_shape_geometry_pandas(pdf: pd.DataFrame) -> pd.DataFrame:
    """Строит WKT и длину одного shape_id по отсортированным точкам."""
    city_id = str(pdf["city_id"].iloc[0])
    shape_id = str(pdf["shape_id"].iloc[0])
    ordered = pdf.sort_values("shape_pt_sequence")
    coords = list(
        zip(
            ordered["shape_pt_lon"].astype(float),
            ordered["shape_pt_lat"].astype(float),
            strict=True,
        )
    )
    if len(coords) < 2:
        return pd.DataFrame(columns=["city_id", "shape_id", "wkt", "length_m"])

    length_m = linestring_length_m(coords)
    if length_m <= 0:
        return pd.DataFrame(columns=["city_id", "shape_id", "wkt", "length_m"])

    line = build_track_line(coords)
    return pd.DataFrame(
        [{"city_id": city_id, "shape_id": shape_id, "wkt": line.wkt, "length_m": float(length_m)}]
    )


def _project_stops_pandas(pdf: pd.DataFrame) -> pd.DataFrame:
    """Проецирует остановки траектории (route, direction, shape) на линию [0.0..1.0]."""
    city_id = str(pdf["city_id"].iloc[0])
    route_id = str(pdf["route_id"].iloc[0])
    direction_id = int(pdf["direction_id"].iloc[0])
    shape_id = str(pdf["shape_id"].iloc[0])
    line = line_from_wkt(str(pdf["wkt"].iloc[0]))

    records = []
    for stop_id, lon, lat in zip(
        pdf["stop_id"],
        pdf["stop_lon"].astype(float),
        pdf["stop_lat"].astype(float),
        strict=True,
    ):
        pos = project_point(line, lon, lat, max_dist_deg=180.0)
        if pos is not None:
            records.append((city_id, route_id, direction_id, shape_id, str(stop_id), pos))

    return pd.DataFrame(
        records,
        columns=["city_id", "route_id", "direction_id", "shape_id", "stop_id", "stop_pos"],
    )


def _replace_city_or_all(spark: SparkSession, table: str, df: DataFrame, city_id: str | None) -> None:
    """Перезаписывает данные одного города или всей таблицы в Iceberg."""
    if city_id:
        spark.sql(f"DELETE FROM {table} WHERE city_id = :city_id", args={"city_id": city_id})
    else:
        spark.sql(f"TRUNCATE TABLE {table}")
    df.writeTo(table).append()


def rebuild_route_geometry(
    spark: SparkSession,
    city_id: str | None = None,
    catalog: str | None = None,
) -> None:
    """Распределённо пересчитывает треки и 1D-позиции остановок [0.0..1.0] в Iceberg Silver."""
    target_catalog = catalog or get_lakehouse_config().iceberg_catalog
    tracks_table, stops_table = ensure_route_geometry_tables(spark, target_catalog)

    trips_df = spark.table(f"{target_catalog}.gtfs_static.trips").filter(
        F.col("shape_id").isNotNull() & F.col("route_id").isNotNull()
    )
    shapes_df = spark.table(f"{target_catalog}.gtfs_static.shapes").filter(
        F.col("shape_id").isNotNull()
        & F.col("shape_pt_lon").isNotNull()
        & F.col("shape_pt_lat").isNotNull()
        & F.col("shape_pt_sequence").isNotNull()
    )
    stop_times_df = spark.table(f"{target_catalog}.gtfs_static.stop_times")
    stops_df = spark.table(f"{target_catalog}.gtfs_static.stops").filter(
        F.col("stop_lon").isNotNull() & F.col("stop_lat").isNotNull()
    )

    if city_id:
        trips_df = trips_df.filter(F.col("city_id") == city_id)
        shapes_df = shapes_df.filter(F.col("city_id") == city_id)
        stop_times_df = stop_times_df.filter(F.col("city_id") == city_id)
        stops_df = stops_df.filter(F.col("city_id") == city_id)

    route_shapes_df = trips_df.select(
        "city_id",
        "route_id",
        F.coalesce(F.col("direction_id"), F.lit(0)).cast("int").alias("direction_id"),
        "shape_id",
    ).distinct()

    used_shapes_df = route_shapes_df.select("city_id", "shape_id").distinct()
    shape_geoms_df = (
        shapes_df.join(used_shapes_df, on=["city_id", "shape_id"], how="left_semi")
        .select("city_id", "shape_id", "shape_pt_sequence", "shape_pt_lon", "shape_pt_lat")
        .groupBy("city_id", "shape_id")
        .applyInPandas(_build_shape_geometry_pandas, schema=SHAPE_GEOM_SCHEMA)
    )

    tracks_df = route_shapes_df.join(shape_geoms_df, on=["city_id", "shape_id"], how="inner").select(
        "city_id", "route_id", "direction_id", "shape_id", "wkt", "length_m"
    ).cache()

    try:
        _replace_city_or_all(spark, tracks_table, tracks_df, city_id)

        trip_stops_df = (
            trips_df.select(
                "city_id",
                "route_id",
                F.coalesce(F.col("direction_id"), F.lit(0)).cast("int").alias("direction_id"),
                "shape_id",
                "trip_id",
            )
            .join(stop_times_df.select("city_id", "trip_id", "stop_id"), on=["city_id", "trip_id"], how="inner")
            .join(stops_df.select("city_id", "stop_id", "stop_lon", "stop_lat"), on=["city_id", "stop_id"], how="inner")
            .select("city_id", "route_id", "direction_id", "shape_id", "stop_id", "stop_lon", "stop_lat")
            .distinct()
        )

        projected_stops_df = (
            trip_stops_df.join(
                tracks_df.select("city_id", "route_id", "direction_id", "shape_id", "wkt"),
                on=["city_id", "route_id", "direction_id", "shape_id"],
                how="inner",
            )
            .groupBy("city_id", "route_id", "direction_id", "shape_id")
            .applyInPandas(_project_stops_pandas, schema=ROUTE_STOPS_SCHEMA)
        )
        _replace_city_or_all(spark, stops_table, projected_stops_df, city_id)
    finally:
        tracks_df.unpersist()

    print(f"[route_geometry city={city_id or 'all'}] Rebuilt {tracks_table} and {stops_table}")


def main() -> None:
    """Точка входа CLI для пересчёта 1D-геометрии маршрутов в Iceberg Silver."""
    spark = create_spark_session("TransitPulseRouteGeometry")
    try:
        rebuild_route_geometry(spark)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
