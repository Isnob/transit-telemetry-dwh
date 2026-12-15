from __future__ import annotations

import subprocess
import time
from datetime import datetime, timedelta

import psycopg
from airflow.decorators import dag, task

from src.config import get_db_params
from src.processing.detect_arrivals import (
    RouteStop,
    interpolate_arrivals,
    load_route_stops,
    load_trip_pings,
    load_unprocessed_trips,
    save_arrivals,
)
from src.processing.detect_trips import (
    detect_trips_for_route,
    load_active_routes,
    save_trips,
)

DEFAULT_LOOKBACK_HOURS = 3.0
DBT_PROJECT_DIR = "/opt/airflow/app/dbt"
DBT_BIN = "/opt/airflow/dbt_venv/bin/dbt"


def _run_dbt(*args: str) -> None:
    cmd = [
        DBT_BIN,
        *args,
        "--project-dir",
        DBT_PROJECT_DIR,
        "--profiles-dir",
        DBT_PROJECT_DIR,
    ]
    result = subprocess.run(cmd, check=False, text=True, capture_output=True)
    if result.stdout:
        print(result.stdout)
    if result.stderr:
        print(result.stderr)
    result.check_returncode()


@dag(
    dag_id="transit_processing",
    description="Почасовая нарезка рейсов (fct_trips), интерполяция прибытий (fct_stop_arrivals) и тесты dbt",
    schedule="0 * * * *",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    max_active_runs=1,
    default_args={
        "owner": "transit",
        "retries": 1,
        "retry_delay": timedelta(minutes=5),
    },
    tags=["transit", "processing", "dbt"],
)
def transit_processing_dag() -> None:
    @task
    def detect_trips(since_hours: float = DEFAULT_LOOKBACK_HOURS) -> dict[str, int]:
        since_ts = int(time.time() - since_hours * 3600)
        trips_found = 0

        with psycopg.connect(**get_db_params()) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM fct_trips")
                before_cnt = int(cur.fetchone()[0])

            routes = load_active_routes(conn, route_id=None, since_ts=since_ts)
            for city_id, route_id in routes:
                route_trips = detect_trips_for_route(conn, city_id, route_id, since_ts=since_ts)
                save_trips(conn, route_trips)
                trips_found += len(route_trips)
            conn.commit()

            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM fct_trips")
                after_cnt = int(cur.fetchone()[0])

        saved = after_cnt - before_cnt
        print(
            f"Routes processed: {len(routes)}, trips found: {trips_found}, "
            f"new saved: {saved}, duplicates skipped: {trips_found - saved}"
        )
        return {"routes": len(routes), "found": trips_found, "saved": saved}

    @task
    def detect_arrivals(_trips_stats: dict[str, int]) -> dict[str, int]:
        stops_cache: dict[tuple[str, str], dict[int, list[RouteStop]]] = {}
        routes_seen: set[tuple[str, str]] = set()

        with psycopg.connect(**get_db_params()) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM fct_stop_arrivals")
                before_cnt = int(cur.fetchone()[0])

            trips = load_unprocessed_trips(conn, route_id=None)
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

        saved = after_cnt - before_cnt
        print(
            f"Processed {len(trips)} new trips across {len(routes_seen)} routes, "
            f"saved {saved} arrivals"
        )
        return {"trips_processed": len(trips), "routes": len(routes_seen), "saved": saved}

    @task
    def run_dbt_tests(_arrivals_stats: dict[str, int]) -> None:
        _run_dbt("test", "--select", "marts", "assert_feed_freshness")

    run_dbt_tests(detect_arrivals(detect_trips()))


transit_processing_dag()
