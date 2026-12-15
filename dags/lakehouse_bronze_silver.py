from __future__ import annotations

from datetime import datetime, timedelta

from airflow.decorators import dag, task

from src.lakehouse.bronze_silver import run_kafka_to_bronze_silver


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
    def sync_kafka_to_iceberg() -> None:
        run_kafka_to_bronze_silver()

    sync_kafka_to_iceberg()


lakehouse_bronze_silver_dag()
