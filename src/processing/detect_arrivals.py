from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from src.config import get_lakehouse_config
from src.processing.time_utils import utc_dt

if TYPE_CHECKING:
    import pandas as pd
    from pyspark.sql import SparkSession

MSK_TZ = ZoneInfo("Europe/Moscow")

MAX_DIST_DEG = 0.0015  # ~85-165 м от линии трека
MAX_JUMP_POS = 0.15    # Скачок > 15% маршрута — вероятный телепорт GPS
MAX_JUMP_SEC = 120     # Окно (2 мин), в котором скачок считается телепортом


@dataclass(frozen=True)
class TripRow:
    """Рейс из таблицы fct_trips."""

    trip_id: int
    city_id: str
    route_id: str
    vehicle_id: str
    direction_id: int
    start_ts: int
    end_ts: int


@dataclass(frozen=True)
class RouteStop:
    """Остановка на линейке маршрута (0.0 .. 1.0)."""

    stop_id: str
    stop_pos: float


@dataclass(frozen=True)
class StopArrival:
    """Фактическое время прохождения остановки в рамках рейса."""

    city_id: str
    trip_id: int
    route_id: str
    direction_id: int
    vehicle_id: str
    stop_id: str
    arrival_ts: int


def interpolate_arrivals(
    trip: TripRow,
    pings: list[tuple[int, float]],
    stops: list[RouteStop],
) -> list[StopArrival]:
    """Линейно интерполирует время прохождения остановок между соседними пингами."""
    if len(pings) < 2 or not stops:
        return []

    arrivals: list[StopArrival] = []
    prev_ts, prev_pos = pings[0]
    stop_idx = 0

    # Пропускаем остановки, которые уже остались позади первого пинга
    while stop_idx < len(stops) and stops[stop_idx].stop_pos < prev_pos:
        stop_idx += 1

    for ts, pos in pings[1:]:
        # Пропускаем явный телепорт вдоль линии маршрута
        if (ts - prev_ts) < MAX_JUMP_SEC and abs(pos - prev_pos) > MAX_JUMP_POS:
            continue

        if pos > prev_pos:
            while stop_idx < len(stops) and stops[stop_idx].stop_pos <= pos:
                stop = stops[stop_idx]
                fraction = max(0.0, min(1.0, (stop.stop_pos - prev_pos) / (pos - prev_pos)))
                arrival_ts = round(prev_ts + fraction * (ts - prev_ts))
                arrivals.append(
                    StopArrival(
                        city_id=trip.city_id,
                        trip_id=trip.trip_id,
                        route_id=trip.route_id,
                        direction_id=trip.direction_id,
                        vehicle_id=trip.vehicle_id,
                        stop_id=stop.stop_id,
                        arrival_ts=arrival_ts,
                    )
                )
                stop_idx += 1

        prev_ts = ts
        prev_pos = pos

    return arrivals


def ensure_arrivals_table(spark: SparkSession, catalog: str) -> str:
    """Создаёт таблицу фактов fct_stop_arrivals в Iceberg, если её ещё нет."""
    from src.lakehouse.spark_session import ensure_namespaces

    ensure_namespaces(spark, catalog)
    arrivals_table = f"{catalog}.facts.fct_stop_arrivals"
    spark.sql(
        f"""
        CREATE TABLE IF NOT EXISTS {arrivals_table} (
            city_id STRING,
            trip_id BIGINT,
            route_id STRING,
            direction_id INT,
            vehicle_id STRING,
            stop_id STRING,
            arrival_ts BIGINT,
            dt STRING,
            created_at TIMESTAMP
        )
        USING iceberg
        PARTITIONED BY (city_id, dt)
        """
    )
    return arrivals_table


def _detect_arrivals_pandas(pdf: pd.DataFrame) -> pd.DataFrame:
    """Интерполирует прибытия для всех необработанных рейсов одного направления за день."""
    import pandas as pd

    from src.lakehouse.geometry import line_from_wkt, project_point

    columns = [
        "city_id",
        "trip_id",
        "route_id",
        "direction_id",
        "vehicle_id",
        "stop_id",
        "arrival_ts",
        "dt",
    ]
    city_id = str(pdf["city_id"].iloc[0])
    route_id = str(pdf["route_id"].iloc[0])
    direction_id = int(pdf["direction_id"].iloc[0])

    line = line_from_wkt(str(pdf["wkt"].iloc[0]))
    stops_raw = json.loads(str(pdf["stops_json"].iloc[0]))
    stops = [RouteStop(stop_id=str(s["stop_id"]), stop_pos=float(s["stop_pos"])) for s in stops_raw]
    if not stops:
        return pd.DataFrame(columns=columns)

    records = []
    for trip_id, trip_pdf in pdf.groupby("trip_id", sort=False):
        ordered = trip_pdf.sort_values("event_ts")
        trip = TripRow(
            trip_id=int(trip_id),
            city_id=city_id,
            route_id=route_id,
            vehicle_id=str(ordered["vehicle_id"].iloc[0]),
            direction_id=direction_id,
            start_ts=int(ordered["start_ts"].iloc[0]),
            end_ts=int(ordered["end_ts"].iloc[0]),
        )
        projected_pings: list[tuple[int, float]] = []
        for ts, lon, lat in zip(
            ordered["event_ts"].astype(int),
            ordered["lon"].astype(float),
            ordered["lat"].astype(float),
            strict=True,
        ):
            pos = project_point(line, lon, lat, MAX_DIST_DEG)
            if pos is not None:
                projected_pings.append((ts, pos))

        for arrival in interpolate_arrivals(trip, projected_pings, stops):
            records.append(
                (
                    arrival.city_id,
                    arrival.trip_id,
                    arrival.route_id,
                    arrival.direction_id,
                    arrival.vehicle_id,
                    arrival.stop_id,
                    arrival.arrival_ts,
                    utc_dt(arrival.arrival_ts),
                )
            )

    return pd.DataFrame(records, columns=columns)


def run_detect_arrivals(
    spark: SparkSession,
    route_id: str | None = None,
    catalog: str | None = None,
) -> int:
    """Распределённо рассчитывает и сливает прибытия на остановки в facts.fct_stop_arrivals."""
    from pyspark.sql import Window
    from pyspark.sql import functions as F
    from pyspark.sql.types import (
        IntegerType,
        LongType,
        StringType,
        StructField,
        StructType,
    )

    target_catalog = catalog or get_lakehouse_config().iceberg_catalog
    arrivals_table = ensure_arrivals_table(spark, target_catalog)
    trips_table = f"{target_catalog}.facts.fct_trips"
    silver_table = f"{target_catalog}.silver.vehicle_positions"
    tracks_table = f"{target_catalog}.silver.route_tracks"
    stops_table = f"{target_catalog}.silver.route_stops"

    if (
        not spark.catalog.tableExists(trips_table)
        or not spark.catalog.tableExists(tracks_table)
        or not spark.catalog.tableExists(stops_table)
    ):
        print("Required trips or route geometry tables do not exist yet; skipping detect_arrivals")
        return 0

    trips_df = spark.table(trips_table)
    existing_arrivals_df = spark.table(arrivals_table)
    if route_id is not None:
        trips_df = trips_df.filter(F.col("route_id") == route_id)
        existing_arrivals_df = existing_arrivals_df.filter(F.col("route_id") == route_id)

    pending_trips_df = (
        trips_df.join(
            existing_arrivals_df.select("trip_id").distinct(),
            trips_df["id"] == existing_arrivals_df["trip_id"],
            how="left_anti",
        )
        .select(
            F.col("id").alias("trip_id"),
            "city_id",
            "route_id",
            "vehicle_id",
            "direction_id",
            "start_ts",
            "end_ts",
            F.col("dt").alias("trip_dt"),
        )
        .cache()
    )

    try:
        bounds = pending_trips_df.agg(
            F.min("trip_dt").alias("min_dt"),
            F.min("start_ts").alias("min_start_ts"),
            F.max("end_ts").alias("max_end_ts"),
        ).first()
        if bounds is None or bounds.min_dt is None:
            print("No unprocessed trips found; skipping detect_arrivals")
            return 0

        max_end_dt = utc_dt(int(bounds.max_end_ts))
        pings_df = (
            spark.table(silver_table)
            .filter(
                F.col("dt").between(str(bounds.min_dt), max_end_dt)
                & F.col("event_ts").between(int(bounds.min_start_ts), int(bounds.max_end_ts))
            )
            .select("city_id", "route_id", "vehicle_id", "event_ts", "lon", "lat")
        )
        if route_id is not None:
            pings_df = pings_df.filter(F.col("route_id") == route_id)

        tracks_df = spark.table(tracks_table)
        stops_df = spark.table(stops_table)
        if route_id is not None:
            tracks_df = tracks_df.filter(F.col("route_id") == route_id)
            stops_df = stops_df.filter(F.col("route_id") == route_id)

        rank_win = Window.partitionBy("city_id", "route_id", "direction_id").orderBy(F.col("length_m").desc())
        main_tracks_df = (
            tracks_df.withColumn("_rn", F.row_number().over(rank_win))
            .filter(F.col("_rn") == 1)
            .select("city_id", "route_id", "direction_id", "shape_id", "wkt")
        )

        dir_geom_stops_df = (
            main_tracks_df.join(
                stops_df.select("city_id", "route_id", "direction_id", "shape_id", "stop_id", "stop_pos"),
                on=["city_id", "route_id", "direction_id", "shape_id"],
                how="inner",
            )
            .groupBy("city_id", "route_id", "direction_id", "wkt")
            .agg(
                F.to_json(F.sort_array(F.collect_list(F.struct("stop_pos", "stop_id")))).alias("stops_json")
            )
        )

        joined_df = (
            pending_trips_df.join(pings_df, on=["city_id", "route_id", "vehicle_id"], how="inner")
            .filter((F.col("event_ts") >= F.col("start_ts")) & (F.col("event_ts") <= F.col("end_ts")))
            .join(dir_geom_stops_df, on=["city_id", "route_id", "direction_id"], how="inner")
        )

        output_schema = StructType(
            [
                StructField("city_id", StringType(), False),
                StructField("trip_id", LongType(), False),
                StructField("route_id", StringType(), False),
                StructField("direction_id", IntegerType(), False),
                StructField("vehicle_id", StringType(), False),
                StructField("stop_id", StringType(), False),
                StructField("arrival_ts", LongType(), False),
                StructField("dt", StringType(), False),
            ]
        )

        arrivals_df = (
            joined_df.groupBy("city_id", "route_id", "direction_id", "trip_dt")
            .applyInPandas(_detect_arrivals_pandas, schema=output_schema)
            .withColumn("created_at", F.current_timestamp())
            .cache()
        )
        try:
            saved_cnt = arrivals_df.count()
            if saved_cnt > 0:
                arrivals_df.createOrReplaceTempView("new_arrivals_stage")
                spark.sql(
                    f"""
                    MERGE INTO {arrivals_table} AS target
                    USING new_arrivals_stage AS source
                    ON target.city_id = source.city_id
                       AND target.dt = source.dt
                       AND target.trip_id = source.trip_id
                       AND target.stop_id = source.stop_id
                    WHEN NOT MATCHED THEN INSERT *
                    """
                )
            return int(saved_cnt)
        finally:
            arrivals_df.unpersist()
    finally:
        pending_trips_df.unpersist()


def format_time(ts: int) -> str:
    """Переводит Unix-время в строку ЧЧ:ММ:СС по Москве."""
    return datetime.fromtimestamp(ts, tz=MSK_TZ).strftime("%H:%M:%S")


def parse_args() -> argparse.Namespace:
    """Разбирает аргументы командной строки."""
    parser = argparse.ArgumentParser(description="Интерполяция прибытий на остановки для рейсов fct_trips (Iceberg).")
    parser.add_argument("--route", type=str, default=None, help="Обработать только один route_id")
    return parser.parse_args()


def main() -> None:
    """Рассчитывает и сохраняет прибытия на остановки для необработанных рейсов."""
    from src.lakehouse.spark_session import create_spark_session

    args = parse_args()
    catalog = get_lakehouse_config().iceberg_catalog
    spark = create_spark_session("TransitPulseDetectArrivals")
    try:
        arrivals_cnt = run_detect_arrivals(spark, route_id=args.route, catalog=catalog)
        print(f"Interpolated and merged {arrivals_cnt} stop arrivals into {catalog}.facts.fct_stop_arrivals")
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
