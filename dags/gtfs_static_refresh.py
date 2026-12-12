from __future__ import annotations

from datetime import datetime, timedelta

import psycopg
from airflow.decorators import dag, task

from src.config import DB_PARAMS, load_cities
from src.ingestion.gtfs_static import download_gtfs, load_gtfs

MATERIALIZED_VIEWS = (
    "route_tracks",
    "route_stops",
    "route_headways_plan",
)


@dag(
    dag_id="gtfs_static_refresh",
    description="Еженедельное обновление справочников GTFS Static и материализованных представлений",
    schedule="0 4 * * 1",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    max_active_runs=1,
    default_args={
        "owner": "transit",
        "retries": 1,
        "retry_delay": timedelta(minutes=10),
    },
    tags=["transit", "gtfs_static"],
)
def gtfs_static_refresh_dag() -> None:
    @task
    def sync_gtfs_static() -> list[str]:
        loaded_cities: list[str] = []
        for city in load_cities().values():
            if not city.gtfs_static_url:
                continue
            gtfs_dir = download_gtfs(city)
            load_gtfs(city, gtfs_dir)
            loaded_cities.append(city.city_id)
        print(f"Synced GTFS static for cities: {loaded_cities}")
        return loaded_cities

    @task
    def refresh_materialized_views(loaded_cities: list[str]) -> list[str]:
        if not loaded_cities:
            print("No cities synced, skipping materialized view refresh")
            return []

        with psycopg.connect(**DB_PARAMS) as conn, conn.cursor() as cur:
            for view_name in MATERIALIZED_VIEWS:
                cur.execute(f"REFRESH MATERIALIZED VIEW {view_name}")
                print(f"Refreshed materialized view: {view_name}")
            conn.commit()

        return list(MATERIALIZED_VIEWS)

    refresh_materialized_views(sync_gtfs_static())


gtfs_static_refresh_dag()
