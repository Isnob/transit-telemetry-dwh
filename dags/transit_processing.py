from __future__ import annotations

from datetime import datetime, timedelta

from _runner import run_dbt, run_in_spark
from airflow.decorators import dag, task

DEFAULT_LOOKBACK_HOURS = 3.0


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
        "execution_timeout": timedelta(minutes=45),
    },
    tags=["transit", "processing", "iceberg", "dbt"],
)
def transit_processing_dag() -> None:
    @task
    def detect_trips(since_hours: float = DEFAULT_LOOKBACK_HOURS) -> None:
        run_in_spark("src.detect_trips", "--since-hours", str(since_hours))

    @task
    def detect_arrivals() -> None:
        run_in_spark("src.detect_arrivals")

    @task
    def build_dbt_marts() -> None:
        run_dbt("build", "--select", "route_catalog", "marts", "assert_feed_freshness")

    detect_trips() >> detect_arrivals() >> build_dbt_marts()


transit_processing_dag()
