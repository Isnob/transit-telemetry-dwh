from __future__ import annotations

import pandas as pd
from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F
from pyspark.sql.types import (
    BooleanType,
    DoubleType,
    IntegerType,
    StringType,
    StructField,
    StructType,
)

from src.config import env
from src.utils import (
    build_track_line,
    create_spark_session,
    ensure_namespaces,
    is_closed_loop,
    line_from_wkt,
    linestring_length_m,
    project_stops_along_track,
)

SHAPE_GEOM_SCHEMA = StructType(
    [
        StructField("city_id", StringType(), False),
        StructField("shape_id", StringType(), False),
        StructField("wkt", StringType(), False),
        StructField("length_m", DoubleType(), False),
        StructField("is_circular", BooleanType(), False),
    ]
)

FALLBACK_TRACK_SCHEMA = StructType(
    [
        StructField("city_id", StringType(), False),
        StructField("route_id", StringType(), False),
        StructField("direction_id", IntegerType(), False),
        StructField("shape_id", StringType(), False),
        StructField("wkt", StringType(), False),
        StructField("length_m", DoubleType(), False),
        StructField("trips_cnt", IntegerType(), False),
        StructField("is_circular", BooleanType(), False),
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


def select_main_tracks(tracks_df: DataFrame) -> DataFrame:
    """Выбирает основную трассу каждого (city_id, route_id, direction_id) по числу рейсов, затем по длине."""
    order_cols = []
    if "trips_cnt" in tracks_df.columns:
        order_cols.append(F.coalesce(F.col("trips_cnt"), F.lit(0)).desc())
    order_cols.extend([F.col("length_m").desc(), F.col("shape_id").asc()])
    rank_win = Window.partitionBy("city_id", "route_id", "direction_id").orderBy(*order_cols)
    return tracks_df.withColumn("_rn", F.row_number().over(rank_win)).filter(F.col("_rn") == 1).drop("_rn")


def ensure_route_geometry_tables(spark: SparkSession, catalog: str) -> tuple[str, str]:
    """Создаёт и при необходимости эволюционирует таблицы silver.route_tracks и silver.route_stops."""
    ensure_namespaces(spark, catalog)
    tracks_table = f"{catalog}.silver.route_tracks"
    stops_table = f"{catalog}.silver.route_stops"
    spark.sql(
        f"""
        CREATE TABLE IF NOT EXISTS {tracks_table} (
            city_id STRING,
            route_id STRING,
            direction_id INT,
            shape_id STRING,
            wkt STRING,
            length_m DOUBLE,
            trips_cnt INT,
            is_circular BOOLEAN
        )
        USING iceberg
        PARTITIONED BY (city_id)
        """
    )
    existing_track_cols = set(spark.table(tracks_table).columns)
    missing_track_cols = [
        ddl
        for col_name, ddl in (("trips_cnt", "trips_cnt INT"), ("is_circular", "is_circular BOOLEAN"))
        if col_name not in existing_track_cols
    ]
    if missing_track_cols:
        spark.sql(f"ALTER TABLE {tracks_table} ADD COLUMNS ({', '.join(missing_track_cols)})")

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
    """Строит WKT, длину и признак кольцевой трассы одного shape_id по отсортированным точкам."""
    columns = ["city_id", "shape_id", "wkt", "length_m", "is_circular"]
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
        return pd.DataFrame(columns=columns)

    length_m = linestring_length_m(coords)
    if length_m <= 0:
        return pd.DataFrame(columns=columns)

    line = build_track_line(coords)
    return pd.DataFrame(
        [
            {
                "city_id": city_id,
                "shape_id": shape_id,
                "wkt": line.wkt,
                "length_m": length_m,
                "is_circular": is_closed_loop(line),
            }
        ]
    )


def _build_fallback_track_pandas(pdf: pd.DataFrame) -> pd.DataFrame:
    """Строит резервную полилинию маршрута по последовательности его остановок, если shapes.csv пуст."""
    columns = ["city_id", "route_id", "direction_id", "shape_id", "wkt", "length_m", "trips_cnt", "is_circular"]
    city_id = str(pdf["city_id"].iloc[0])
    route_id = str(pdf["route_id"].iloc[0])
    direction_id = int(pdf["direction_id"].iloc[0])
    trips_cnt = int(pdf["trips_cnt"].iloc[0])
    ordered = pdf.sort_values("stop_sequence")
    coords = list(
        zip(
            ordered["stop_lon"].astype(float),
            ordered["stop_lat"].astype(float),
            strict=True,
        )
    )
    if len(coords) < 2:
        return pd.DataFrame(columns=columns)

    length_m = linestring_length_m(coords)
    if length_m <= 0:
        return pd.DataFrame(columns=columns)

    line = build_track_line(coords)
    shape_id = f"fallback:{route_id}:{direction_id}"
    return pd.DataFrame(
        [
            {
                "city_id": city_id,
                "route_id": route_id,
                "direction_id": direction_id,
                "shape_id": shape_id,
                "wkt": line.wkt,
                "length_m": length_m,
                "trips_cnt": trips_cnt,
                "is_circular": is_closed_loop(line),
            }
        ]
    )


def _project_stops_pandas(pdf: pd.DataFrame) -> pd.DataFrame:
    """Проецирует упорядоченные по min_seq остановки траектории (route, direction, shape) на [0.0..1.0]."""
    city_id = str(pdf["city_id"].iloc[0])
    route_id = str(pdf["route_id"].iloc[0])
    direction_id = int(pdf["direction_id"].iloc[0])
    shape_id = str(pdf["shape_id"].iloc[0])
    line = line_from_wkt(str(pdf["wkt"].iloc[0]))

    ordered = pdf.sort_values(["min_seq", "stop_id"])
    ordered_stops = [
        (str(stop_id), float(lon), float(lat))
        for stop_id, lon, lat in zip(
            ordered["stop_id"],
            ordered["stop_lon"].astype(float),
            ordered["stop_lat"].astype(float),
            strict=True,
        )
    ]
    projected = project_stops_along_track(line, ordered_stops)
    records = [(city_id, route_id, direction_id, shape_id, stop_id, pos) for stop_id, pos in projected]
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
    target_catalog = catalog or env("ICEBERG_CATALOG")
    tracks_table, stops_table = ensure_route_geometry_tables(spark, target_catalog)

    all_trips_df = (
        spark.table(f"{target_catalog}.gtfs_static.trips")
        .filter(F.col("route_id").isNotNull() & F.col("trip_id").isNotNull())
        .select(
            "city_id",
            "route_id",
            F.coalesce(F.col("direction_id"), F.lit(0)).cast("int").alias("direction_id"),
            F.nullif(F.trim(F.col("shape_id")), F.lit("")).alias("shape_id"),
            "trip_id",
        )
    )
    shapes_df = spark.table(f"{target_catalog}.gtfs_static.shapes").filter(
        F.col("shape_id").isNotNull()
        & F.col("shape_pt_lon").isNotNull()
        & F.col("shape_pt_lat").isNotNull()
        & F.col("shape_pt_sequence").isNotNull()
    )
    stop_times_df = spark.table(f"{target_catalog}.gtfs_static.stop_times").filter(
        F.col("trip_id").isNotNull() & F.col("stop_id").isNotNull() & F.col("stop_sequence").isNotNull()
    )
    stops_df = spark.table(f"{target_catalog}.gtfs_static.stops").filter(
        F.col("stop_lon").isNotNull() & F.col("stop_lat").isNotNull()
    )

    if city_id:
        all_trips_df = all_trips_df.filter(F.col("city_id") == city_id)
        shapes_df = shapes_df.filter(F.col("city_id") == city_id)
        stop_times_df = stop_times_df.filter(F.col("city_id") == city_id)
        stops_df = stops_df.filter(F.col("city_id") == city_id)

    shaped_trips_df = all_trips_df.filter(F.col("shape_id").isNotNull())
    route_shapes_df = shaped_trips_df.groupBy("city_id", "route_id", "direction_id", "shape_id").agg(
        F.count("*").cast("int").alias("trips_cnt")
    )

    used_shapes_df = route_shapes_df.select("city_id", "shape_id").distinct()
    shape_geoms_df = (
        shapes_df.join(used_shapes_df, on=["city_id", "shape_id"], how="left_semi")
        .select("city_id", "shape_id", "shape_pt_sequence", "shape_pt_lon", "shape_pt_lat")
        .groupBy("city_id", "shape_id")
        .applyInPandas(_build_shape_geometry_pandas, schema=SHAPE_GEOM_SCHEMA)
    )

    shaped_tracks_df = route_shapes_df.join(shape_geoms_df, on=["city_id", "shape_id"], how="inner").select(
        "city_id", "route_id", "direction_id", "shape_id", "wkt", "length_m", "trips_cnt", "is_circular"
    )

    # Fallback для направлений, у которых нет валидного shape в shapes.csv, но есть реальные рейсы >= 2 остановок
    uncovered_trips_df = all_trips_df.join(
        shaped_tracks_df.select("city_id", "route_id", "direction_id").distinct(),
        on=["city_id", "route_id", "direction_id"],
        how="left_anti",
    )
    uncovered_with_stops_df = (
        uncovered_trips_df.join(
            stop_times_df.select("city_id", "trip_id", "stop_id", "stop_sequence"),
            on=["city_id", "trip_id"],
            how="inner",
        )
        .join(stops_df.select("city_id", "stop_id", "stop_lon", "stop_lat"), on=["city_id", "stop_id"], how="inner")
    )
    trip_stop_cnts = (
        uncovered_with_stops_df.groupBy("city_id", "route_id", "direction_id", "trip_id")
        .agg(F.count("*").alias("stop_cnt"))
        .filter(F.col("stop_cnt") >= 2)
    )
    rep_win = Window.partitionBy("city_id", "route_id", "direction_id").orderBy(
        F.col("stop_cnt").desc(), F.col("trip_id").asc()
    )
    rep_trips_df = (
        trip_stop_cnts.withColumn("_rn", F.row_number().over(rep_win))
        .withColumn("trips_cnt", F.count("*").over(Window.partitionBy("city_id", "route_id", "direction_id")).cast("int"))
        .filter(F.col("_rn") == 1)
        .select("city_id", "route_id", "direction_id", "trip_id", "trips_cnt")
    )
    fallback_tracks_df = (
        uncovered_with_stops_df.join(rep_trips_df, on=["city_id", "route_id", "direction_id", "trip_id"], how="inner")
        .groupBy("city_id", "route_id", "direction_id")
        .applyInPandas(_build_fallback_track_pandas, schema=FALLBACK_TRACK_SCHEMA)
    )

    tracks_df = shaped_tracks_df.unionByName(fallback_tracks_df).cache()

    try:
        _replace_city_or_all(spark, tracks_table, tracks_df, city_id)

        trips_with_effective_shape_df = all_trips_df.withColumn(
            "effective_shape_id",
            F.coalesce(
                F.col("shape_id"),
                F.concat(F.lit("fallback:"), F.col("route_id"), F.lit(":"), F.col("direction_id").cast("string")),
            ),
        )
        # Также покрываем случай, когда в trips.csv указан битый shape_id, не найденный в shapes.csv
        fallback_dirs_df = fallback_tracks_df.select(
            "city_id",
            "route_id",
            "direction_id",
            F.col("shape_id").alias("fb_shape_id"),
        )
        resolved_trips_df = (
            trips_with_effective_shape_df.join(
                fallback_dirs_df,
                on=["city_id", "route_id", "direction_id"],
                how="left",
            )
            .select(
                "city_id",
                "route_id",
                "direction_id",
                F.coalesce(F.col("fb_shape_id"), F.col("effective_shape_id")).alias("shape_id"),
                "trip_id",
            )
        )

        trip_stops_df = (
            resolved_trips_df.join(
                stop_times_df.select("city_id", "trip_id", "stop_id", "stop_sequence"),
                on=["city_id", "trip_id"],
                how="inner",
            )
            .join(stops_df.select("city_id", "stop_id", "stop_lon", "stop_lat"), on=["city_id", "stop_id"], how="inner")
            .groupBy("city_id", "route_id", "direction_id", "shape_id", "stop_id", "stop_lon", "stop_lat")
            .agg(F.min("stop_sequence").alias("min_seq"))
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
