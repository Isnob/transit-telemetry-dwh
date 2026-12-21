from __future__ import annotations

import argparse
import hashlib
import json
import time
from dataclasses import dataclass
from datetime import datetime
from statistics import median
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from src.config import env
from src.utils import MAX_DIST_DEG, MAX_JUMP_POS, MAX_JUMP_SEC, utc_dt

if TYPE_CHECKING:
    import pandas as pd
    from pyspark.sql import SparkSession

# Пороги для определения рейса
START_ZONE_MAX = 0.03       # До 3% маршрута — автобус на стартовой конечной
FINISH_ZONE_MIN = 0.95      # С 95% маршрута — автобус доехал до финишной конечной
CIRCULAR_WRAP_MIN = 0.85    # Для кольцевых: прохождение >= 85% перед возвратом в зону старта
CIRCULAR_END_MAX = 0.05     # Для кольцевых: зона замыкания кольца у общей конечной
MAX_SILENCE_SEC = 20 * 60   # Пауза > 20 мин (глушилка/парк) сбрасывает текущий старт
MIN_TRIP_FLOOR_SEC = 3 * 60 # Минимальная длительность даже для коротких маршрутов
MAX_AVG_SPEED_MS = 18.0     # ~65 км/ч — потолок средней скорости по всему рейсу
MIN_TRIP_POINTS = 10        # Минимум точек в реальном рейсе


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
    """Следит за движением одного автобуса в одном направлении и ловит полные рейсы (включая кольцевые)."""

    def __init__(self, min_trip_sec: int, *, is_circular: bool = False) -> None:
        self.min_trip_sec = min_trip_sec
        self.is_circular = is_circular
        self.start_ts: int | None = None
        self.prev_ts: int | None = None
        self.prev_pos: float | None = None
        self.points_in_trip = 0
        self.max_pos_in_trip = 0.0

    def process_point(self, ts: int, pos: float) -> tuple[int, int] | None:
        """Обрабатывает очередной пинг; если рейс завершился — возвращает (start_ts, end_ts)."""
        # 1. Если долго не было пингов — сбрасываем незавершённый рейс
        if self.prev_ts is not None and (ts - self.prev_ts) > MAX_SILENCE_SEC:
            self.start_ts = None
            self.prev_ts = None
            self.prev_pos = None
            self.points_in_trip = 0
            self.max_pos_in_trip = 0.0

        # Замыкание кольца: на кольцевых маршрутах Shapely проецирует финиш обратно в ~0.0
        is_circular_wrap = (
            self.is_circular
            and self.start_ts is not None
            and self.prev_pos is not None
            and self.max_pos_in_trip >= CIRCULAR_WRAP_MIN
            and self.prev_pos >= CIRCULAR_WRAP_MIN
            and pos <= CIRCULAR_END_MAX
        )

        # 2. Фильтр GPS-телепортов: резкий скачок за короткое время — это глюк, игнорируем
        if not is_circular_wrap and self.prev_ts is not None and self.prev_pos is not None:
            dt = ts - self.prev_ts
            if dt < MAX_JUMP_SEC and abs(pos - self.prev_pos) > MAX_JUMP_POS:
                return None

        finished_trip: tuple[int, int] | None = None

        if is_circular_wrap and self.start_ts is not None:
            self.points_in_trip += 1
            duration = ts - self.start_ts
            if duration >= self.min_trip_sec and self.points_in_trip >= MIN_TRIP_POINTS:
                finished_trip = (self.start_ts, ts)
            # Сразу начинаем отслеживать следующий круг от общей конечной
            self.start_ts = ts
            self.points_in_trip = 1
            self.max_pos_in_trip = pos
        elif pos <= START_ZONE_MAX:
            # 3. Гистерезис старта: обновляем start_ts на последний пинг внутри стартовой зоны
            self.start_ts = ts
            self.points_in_trip = 1
            self.max_pos_in_trip = pos
        elif self.start_ts is not None:
            self.points_in_trip += 1
            self.max_pos_in_trip = max(self.max_pos_in_trip, pos)
            # 4. Финиш: автобус доехал до финишной зоны, имея старт и минимум точек
            if pos >= FINISH_ZONE_MIN:
                duration = ts - self.start_ts
                if duration >= self.min_trip_sec and self.points_in_trip >= MIN_TRIP_POINTS:
                    finished_trip = (self.start_ts, ts)
                self.start_ts = None
                self.points_in_trip = 0
                self.max_pos_in_trip = 0.0

        self.prev_ts = ts
        self.prev_pos = pos
        return finished_trip


def ensure_trips_table(spark: SparkSession, catalog: str) -> str:
    """Создаёт таблицу фактов fct_trips в Iceberg, если её ещё нет."""
    from src.utils import ensure_namespaces

    ensure_namespaces(spark, catalog)
    trips_table = f"{catalog}.facts.fct_trips"
    spark.sql(
        f"""
        CREATE TABLE IF NOT EXISTS {trips_table} (
            id BIGINT,
            city_id STRING,
            route_id STRING,
            vehicle_id STRING,
            direction_id INT,
            start_ts BIGINT,
            end_ts BIGINT,
            duration_sec INT,
            dt STRING,
            created_at TIMESTAMP
        )
        USING iceberg
        PARTITIONED BY (city_id, dt)
        """
    )
    return trips_table


def _detect_trips_pandas(pdf: pd.DataFrame) -> pd.DataFrame:
    """Выделяет рейсы одного ТС на маршруте внутри Spark-воркера через Apache Arrow."""
    import pandas as pd

    from src.utils import is_closed_loop, line_from_wkt, project_point

    columns = [
        "id",
        "city_id",
        "route_id",
        "vehicle_id",
        "direction_id",
        "start_ts",
        "end_ts",
        "duration_sec",
        "dt",
    ]
    city_id = str(pdf["city_id"].iloc[0])
    route_id = str(pdf["route_id"].iloc[0])
    vehicle_id = str(pdf["vehicle_id"].iloc[0])

    tracks_raw = json.loads(str(pdf["tracks_json"].iloc[0]))
    parsed_tracks = [
        (int(t["direction_id"]), line_from_wkt(str(t["wkt"])), float(t["length_m"]))
        for t in tracks_raw
    ]
    if not parsed_tracks:
        return pd.DataFrame(columns=columns)

    trackers = {
        d_id: DirectionTracker(min_trip_sec_for_length(length_m), is_circular=is_closed_loop(line))
        for d_id, line, length_m in parsed_tracks
    }
    ordered = pdf.sort_values("event_ts")

    records = []
    for ts, lon, lat in zip(
        ordered["event_ts"].astype(int),
        ordered["lon"].astype(float),
        ordered["lat"].astype(float),
        strict=True,
    ):
        for d_id, line, _ in parsed_tracks:
            pos = project_point(line, lon, lat, MAX_DIST_DEG)
            if pos is None:
                continue
            finished = trackers[d_id].process_point(ts, pos)
            if finished is None:
                continue
            start_ts, end_ts = finished
            trip = Trip(
                city_id=city_id,
                route_id=route_id,
                vehicle_id=vehicle_id,
                direction_id=d_id,
                start_ts=start_ts,
                end_ts=end_ts,
            )
            records.append(
                (
                    trip.trip_id,
                    city_id,
                    route_id,
                    vehicle_id,
                    d_id,
                    start_ts,
                    end_ts,
                    trip.duration_sec,
                    utc_dt(start_ts),
                )
            )

    return pd.DataFrame(records, columns=columns)


def run_detect_trips(
    spark: SparkSession,
    route_id: str | None = None,
    since_ts: int | None = None,
    catalog: str | None = None,
) -> int:
    """Распределённо нарезает GPS-пинги из Iceberg Silver на рейсы и сливает в fct_trips."""
    from pyspark.sql import Window
    from pyspark.sql import functions as F
    from pyspark.sql.types import (
        IntegerType,
        LongType,
        StringType,
        StructField,
        StructType,
    )

    target_catalog = catalog or env("ICEBERG_CATALOG")
    trips_table = ensure_trips_table(spark, target_catalog)
    silver_table = f"{target_catalog}.silver.vehicle_positions"
    tracks_table = f"{target_catalog}.silver.route_tracks"

    if not spark.catalog.tableExists(silver_table) or not spark.catalog.tableExists(tracks_table):
        print("Silver pings or route tracks table does not exist yet; skipping detect_trips")
        return 0

    tracks_df = spark.table(tracks_table)
    if route_id is not None:
        tracks_df = tracks_df.filter(F.col("route_id") == route_id)

    rank_win = Window.partitionBy("city_id", "route_id", "direction_id").orderBy(
        F.col("length_m").desc(), F.col("shape_id").asc()
    )
    route_tracks_df = (
        tracks_df.withColumn("_rn", F.row_number().over(rank_win))
        .filter(F.col("_rn") == 1)
        .groupBy("city_id", "route_id")
        .agg(
            F.to_json(F.collect_list(F.struct("direction_id", "wkt", "length_m"))).alias("tracks_json")
        )
    )

    pings_df = spark.table(silver_table).select("city_id", "route_id", "vehicle_id", "event_ts", "lon", "lat", "dt")
    if route_id is not None:
        pings_df = pings_df.filter(F.col("route_id") == route_id)
    if since_ts is not None:
        since_dt = utc_dt(since_ts)
        pings_df = pings_df.filter((F.col("dt") >= since_dt) & (F.col("event_ts") >= since_ts))

    output_schema = StructType(
        [
            StructField("id", LongType(), False),
            StructField("city_id", StringType(), False),
            StructField("route_id", StringType(), False),
            StructField("vehicle_id", StringType(), False),
            StructField("direction_id", IntegerType(), False),
            StructField("start_ts", LongType(), False),
            StructField("end_ts", LongType(), False),
            StructField("duration_sec", IntegerType(), False),
            StructField("dt", StringType(), False),
        ]
    )

    detected_df = (
        pings_df.join(route_tracks_df, on=["city_id", "route_id"], how="inner")
        .groupBy("city_id", "route_id", "vehicle_id")
        .applyInPandas(_detect_trips_pandas, schema=output_schema)
        .withColumn("created_at", F.current_timestamp())
        .cache()
    )

    try:
        found_cnt = detected_df.count()
        if found_cnt > 0:
            detected_df.createOrReplaceTempView("new_trips_stage")
            spark.sql(
                f"""
                MERGE INTO {trips_table} AS target
                USING new_trips_stage AS source
                ON target.city_id = source.city_id
                   AND target.dt = source.dt
                   AND target.route_id = source.route_id
                   AND target.vehicle_id = source.vehicle_id
                   AND target.direction_id = source.direction_id
                   AND target.start_ts = source.start_ts
                WHEN NOT MATCHED THEN INSERT *
                """
            )
        return found_cnt
    finally:
        detected_df.unpersist()


def format_time(ts: int, timezone: str = "UTC") -> str:
    """Переводит Unix-время в строку ЧЧ:ММ:СС в указанной таймзоне."""
    return datetime.fromtimestamp(ts, tz=ZoneInfo(timezone)).strftime("%H:%M:%S")


def parse_args() -> argparse.Namespace:
    """Разбирает аргументы командной строки."""
    parser = argparse.ArgumentParser(description="Нарезка GPS-пингов на полные рейсы (Iceberg).")
    parser.add_argument("--route", type=str, default=None, help="Обработать только один route_id")
    parser.add_argument(
        "--since-hours",
        type=float,
        default=None,
        help="Читать пинги только за последние N часов (по умолчанию вся история)",
    )
    return parser.parse_args()


def main() -> None:
    """Запускает распределённый поиск рейсов и сохраняет в facts.fct_trips."""
    from src.utils import create_spark_session

    args = parse_args()
    since_ts = int(time.time() - args.since_hours * 3600) if args.since_hours else None
    catalog = env("ICEBERG_CATALOG")

    spark = create_spark_session("TransitPulseDetectTrips")
    try:
        found = run_detect_trips(spark, route_id=args.route, since_ts=since_ts, catalog=catalog)
        print(f"Detected and merged {found} trip candidates into {catalog}.facts.fct_trips")

        if args.route and found > 0:
            sample_rows = spark.sql(
                f"""
                SELECT city_id, vehicle_id, direction_id, start_ts, end_ts, duration_sec
                FROM {catalog}.facts.fct_trips
                WHERE route_id = :route_id
                ORDER BY start_ts DESC
                LIMIT 10
                """,
                args={"route_id": args.route},
            ).collect()
            for r in sample_rows:
                print(
                    f"  [{r.city_id}] veh={r.vehicle_id:<12} | dir={r.direction_id} | "
                    f"{format_time(int(r.start_ts))} -> {format_time(int(r.end_ts))} "
                    f"({int(r.duration_sec) / 60:.1f} min)"
                )
            durations = [int(r.duration_sec) / 60 for r in sample_rows]
            print(f"Sample median duration: {median(durations):.1f} min")
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
