from __future__ import annotations

import subprocess
import time
from datetime import datetime, timedelta

from airflow.decorators import dag, task

from src.lakehouse.spark_session import create_spark_session
from src.processing.detect_arrivals import run_detect_arrivals
from src.processing.detect_trips import run_detect_trips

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
    description="Почасовая нарезка рейсов (fct_trips), прибытий (fct_stop_arrivals) в Iceberg и обновление dbt-витрин в Trino",
    schedule="0 * * * *",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    max_active_runs=1,
    default_args={
        "owner": "transit",
        "retries": 1,
        "retry_delay": timedelta(minutes=5),
    },
    tags=["transit", "processing", "iceberg", "dbt"],
)
def transit_processing_dag() -> None:
    @task
    def detect_trips(since_hours: float = DEFAULT_LOOKBACK_HOURS) -> dict[str, int]:
        since_ts = int(time.time() - since_hours * 3600)
        spark = create_spark_session("AirflowDetectTrips")
        try:
            stats, _ = run_detect_trips(spark, route_id=None, since_ts=since_ts)
        finally:
            spark.stop()
        print(
            f"Routes processed: {stats['routes']}, trips found: {stats['found']}, "
            f"new saved: {stats['saved']}, duplicates skipped: {stats['found'] - stats['saved']}"
        )
        return stats

    @task
    def detect_arrivals(_trips_stats: dict[str, int]) -> dict[str, int]:
        spark = create_spark_session("AirflowDetectArrivals")
        try:
            stats, _ = run_detect_arrivals(spark, route_id=None)
        finally:
            spark.stop()
        print(
            f"Processed {stats['trips_processed']} new trips across {stats['routes']} routes, "
            f"saved {stats['saved']} arrivals"
        )
        return stats

    @task
    def build_dbt_marts(_arrivals_stats: dict[str, int]) -> None:
        _run_dbt("build", "--select", "marts", "assert_feed_freshness")

    build_dbt_marts(detect_arrivals(detect_trips()))


transit_processing_dag()
