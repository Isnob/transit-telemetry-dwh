from __future__ import annotations

from datetime import datetime, timedelta

from airflow.decorators import dag, task

from src.lakehouse.airflow_runner import run_dbt, run_in_spark


@dag(
    dag_id="gtfs_static_refresh",
    description="Еженедельное обновление GTFS Static в Iceberg, SCD2 snapshots и dbt-витрин в Trino",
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
    def sync_gtfs_static() -> None:
        run_in_spark("src.ingestion.gtfs_static")

    @task
    def run_dbt_build() -> None:
        run_dbt("build")

    sync_gtfs_static() >> run_dbt_build()


gtfs_static_refresh_dag()
