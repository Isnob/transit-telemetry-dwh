import argparse
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

import psycopg

from src.config import get_db_params

MSK_TZ = ZoneInfo("Europe/Moscow")

MAX_DIST_DEG = 0.0015  # ~85-165 м от линии трека (в 18x быстрее geography)
MAX_JUMP_POS = 0.15    # Скачок > 15% маршрута — вероятный телепорт GPS
MAX_JUMP_SEC = 120     # Окно (2 мин), в котором скачок считается телепортом

LOAD_TRIPS_SQL = """
SELECT t.id, t.city_id, t.route_id, t.vehicle_id, t.direction_id, t.start_ts, t.end_ts
FROM fct_trips t
WHERE (%s::varchar IS NULL OR t.route_id = %s)
  AND NOT EXISTS (
      SELECT 1 FROM fct_stop_arrivals a WHERE a.trip_id = t.id
  )
ORDER BY t.city_id, t.route_id, t.start_ts
"""

LOAD_STOPS_SQL = """
WITH main_tracks AS (
    SELECT DISTINCT ON (direction_id)
        direction_id,
        shape_id
    FROM route_tracks
    WHERE city_id = %s AND route_id = %s
    ORDER BY direction_id, length_m DESC
)
SELECT rs.direction_id, rs.stop_id, rs.stop_pos
FROM route_stops rs
JOIN main_tracks mt
    ON mt.direction_id = rs.direction_id
   AND mt.shape_id = rs.shape_id
WHERE rs.city_id = %s AND rs.route_id = %s
ORDER BY rs.direction_id, rs.stop_pos
"""

LOAD_TRIP_PINGS_SQL = """
WITH track AS (
    SELECT geom
    FROM route_tracks
    WHERE city_id = %s AND route_id = %s AND direction_id = %s
    ORDER BY length_m DESC
    LIMIT 1
),
clean_pings AS (
    SELECT DISTINCT ON (event_ts)
        event_ts,
        geom
    FROM vehicle_positions
    WHERE city_id = %s
      AND route_id = %s
      AND vehicle_id = %s
      AND event_ts BETWEEN %s AND %s
    ORDER BY event_ts, ingested_at
)
SELECT
    c.event_ts,
    ST_LineLocatePoint(t.geom, c.geom::geometry) AS pos
FROM clean_pings c
CROSS JOIN track t
WHERE ST_DWithin(t.geom, c.geom::geometry, %s)
ORDER BY c.event_ts
"""

INSERT_ARRIVAL_SQL = """
INSERT INTO fct_stop_arrivals (
    city_id, trip_id, route_id, direction_id, vehicle_id, stop_id, arrival_ts
)
VALUES (%s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (trip_id, stop_id) DO NOTHING
"""

SAMPLE_ARRIVALS_SQL = """
SELECT a.stop_id, s.stop_name, a.arrival_ts
FROM fct_stop_arrivals a
JOIN stops s
    ON s.city_id = a.city_id
   AND s.stop_id = a.stop_id
WHERE a.trip_id = %s
ORDER BY a.arrival_ts
LIMIT 8
"""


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


def load_unprocessed_trips(
    conn: psycopg.Connection,
    route_id: str | None = None,
) -> list[TripRow]:
    """Загружает рейсы из fct_trips, для которых ещё не рассчитаны прибытия."""
    with conn.cursor() as cur:
        cur.execute(LOAD_TRIPS_SQL, (route_id, route_id))
        return [
            TripRow(int(tid), c_id, r_id, v_id, int(d_id), int(s_ts), int(e_ts))
            for tid, c_id, r_id, v_id, d_id, s_ts, e_ts in cur.fetchall()
        ]


def load_route_stops(
    conn: psycopg.Connection,
    city_id: str,
    route_id: str,
) -> dict[int, list[RouteStop]]:
    """Загружает упорядоченный список остановок для каждого направления маршрута."""
    stops_by_dir: dict[int, list[RouteStop]] = defaultdict(list)
    with conn.cursor() as cur:
        cur.execute(LOAD_STOPS_SQL, (city_id, route_id, city_id, route_id))
        for direction_id, stop_id, stop_pos in cur.fetchall():
            stops_by_dir[int(direction_id)].append(RouteStop(stop_id, float(stop_pos)))
    return dict(stops_by_dir)


def load_trip_pings(conn: psycopg.Connection, trip: TripRow) -> list[tuple[int, float]]:
    """Загружает очищенные пинги (event_ts, pos) для конкретного рейса."""
    with conn.cursor() as cur:
        cur.execute(
            LOAD_TRIP_PINGS_SQL,
            (
                trip.city_id,
                trip.route_id,
                trip.direction_id,
                trip.city_id,
                trip.route_id,
                trip.vehicle_id,
                trip.start_ts,
                trip.end_ts,
                MAX_DIST_DEG,
            ),
        )
        return [(int(ts), float(pos)) for ts, pos in cur.fetchall()]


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


def save_arrivals(conn: psycopg.Connection, arrivals: list[StopArrival]) -> None:
    """Сохраняет прибытия в fct_stop_arrivals пакетом без дублей."""
    if not arrivals:
        return

    rows = [
        (
            item.city_id,
            item.trip_id,
            item.route_id,
            item.direction_id,
            item.vehicle_id,
            item.stop_id,
            item.arrival_ts,
        )
        for item in arrivals
    ]
    with conn.cursor() as cur:
        cur.executemany(INSERT_ARRIVAL_SQL, rows)


def format_time(ts: int) -> str:
    """Переводит Unix-время в строку ЧЧ:ММ:СС по Москве."""
    return datetime.fromtimestamp(ts, tz=MSK_TZ).strftime("%H:%M:%S")


def parse_args() -> argparse.Namespace:
    """Разбирает аргументы командной строки."""
    parser = argparse.ArgumentParser(description="Интерполяция прибытий на остановки для рейсов fct_trips.")
    parser.add_argument("--route", type=str, default=None, help="Обработать только один route_id")
    return parser.parse_args()


def main() -> None:
    """Рассчитывает и сохраняет прибытия на остановки для необработанных рейсов."""
    args = parse_args()
    stops_cache: dict[tuple[str, str], dict[int, list[RouteStop]]] = {}
    routes_seen: set[tuple[str, str]] = set()

    with psycopg.connect(**get_db_params()) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM fct_stop_arrivals")
            before_cnt = int(cur.fetchone()[0])

        trips = load_unprocessed_trips(conn, args.route)
        for trip in trips:
            cache_key = (trip.city_id, trip.route_id)
            if cache_key not in stops_cache:
                stops_cache[cache_key] = load_route_stops(conn, trip.city_id, trip.route_id)

            stops = stops_cache[cache_key].get(trip.direction_id, [])
            pings = load_trip_pings(conn, trip)
            arrivals = interpolate_arrivals(trip, pings, stops)
            save_arrivals(conn, arrivals)
            routes_seen.add(cache_key)
        conn.commit()

        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM fct_stop_arrivals")
            after_cnt = int(cur.fetchone()[0])

        total_saved = after_cnt - before_cnt
        print(f"Processed {len(trips)} new trips across {len(routes_seen)} routes, saved {total_saved} arrivals")

        if args.route and trips:
            first_trip = trips[0]
            print(
                f"\nSample arrivals for trip_id={first_trip.trip_id} "
                f"(city={first_trip.city_id}, veh={first_trip.vehicle_id}, dir={first_trip.direction_id}):"
            )
            with conn.cursor() as cur:
                cur.execute(SAMPLE_ARRIVALS_SQL, (first_trip.trip_id,))
                for stop_id, stop_name, arrival_ts in cur.fetchall():
                    print(f"  {format_time(int(arrival_ts))} | {stop_id:<6} | {stop_name}")


if __name__ == "__main__":
    main()
