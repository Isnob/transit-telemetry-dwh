from __future__ import annotations

import argparse
import hashlib
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from statistics import median
from zoneinfo import ZoneInfo

from pyspark.sql import SparkSession, Window
from pyspark.sql import functions as F
from pyspark.sql.types import IntegerType, LongType, StringType, StructField, StructType
from shapely.geometry import LineString

from src.config import ICEBERG_CATALOG
from src.lakehouse.geometry import line_from_wkt, project_point
from src.lakehouse.spark_session import create_spark_session, ensure_namespaces

MSK_TZ = ZoneInfo("Europe/Moscow")

# Пороги для определения рейса
START_ZONE_MAX = 0.03       # До 3% маршрута — автобус на стартовой конечной
FINISH_ZONE_MIN = 0.95      # С 95% маршрута — автобус доехал до финишной конечной
MAX_SILENCE_SEC = 20 * 60   # Пауза > 20 мин (глушилка/парк) сбрасывает текущий старт
MIN_TRIP_FLOOR_SEC = 3 * 60 # Минимальная длительность даже для коротких маршрутов
MAX_AVG_SPEED_MS = 18.0     # ~65 км/ч — потолок средней скорости по всему рейсу
MIN_TRIP_POINTS = 10        # Минимум точек в реальном рейсе
MAX_JUMP_POS = 0.15         # Скачок > 15% маршрута — вероятный телепорт GPS
MAX_JUMP_SEC = 120          # Окно (2 мин), в котором скачок считается телепортом
MAX_DIST_DEG = 0.0015       # ~85-165 м от линии трека

FCT_TRIPS_TABLE = f"{ICEBERG_CATALOG}.facts.fct_trips"
SILVER_PINGS_TABLE = f"{ICEBERG_CATALOG}.silver.vehicle_positions"
ROUTE_TRACKS_TABLE = f"{ICEBERG_CATALOG}.silver.route_tracks"

FCT_TRIPS_SCHEMA = StructType(
    [
        StructField("id", LongType(), False),
        StructField("city_id", StringType(), False),
        StructField("route_id", StringType(), False),
        StructField("vehicle_id", StringType(), False),
        StructField("direction_id", IntegerType(), False),
        StructField("start_ts", LongType(), False),
        StructField("end_ts", LongType(), False),
        StructField("duration_sec", IntegerType(), False),
    ]
)


@dataclass(frozen=True)
class Trip:
    """Завершённый рейс одного ТС от конечной А до конечной Б."""

    city_id: str
    route_id: str
    vehicle_id: str
    direction_id: int
    start_ts: int
    end_ts: int

    @property
    def duration_sec(self) -> int:
        """Длительность рейса в секундах."""
        return self.end_ts - self.start_ts

    @property
    def duration_min(self) -> float:
        """Длительность рейса в минутах."""
        return self.duration_sec / 60

    @property
    def trip_id(self) -> int:
        """Детерминированный 63-битный идентификатор рейса для Iceberg."""
        return make_trip_id(self.city_id, self.route_id, self.vehicle_id, self.direction_id, self.start_ts)


def make_trip_id(city_id: str, route_id: str, vehicle_id: str, direction_id: int, start_ts: int) -> int:
    """Генерирует стабильный положительный BIGINT-ключ рейса по его бизнес-ключу."""
    key = f"{city_id}:{route_id}:{vehicle_id}:{direction_id}:{start_ts}"
    digest = hashlib.blake2b(key.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big") & ((1 << 63) - 1)


def min_trip_sec_for_length(length_m: float) -> int:
    """Адаптивный порог минимальной длительности рейса по длине маршрута."""
    return max(MIN_TRIP_FLOOR_SEC, int(length_m / MAX_AVG_SPEED_MS))


class DirectionTracker:
    """Следит за движением одного автобуса в одном направлении и ловит полные рейсы."""

    def __init__(self, min_trip_sec: int) -> None:
        self.min_trip_sec = min_trip_sec
        self.start_ts: int | None = None
        self.prev_ts: int | None = None
        self.prev_pos: float | None = None
        self.points_in_trip = 0

    def process_point(self, ts: int, pos: float) -> tuple[int, int] | None:
        """Обрабатывает очередной пинг; если рейс завершился — возвращает (start_ts, end_ts)."""
        # 1. Если долго не было пингов — сбрасываем незавершённый рейс
        if self.prev_ts is not None and (ts - self.prev_ts) > MAX_SILENCE_SEC:
            self.start_ts = None

        # 2. Пропускаем явный телепорт вдоль линии маршрута (и не запоминаем его как prev_pos)
        if (
            self.prev_ts is not None
            and self.prev_pos is not None
            and (ts - self.prev_ts) < MAX_JUMP_SEC
            and abs(pos - self.prev_pos) > MAX_JUMP_POS
        ):
            return None

        finished_trip: tuple[int, int] | None = None

        # 3. Пока автобус на конечной — просто обновляем время старта
        if pos <= START_ZONE_MAX:
            self.start_ts = ts
            self.points_in_trip = 1
        elif self.start_ts is not None:
            self.points_in_trip += 1
            # 4. Доехал до финиша — фиксируем рейс, если он не подозрительно короткий
            if pos >= FINISH_ZONE_MIN:
                duration_sec = ts - self.start_ts
                if duration_sec >= self.min_trip_sec and self.points_in_trip >= MIN_TRIP_POINTS:
                    finished_trip = (self.start_ts, ts)
                self.start_ts = None

        self.prev_ts = ts
        self.prev_pos = pos
        return finished_trip


def ensure_trips_table(spark: SparkSession) -> None:
    """Создаёт таблицу фактов fct_trips в Iceberg, если её ещё нет."""
    ensure_namespaces(spark)
    spark.sql(
        f"""
        CREATE TABLE IF NOT EXISTS {FCT_TRIPS_TABLE} (
            id BIGINT,
            city_id STRING,
            route_id STRING,
            vehicle_id STRING,
            direction_id INT,
            start_ts BIGINT,
            end_ts BIGINT,
            duration_sec INT,
            created_at TIMESTAMP
        )
        USING iceberg
        PARTITIONED BY (city_id)
        """
    )


def _load_main_tracks(spark: SparkSession, route_id: str | None = None) -> dict[tuple[str, str], list[tuple[int, LineString, float]]]:
    """Загружает самый длинный трек каждого направления для маршрутов из Iceberg Silver."""
    if not spark.catalog.tableExists(ROUTE_TRACKS_TABLE):
        return {}

    df = spark.table(ROUTE_TRACKS_TABLE)
    if route_id is not None:
        df = df.filter(F.col("route_id") == route_id)

    rank_win = Window.partitionBy("city_id", "route_id", "direction_id").orderBy(F.col("length_m").desc())
    rows = (
        df.withColumn("_rn", F.row_number().over(rank_win))
        .filter(F.col("_rn") == 1)
        .select("city_id", "route_id", "direction_id", "wkt", "length_m")
        .collect()
    )

    tracks_by_route: dict[tuple[str, str], list[tuple[int, LineString, float]]] = defaultdict(list)
    for r in rows:
        tracks_by_route[(str(r.city_id), str(r.route_id))].append(
            (int(r.direction_id), line_from_wkt(str(r.wkt)), float(r.length_m))
        )
    return dict(tracks_by_route)


def _save_trips_iceberg(spark: SparkSession, trips: list[Trip]) -> int:
    """Сохраняет новые рейсы в fct_trips через Iceberg MERGE INTO и возвращает число вставленных строк."""
    if not trips:
        return 0

    before_cnt = spark.table(FCT_TRIPS_TABLE).count()
    rows = [
        (t.trip_id, t.city_id, t.route_id, t.vehicle_id, t.direction_id, t.start_ts, t.end_ts, t.duration_sec)
        for t in trips
    ]
    df = spark.createDataFrame(rows, schema=FCT_TRIPS_SCHEMA).withColumn("created_at", F.current_timestamp())
    df.createOrReplaceTempView("new_trips_stage")
    spark.sql(
        f"""
        MERGE INTO {FCT_TRIPS_TABLE} AS target
        USING new_trips_stage AS source
        ON target.city_id = source.city_id
           AND target.route_id = source.route_id
           AND target.vehicle_id = source.vehicle_id
           AND target.direction_id = source.direction_id
           AND target.start_ts = source.start_ts
        WHEN NOT MATCHED THEN INSERT *
        """
    )
    after_cnt = spark.table(FCT_TRIPS_TABLE).count()
    return int(after_cnt - before_cnt)


def run_detect_trips(
    spark: SparkSession,
    route_id: str | None = None,
    since_ts: int | None = None,
) -> tuple[dict[str, int], list[Trip]]:
    """Нарезает GPS-пинги из Iceberg Silver на рейсы и сохраняет в fct_trips."""
    ensure_trips_table(spark)
    if not spark.catalog.tableExists(SILVER_PINGS_TABLE):
        print("Silver pings table does not exist yet; skipping detect_trips")
        return {"routes": 0, "found": 0, "saved": 0}, []

    tracks_by_route = _load_main_tracks(spark, route_id=route_id)
    if not tracks_by_route:
        print("No route tracks found in Silver; skipping detect_trips")
        return {"routes": 0, "found": 0, "saved": 0}, []

    pings_df = spark.table(SILVER_PINGS_TABLE).select("city_id", "route_id", "vehicle_id", "event_ts", "lon", "lat")
    if route_id is not None:
        pings_df = pings_df.filter(F.col("route_id") == route_id)
    if since_ts is not None:
        pings_df = pings_df.filter(F.col("event_ts") >= since_ts)

    pings_iter = pings_df.orderBy("city_id", "route_id", "vehicle_id", "event_ts").toLocalIterator()

    all_trips: list[Trip] = []
    routes_seen: set[tuple[str, str]] = set()
    current_key: tuple[str, str, str] | None = None
    trackers: dict[int, DirectionTracker] = {}

    for row in pings_iter:
        c_id = str(row.city_id)
        r_id = str(row.route_id)
        v_id = str(row.vehicle_id)
        route_tracks = tracks_by_route.get((c_id, r_id))
        if not route_tracks:
            continue

        routes_seen.add((c_id, r_id))
        veh_key = (c_id, r_id, v_id)
        if veh_key != current_key:
            current_key = veh_key
            trackers = {}

        ts = int(row.event_ts)
        lon = float(row.lon)
        lat = float(row.lat)

        for d_id, line, length_m in route_tracks:
            pos = project_point(line, lon, lat, MAX_DIST_DEG)
            if pos is None:
                continue
            if d_id not in trackers:
                trackers[d_id] = DirectionTracker(min_trip_sec_for_length(length_m))
            finished = trackers[d_id].process_point(ts, pos)
            if finished is not None:
                start_ts, end_ts = finished
                all_trips.append(Trip(c_id, r_id, v_id, d_id, start_ts, end_ts))

    all_trips.sort(key=lambda trip: (trip.city_id, trip.route_id, trip.vehicle_id, trip.start_ts))
    saved = _save_trips_iceberg(spark, all_trips)
    stats = {"routes": len(routes_seen), "found": len(all_trips), "saved": saved}
    return stats, all_trips


def format_time(ts: int) -> str:
    """Переводит Unix-время в читаемую строку ЧЧ:ММ:СС по Москве."""
    return datetime.fromtimestamp(ts, tz=MSK_TZ).strftime("%H:%M:%S")


def print_report(trips: list[Trip]) -> None:
    """Печатает таблицу найденных рейсов для одного маршрута."""
    print(f"{'CITY':<8} {'VEH':<8} {'DIR':>3} {'START':>8} {'END':>8} {'DUR_M':>6}")
    print("-" * 46)
    for trip in trips:
        print(
            f"{trip.city_id:<8} {trip.vehicle_id:<8} {trip.direction_id:>3} "
            f"{format_time(trip.start_ts):>8} {format_time(trip.end_ts):>8} "
            f"{trip.duration_min:>6.1f}"
        )


def parse_args() -> argparse.Namespace:
    """Разбирает аргументы командной строки."""
    parser = argparse.ArgumentParser(description="Детектор полных рейсов по пингам GTFS-RT (Iceberg + Shapely).")
    parser.add_argument("--route", type=str, default=None, help="Обработать только один route_id")
    parser.add_argument(
        "--since-hours",
        type=float,
        default=None,
        help="Брать только пинги за последние N часов (для инкрементального запуска)",
    )
    return parser.parse_args()


def main() -> None:
    """Запускает поиск рейсов по всем городам/маршрутам и сохраняет в Iceberg fct_trips."""
    args = parse_args()
    since_ts = int(time.time() - args.since_hours * 3600) if args.since_hours else None

    spark = create_spark_session("TransitPulseDetectTrips")
    try:
        stats, all_trips = run_detect_trips(spark, route_id=args.route, since_ts=since_ts)
    finally:
        spark.stop()

    if args.route and all_trips:
        print_report(all_trips)

    skipped = stats["found"] - stats["saved"]
    print(f"\nRoutes processed: {stats['routes']}, Total trips found: {stats['found']}")
    print(f"Iceberg: saved {stats['saved']} new trips, skipped {skipped} duplicates")
    if all_trips:
        durations = [trip.duration_min for trip in all_trips]
        print(
            f"Duration (min): min={min(durations):.1f}m, "
            f"median={median(durations):.1f}m, max={max(durations):.1f}m"
        )


if __name__ == "__main__":
    main()
