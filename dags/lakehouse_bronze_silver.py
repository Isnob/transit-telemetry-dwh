from __future__ import annotations

from datetime import datetime, timedelta

from airflow.decorators import dag, task

from src.lakehouse.airflow_runner import run_in_spark


@dag(
    dag_id="lakehouse_bronze_silver",
    description="Микробатчевая загрузка Kafka -> Iceberg Bronze -> Iceberg Silver (availableNow=True)",
    schedule="*/5 * * * *",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    max_active_runs=1,
    default_args={
        "owner": "transit",
        "retries": 1,
        "retry_delay": timedelta(minutes=2),
    },
    tags=["transit", "lakehouse", "spark", "iceberg"],
)
def lakehouse_bronze_silver_dag() -> None:
    @task
    def kafka_to_bronze() -> None:
        run_in_spark("src.lakehouse.bronze_silver", "--step", "bronze")

    @task
    def bronze_to_silver() -> None:
        run_in_spark("src.lakehouse.bronze_silver", "--step", "silver")

    kafka_to_bronze() >> bronze_to_silver()


lakehouse_bronze_silver_dag()
