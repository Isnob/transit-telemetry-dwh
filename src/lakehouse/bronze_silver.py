from __future__ import annotations

import argparse
from pathlib import Path

from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F
from pyspark.sql.types import DoubleType, LongType, StringType, StructField, StructType

from src.config import BASE_DIR, get_kafka_config, get_lakehouse_config
from src.lakehouse.spark_session import create_spark_session, ensure_namespaces

KAFKA_PAYLOAD_SCHEMA = StructType(
    [
        StructField("city_id", StringType(), True),
        StructField("vehicle_id", StringType(), True),
        StructField("route_id", StringType(), True),
        StructField("trip_id", StringType(), True),
        StructField("lat", DoubleType(), True),
        StructField("lon", DoubleType(), True),
        StructField("speed", DoubleType(), True),
        StructField("event_ts", LongType(), True),
        StructField("ingested_at", LongType(), True),
    ]
)

DEFAULT_BRONZE_CHECKPOINT_DIR = BASE_DIR / "data" / "checkpoints" / "kafka_to_bronze"
DEFAULT_SILVER_CHECKPOINT_DIR = BASE_DIR / "data" / "checkpoints" / "bronze_to_silver"


def _table_names(catalog: str) -> tuple[str, str]:
    """Возвращает полные имена Iceberg-таблиц Bronze и Silver в заданном каталоге."""
    return (
        f"{catalog}.bronze.vehicle_positions_raw",
        f"{catalog}.silver.vehicle_positions",
    )


def ensure_bronze_silver_tables(spark: SparkSession, catalog: str) -> tuple[str, str]:
    """Создаёт Iceberg-таблицы Bronze и Silver для GPS-пингов, если их ещё нет."""
    ensure_namespaces(spark, catalog)
    bronze_table, silver_table = _table_names(catalog)
    for table in (bronze_table, silver_table):
        spark.sql(
            f"""
            CREATE TABLE IF NOT EXISTS {table} (
                city_id STRING,
                vehicle_id STRING,
                route_id STRING,
                trip_id STRING,
                lat DOUBLE,
                lon DOUBLE,
                speed DOUBLE,
                event_ts BIGINT,
                ingested_at BIGINT,
                ingested_ts TIMESTAMP,
                dt STRING
            )
            USING iceberg
            PARTITIONED BY (city_id, dt)
            """
        )
    return bronze_table, silver_table


def parse_kafka_pings(raw_df: DataFrame) -> DataFrame:
    """Парсит JSON-сообщения из Kafka и добавляет технические поля ingested_ts и dt."""
    return (
        raw_df.select(F.from_json(F.col("value").cast("string"), KAFKA_PAYLOAD_SCHEMA).alias("data"))
        .select("data.*")
        .filter(F.col("city_id").isNotNull() & (F.length(F.col("city_id")) > 0))
        .withColumn("ingested_ts", F.to_timestamp(F.from_unixtime(F.col("ingested_at"))))
        .withColumn(
            "dt",
            F.coalesce(
                F.date_format(F.from_unixtime(F.col("event_ts")), "yyyy-MM-dd"),
                F.date_format(F.current_timestamp(), "yyyy-MM-dd"),
            ),
        )
    )


def deduplicate_silver_pings(bronze_df: DataFrame) -> DataFrame:
    """Фильтрует неполные пинги и удаляет дубли по (city_id, vehicle_id, event_ts)."""
    valid_df = bronze_df.filter(
        F.col("city_id").isNotNull()
        & F.col("vehicle_id").isNotNull()
        & F.col("route_id").isNotNull()
        & F.col("lat").isNotNull()
        & F.col("lon").isNotNull()
        & F.col("event_ts").isNotNull()
    )
    dedup_window = Window.partitionBy("city_id", "vehicle_id", "event_ts").orderBy(F.col("ingested_at").asc_nulls_last())
    return (
        valid_df.withColumn("_rn", F.row_number().over(dedup_window))
        .filter(F.col("_rn") == 1)
        .drop("_rn")
    )


def _append_bronze_batch(batch_df: DataFrame, batch_id: int, bronze_table: str) -> None:
    """Записывает микробатч сырых событий из Kafka в Iceberg Bronze."""
    if batch_df.isEmpty():
        return

    cached_df = batch_df.cache()
    try:
        bronze_count = cached_df.count()
        cached_df.writeTo(bronze_table).append()
        print(f"[kafka->bronze batch={batch_id}] Bronze appended: {bronze_count}")
    finally:
        cached_df.unpersist()


def _merge_silver_batch(batch_df: DataFrame, batch_id: int, silver_table: str) -> None:
    """Дедуплицирует микробатч из Bronze и сливает новые пинги в Iceberg Silver."""
    if batch_df.isEmpty():
        return

    silver_df = deduplicate_silver_pings(batch_df).cache()
    try:
        silver_count = silver_df.count()
        if silver_count > 0:
            silver_df.createOrReplaceTempView("silver_updates")
            batch_df.sparkSession.sql(
                f"""
                MERGE INTO {silver_table} AS target
                USING silver_updates AS source
                ON target.city_id = source.city_id
                   AND target.vehicle_id = source.vehicle_id
                   AND target.event_ts = source.event_ts
                WHEN NOT MATCHED THEN INSERT *
                """
            )
        print(f"[bronze->silver batch={batch_id}] Silver merged: {silver_count}")
    finally:
        silver_df.unpersist()


def run_kafka_to_bronze(checkpoint_dir: Path = DEFAULT_BRONZE_CHECKPOINT_DIR) -> None:
    """Инкрементально читает Kafka (availableNow=True) и дописывает сырые события в Bronze."""
    lakehouse_cfg = get_lakehouse_config()
    kafka_cfg = get_kafka_config()
    checkpoint_dir.mkdir(parents=True, exist_ok=True)

    spark = create_spark_session("TransitPulseKafkaToBronze")
    try:
        bronze_table, _ = ensure_bronze_silver_tables(spark, lakehouse_cfg.iceberg_catalog)
        kafka_stream = (
            spark.readStream.format("kafka")
            .option("kafka.bootstrap.servers", kafka_cfg.bootstrap_servers)
            .option("subscribe", kafka_cfg.topic_positions)
            .option("startingOffsets", "earliest")
            .option("failOnDataLoss", "false")
            .load()
        )
        parsed_stream = parse_kafka_pings(kafka_stream)
        query = (
            parsed_stream.writeStream.foreachBatch(
                lambda df, bid: _append_bronze_batch(df, bid, bronze_table)
            )
            .option("checkpointLocation", str(checkpoint_dir))
            .trigger(availableNow=True)
            .start()
        )
        query.awaitTermination()
    finally:
        spark.stop()


def run_bronze_to_silver(checkpoint_dir: Path = DEFAULT_SILVER_CHECKPOINT_DIR) -> None:
    """Инкрементально читает новые снимки из Iceberg Bronze и сливает в Iceberg Silver (без Kafka)."""
    lakehouse_cfg = get_lakehouse_config()
    checkpoint_dir.mkdir(parents=True, exist_ok=True)

    spark = create_spark_session("TransitPulseBronzeToSilver")
    try:
        bronze_table, silver_table = ensure_bronze_silver_tables(spark, lakehouse_cfg.iceberg_catalog)
        bronze_stream = (
            spark.readStream.format("iceberg")
            .option("streaming-skip-overwrite-snapshots", "true")
            .option("streaming-skip-delete-snapshots", "true")
            .load(bronze_table)
        )
        query = (
            bronze_stream.writeStream.foreachBatch(
                lambda df, bid: _merge_silver_batch(df, bid, silver_table)
            )
            .option("checkpointLocation", str(checkpoint_dir))
            .trigger(availableNow=True)
            .start()
        )
        query.awaitTermination()
    finally:
        spark.stop()


def run_kafka_to_bronze_silver(
    bronze_checkpoint_dir: Path = DEFAULT_BRONZE_CHECKPOINT_DIR,
    silver_checkpoint_dir: Path = DEFAULT_SILVER_CHECKPOINT_DIR,
) -> None:
    """Последовательно запускает два независимых шага: Kafka -> Bronze и Bronze -> Silver."""
    run_kafka_to_bronze(bronze_checkpoint_dir)
    run_bronze_to_silver(silver_checkpoint_dir)


def parse_args() -> argparse.Namespace:
    """Разбирает аргументы CLI для запуска полного пайплайна или отдельного слоя."""
    parser = argparse.ArgumentParser(description="Инкрементальная загрузка Kafka -> Iceberg Bronze -> Silver")
    parser.add_argument(
        "--step",
        choices=("all", "bronze", "silver"),
        default="all",
        help="Какой шаг выполнить: all (оба по очереди), bronze (Kafka -> Bronze), silver (Bronze -> Silver)",
    )
    return parser.parse_args()


def main() -> None:
    """Точка входа CLI для загрузки Bronze и Silver."""
    args = parse_args()
    if args.step == "bronze":
        run_kafka_to_bronze()
    elif args.step == "silver":
        run_bronze_to_silver()
    else:
        run_kafka_to_bronze_silver()


if __name__ == "__main__":
    main()
