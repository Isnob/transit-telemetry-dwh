from __future__ import annotations

import subprocess
from datetime import datetime, timedelta

from airflow.decorators import dag, task

from src.config import load_cities
from src.ingestion.gtfs_static import download_gtfs, load_gtfs
from src.lakehouse.spark_session import create_spark_session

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
    dag_id="gtfs_static_refresh",
    description="Еженедельное обновление справочников GTFS Static в Iceberg, SCD2 snapshots и dbt-витрин в Trino",
    schedule="0 4 * * 1",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    max_active_runs=1,
    default_args={
        "owner": "transit",
        "retries": 1,
        "retry_delay": timedelta(minutes=10),
    },
    tags=["transit", "gtfs_static", "iceberg", "dbt"],
)
def gtfs_static_refresh_dag() -> None:
    @task
    def sync_gtfs_static() -> list[str]:
        loaded_cities: list[str] = []
        spark = create_spark_session("AirflowGTFSStatic")
        try:
            for city in load_cities().values():
                if not city.gtfs_static_url:
                    continue
                gtfs_dir = download_gtfs(city)
                load_gtfs(city, gtfs_dir, spark=spark)
                loaded_cities.append(city.city_id)
        finally:
            spark.stop()
        print(f"Synced GTFS static to Iceberg for cities: {loaded_cities}")
        return loaded_cities

    @task
    def run_dbt_build(loaded_cities: list[str]) -> None:
        if not loaded_cities:
            print("No cities synced, skipping dbt build")
            return
        _run_dbt("build")

    run_dbt_build(sync_gtfs_static())


gtfs_static_refresh_dag()
