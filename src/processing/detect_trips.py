import argparse
import time
from dataclasses import dataclass
from datetime import datetime
from statistics import median
from zoneinfo import ZoneInfo

import psycopg

from src.config import get_db_params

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
MAX_DIST_DEG = 0.0015       # ~85-165 м от линии трека (в 18x быстрее geography)

ACTIVE_ROUTES_SQL = """
SELECT DISTINCT vp.city_id, vp.route_id
FROM vehicle_positions vp
JOIN route_tracks rt
    ON rt.city_id = vp.city_id
   AND rt.route_id = vp.route_id
WHERE (%s::varchar IS NULL OR vp.route_id = %s)
  AND (%s::bigint IS NULL OR vp.event_ts >= %s)
ORDER BY vp.city_id, vp.route_id
"""

QUERY_SQL = """
WITH tracks AS (
    SELECT DISTINCT ON (direction_id)
        direction_id,
        geom,
        length_m
    FROM route_tracks
    WHERE city_id = %s AND route_id = %s
    ORDER BY direction_id, length_m DESC
),
clean_pings AS (
    SELECT DISTINCT ON (vehicle_id, event_ts)
        vehicle_id,
        event_ts,
        geom
    FROM vehicle_positions
    WHERE city_id = %s
      AND route_id = %s
      AND vehicle_id IS NOT NULL
      AND event_ts IS NOT NULL
      AND (%s::bigint IS NULL OR event_ts >= %s)
    ORDER BY vehicle_id, event_ts, ingested_at
)
SELECT
    c.vehicle_id,
    c.event_ts,
    t.direction_id,
    ST_LineLocatePoint(t.geom, c.geom::geometry) AS pos,
    t.length_m
FROM clean_pings c
JOIN tracks t
  ON ST_DWithin(t.geom, c.geom::geometry, %s)
ORDER BY c.vehicle_id, c.event_ts, t.direction_id
"""

INSERT_TRIP_SQL = """
INSERT INTO fct_trips (
    city_id, route_id, vehicle_id, direction_id, start_ts, end_ts, duration_sec
)
VALUES (%s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (city_id, route_id, vehicle_id, direction_id, start_ts) DO NOTHING
"""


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


def load_active_routes(
    conn: psycopg.Connection,
    route_id: str | None = None,
    since_ts: int | None = None,
) -> list[tuple[str, str]]:
    """Возвращает список (city_id, route_id), по которым есть пинги и геометрия трека."""
    with conn.cursor() as cur:
        cur.execute(ACTIVE_ROUTES_SQL, (route_id, route_id, since_ts, since_ts))
        return [(str(c_id), str(r_id)) for c_id, r_id in cur.fetchall()]


def detect_trips_for_route(
    conn: psycopg.Connection,
    city_id: str,
    route_id: str,
    since_ts: int | None = None,
) -> list[Trip]:
    """Читает пинги маршрута потоком по машинам и собирает список всех рейсов."""
    trips: list[Trip] = []
    current_vehicle: str | None = None
    trackers: dict[int, DirectionTracker] = {}

    with conn.cursor() as cur:
        cur.execute(QUERY_SQL, (city_id, route_id, city_id, route_id, since_ts, since_ts, MAX_DIST_DEG))
        for vehicle_id, ts, direction_id, pos, length_m in cur:
            if vehicle_id != current_vehicle:
                current_vehicle = vehicle_id
                trackers = {}

            d_id = int(direction_id)
            if d_id not in trackers:
                trackers[d_id] = DirectionTracker(min_trip_sec_for_length(float(length_m)))

            finished = trackers[d_id].process_point(int(ts), float(pos))
            if finished is not None:
                start_ts, end_ts = finished
                trips.append(Trip(city_id, route_id, vehicle_id, d_id, start_ts, end_ts))

    trips.sort(key=lambda trip: (trip.vehicle_id, trip.start_ts))
    return trips


def save_trips(conn: psycopg.Connection, trips: list[Trip]) -> None:
    """Сохраняет рейсы в fct_trips пакетом без дублей."""
    if not trips:
        return

    rows = [
        (t.city_id, t.route_id, t.vehicle_id, t.direction_id, t.start_ts, t.end_ts, t.duration_sec)
        for t in trips
    ]
    with conn.cursor() as cur:
        cur.executemany(INSERT_TRIP_SQL, rows)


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
    parser = argparse.ArgumentParser(description="Детектор полных рейсов по пингам GTFS-RT.")
    parser.add_argument("--route", type=str, default=None, help="Обработать только один route_id")
    parser.add_argument(
        "--since-hours",
        type=float,
        default=None,
        help="Брать только пинги за последние N часов (для инкрементального запуска)",
    )
    return parser.parse_args()


def main() -> None:
    """Запускает поиск рейсов по всем городам/маршрутам и сохраняет в fct_trips."""
    args = parse_args()
    since_ts = int(time.time() - args.since_hours * 3600) if args.since_hours else None

    all_trips: list[Trip] = []

    with psycopg.connect(**get_db_params()) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM fct_trips")
            before_cnt = int(cur.fetchone()[0])

        routes = load_active_routes(conn, args.route, since_ts)
        for city_id, route_id in routes:
            route_trips = detect_trips_for_route(conn, city_id, route_id, since_ts)
            save_trips(conn, route_trips)
            all_trips.extend(route_trips)
        conn.commit()

        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM fct_trips")
            after_cnt = int(cur.fetchone()[0])

    total_saved = after_cnt - before_cnt

    if args.route and all_trips:
        print_report(all_trips)

    skipped = len(all_trips) - total_saved
    print(f"\nRoutes processed: {len(routes)}, Total trips found: {len(all_trips)}")
    print(f"DB: saved {total_saved} new trips, skipped {skipped} duplicates")
    if all_trips:
        durations = [trip.duration_min for trip in all_trips]
        print(
            f"Duration (min): min={min(durations):.1f}m, "
            f"median={median(durations):.1f}m, max={max(durations):.1f}m"
        )


if __name__ == "__main__":
    main()
