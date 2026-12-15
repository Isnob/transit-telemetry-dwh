from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import IntegerType, LongType, StringType, StructField, StructType
from shapely.geometry import LineString

from src.config import ICEBERG_CATALOG
from src.lakehouse.geometry import line_from_wkt, project_point
from src.lakehouse.spark_session import create_spark_session, ensure_namespaces

MSK_TZ = ZoneInfo("Europe/Moscow")

MAX_DIST_DEG = 0.0015  # ~85-165 м от линии трека
MAX_JUMP_POS = 0.15    # Скачок > 15% маршрута — вероятный телепорт GPS
MAX_JUMP_SEC = 120     # Окно (2 мин), в котором скачок считается телепортом

FCT_TRIPS_TABLE = f"{ICEBERG_CATALOG}.facts.fct_trips"
FCT_ARRIVALS_TABLE = f"{ICEBERG_CATALOG}.facts.fct_stop_arrivals"
SILVER_PINGS_TABLE = f"{ICEBERG_CATALOG}.silver.vehicle_positions"
ROUTE_TRACKS_TABLE = f"{ICEBERG_CATALOG}.silver.route_tracks"
ROUTE_STOPS_TABLE = f"{ICEBERG_CATALOG}.silver.route_stops"

FCT_ARRIVALS_SCHEMA = StructType(
    [
        StructField("city_id", StringType(), False),
        StructField("trip_id", LongType(), False),
        StructField("route_id", StringType(), False),
        StructField("direction_id", IntegerType(), False),
        StructField("vehicle_id", StringType(), False),
        StructField("stop_id", StringType(), False),
        StructField("arrival_ts", LongType(), False),
    ]
)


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


def ensure_arrivals_table(spark: SparkSession) -> None:
    """Создаёт таблицу фактов fct_stop_arrivals в Iceberg, если её ещё нет."""
    ensure_namespaces(spark)
    spark.sql(
        f"""
        CREATE TABLE IF NOT EXISTS {FCT_ARRIVALS_TABLE} (
            city_id STRING,
            trip_id BIGINT,
            route_id STRING,
            direction_id INT,
            vehicle_id STRING,
            stop_id STRING,
            arrival_ts BIGINT,
            created_at TIMESTAMP
        )
        USING iceberg
        PARTITIONED BY (city_id)
        """
    )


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


def _load_unprocessed_trips(spark: SparkSession, route_id: str | None = None) -> list[TripRow]:
    """Загружает рейсы из fct_trips, для которых ещё не рассчитаны прибытия."""
    if not spark.catalog.tableExists(FCT_TRIPS_TABLE):
        return []

    trips_df = spark.table(FCT_TRIPS_TABLE)
    if route_id is not None:
        trips_df = trips_df.filter(F.col("route_id") == route_id)

    arrivals_df = spark.table(FCT_ARRIVALS_TABLE).select("trip_id").distinct()
    pending_df = trips_df.join(arrivals_df, trips_df["id"] == arrivals_df["trip_id"], how="left_anti")

    rows = pending_df.orderBy("city_id", "route_id", "start_ts").collect()
    return [
        TripRow(
            trip_id=int(r.id),
            city_id=str(r.city_id),
            route_id=str(r.route_id),
            vehicle_id=str(r.vehicle_id),
            direction_id=int(r.direction_id),
            start_ts=int(r.start_ts),
            end_ts=int(r.end_ts),
        )
        for r in rows
    ]


def _load_geometry_and_stops(
    spark: SparkSession,
) -> tuple[dict[tuple[str, str, int], LineString], dict[tuple[str, str, int], list[RouteStop]]]:
    """Загружает главные треки (WKT -> LineString) и остановки направлений из Iceberg Silver."""
    if not spark.catalog.tableExists(ROUTE_TRACKS_TABLE) or not spark.catalog.tableExists(ROUTE_STOPS_TABLE):
        return {}, {}

    main_tracks_rows = spark.sql(
        f"""
        WITH ranked AS (
            SELECT
                city_id,
                route_id,
                direction_id,
                shape_id,
                wkt,
                ROW_NUMBER() OVER (
                    PARTITION BY city_id, route_id, direction_id
                    ORDER BY length_m DESC
                ) AS rn
            FROM {ROUTE_TRACKS_TABLE}
        )
        SELECT city_id, route_id, direction_id, shape_id, wkt
        FROM ranked
        WHERE rn = 1
        """
    ).collect()

    lines: dict[tuple[str, str, int], LineString] = {}
    main_shapes: dict[tuple[str, str, int], str] = {}
    for r in main_tracks_rows:
        key = (str(r.city_id), str(r.route_id), int(r.direction_id))
        lines[key] = line_from_wkt(str(r.wkt))
        main_shapes[key] = str(r.shape_id)

    stops_rows = spark.sql(
        f"""
        SELECT city_id, route_id, direction_id, shape_id, stop_id, stop_pos
        FROM {ROUTE_STOPS_TABLE}
        ORDER BY city_id, route_id, direction_id, stop_pos
        """
    ).collect()

    stops_by_dir: dict[tuple[str, str, int], list[RouteStop]] = defaultdict(list)
    for r in stops_rows:
        key = (str(r.city_id), str(r.route_id), int(r.direction_id))
        if main_shapes.get(key) == str(r.shape_id):
            stops_by_dir[key].append(RouteStop(str(r.stop_id), float(r.stop_pos)))

    return lines, dict(stops_by_dir)


def _save_arrivals_iceberg(spark: SparkSession, arrivals: list[StopArrival]) -> int:
    """Сохраняет прибытия в fct_stop_arrivals через Iceberg MERGE INTO."""
    if not arrivals:
        return 0

    before_cnt = spark.table(FCT_ARRIVALS_TABLE).count()
    rows = [
        (a.city_id, a.trip_id, a.route_id, a.direction_id, a.vehicle_id, a.stop_id, a.arrival_ts)
        for a in arrivals
    ]
    df = spark.createDataFrame(rows, schema=FCT_ARRIVALS_SCHEMA).withColumn("created_at", F.current_timestamp())
    df.createOrReplaceTempView("new_arrivals_stage")
    spark.sql(
        f"""
        MERGE INTO {FCT_ARRIVALS_TABLE} AS target
        USING new_arrivals_stage AS source
        ON target.trip_id = source.trip_id
           AND target.stop_id = source.stop_id
        WHEN NOT MATCHED THEN INSERT *
        """
    )
    after_cnt = spark.table(FCT_ARRIVALS_TABLE).count()
    return int(after_cnt - before_cnt)


def run_detect_arrivals(
    spark: SparkSession,
    route_id: str | None = None,
) -> tuple[dict[str, int], list[TripRow]]:
    """Рассчитывает и сохраняет прибытия на остановки для необработанных рейсов в Iceberg."""
    ensure_arrivals_table(spark)
    trips = _load_unprocessed_trips(spark, route_id=route_id)
    if not trips:
        print("No unprocessed trips found; skipping detect_arrivals")
        return {"trips_processed": 0, "routes": 0, "saved": 0}, []

    lines, stops_by_dir = _load_geometry_and_stops(spark)
    min_start = min(t.start_ts for t in trips)
    max_end = max(t.end_ts for t in trips)

    trip_keys = {(t.city_id, t.route_id, t.vehicle_id) for t in trips}
    pings_df = (
        spark.table(SILVER_PINGS_TABLE)
        .filter((F.col("event_ts") >= min_start) & (F.col("event_ts") <= max_end))
        .select("city_id", "route_id", "vehicle_id", "event_ts", "lon", "lat")
    )
    if route_id is not None:
        pings_df = pings_df.filter(F.col("route_id") == route_id)

    pings_by_vehicle: dict[tuple[str, str, str], list[tuple[int, float, float]]] = defaultdict(list)
    for r in pings_df.orderBy("event_ts").toLocalIterator():
        v_key = (str(r.city_id), str(r.route_id), str(r.vehicle_id))
        if v_key in trip_keys:
            pings_by_vehicle[v_key].append((int(r.event_ts), float(r.lon), float(r.lat)))

    all_arrivals: list[StopArrival] = []
    routes_seen: set[tuple[str, str]] = set()
    for trip in trips:
        dir_key = (trip.city_id, trip.route_id, trip.direction_id)
        line = lines.get(dir_key)
        stops = stops_by_dir.get(dir_key, [])
        if line is None or not stops:
            continue

        raw_pings = pings_by_vehicle.get((trip.city_id, trip.route_id, trip.vehicle_id), [])
        projected_pings: list[tuple[int, float]] = []
        for ts, lon, lat in raw_pings:
            if trip.start_ts <= ts <= trip.end_ts:
                pos = project_point(line, lon, lat, MAX_DIST_DEG)
                if pos is not None:
                    projected_pings.append((ts, pos))

        arrivals = interpolate_arrivals(trip, projected_pings, stops)
        all_arrivals.extend(arrivals)
        routes_seen.add((trip.city_id, trip.route_id))

    saved = _save_arrivals_iceberg(spark, all_arrivals)
    stats = {"trips_processed": len(trips), "routes": len(routes_seen), "saved": saved}
    return stats, trips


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
    args = parse_args()
    spark = create_spark_session("TransitPulseDetectArrivals")
    try:
        stats, trips = run_detect_arrivals(spark, route_id=args.route)
        print(
            f"Processed {stats['trips_processed']} new trips across {stats['routes']} routes, "
            f"saved {stats['saved']} arrivals"
        )
        if args.route and trips:
            first_trip = trips[0]
            print(
                f"\nSample arrivals for trip_id={first_trip.trip_id} "
                f"(city={first_trip.city_id}, veh={first_trip.vehicle_id}, dir={first_trip.direction_id}):"
            )
            sample_rows = spark.sql(
                f"""
                SELECT a.stop_id, s.stop_name, a.arrival_ts
                FROM {FCT_ARRIVALS_TABLE} a
                JOIN {ICEBERG_CATALOG}.gtfs_static.stops s
                    ON s.city_id = a.city_id AND s.stop_id = a.stop_id
                WHERE a.trip_id = {first_trip.trip_id}
                ORDER BY a.arrival_ts
                LIMIT 8
                """
            ).collect()
            for r in sample_rows:
                print(f"  {format_time(int(r.arrival_ts))} | {r.stop_id:<6} | {r.stop_name}")
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
