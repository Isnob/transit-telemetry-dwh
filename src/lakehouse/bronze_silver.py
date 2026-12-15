from __future__ import annotations

from pathlib import Path

from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F
from pyspark.sql.types import DoubleType, LongType, StringType, StructField, StructType

from src.config import (
    BASE_DIR,
    ICEBERG_CATALOG,
    KAFKA_BOOTSTRAP_SERVERS,
    KAFKA_TOPIC_POSITIONS,
)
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

BRONZE_TABLE = f"{ICEBERG_CATALOG}.bronze.vehicle_positions_raw"
SILVER_TABLE = f"{ICEBERG_CATALOG}.silver.vehicle_positions"
DEFAULT_CHECKPOINT_DIR = BASE_DIR / "data" / "checkpoints" / "kafka_to_bronze"


def ensure_bronze_silver_tables(spark: SparkSession) -> None:
    """Создаёт Iceberg-таблицы Bronze и Silver для GPS-пингов, если их ещё нет."""
    ensure_namespaces(spark)
    spark.sql(
        f"""
        CREATE TABLE IF NOT EXISTS {BRONZE_TABLE} (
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
    spark.sql(
        f"""
        CREATE TABLE IF NOT EXISTS {SILVER_TABLE} (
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


def _process_microbatch(batch_df: DataFrame, batch_id: int) -> None:
    """Пишет микробатч в Bronze (append) и сливает очищенные пинги в Silver (MERGE INTO)."""
    if batch_df.isEmpty():
        return

    cached_df = batch_df.cache()
    try:
        bronze_count = cached_df.count()
        cached_df.writeTo(BRONZE_TABLE).append()

        silver_df = deduplicate_silver_pings(cached_df)
        silver_count = silver_df.count()
        if silver_count > 0:
            silver_df.createOrReplaceTempView("silver_updates")
            batch_df.sparkSession.sql(
                f"""
                MERGE INTO {SILVER_TABLE} AS target
                USING silver_updates AS source
                ON target.city_id = source.city_id
                   AND target.vehicle_id = source.vehicle_id
                   AND target.event_ts = source.event_ts
                WHEN NOT MATCHED THEN INSERT *
                """
            )
        print(f"[batch={batch_id}] Bronze appended: {bronze_count}, Silver merged: {silver_count}")
    finally:
        cached_df.unpersist()


def run_kafka_to_bronze_silver(checkpoint_dir: Path = DEFAULT_CHECKPOINT_DIR) -> None:
    """Запускает PySpark Structured Streaming (availableNow=True) из Kafka в Iceberg Bronze/Silver."""
    checkpoint_dir.mkdir(parents=True, exist_ok=True)
    spark = create_spark_session("TransitPulseBronzeSilver")
    try:
        ensure_bronze_silver_tables(spark)
        kafka_stream = (
            spark.readStream.format("kafka")
            .option("kafka.bootstrap.servers", KAFKA_BOOTSTRAP_SERVERS)
            .option("subscribe", KAFKA_TOPIC_POSITIONS)
            .option("startingOffsets", "earliest")
            .option("failOnDataLoss", "false")
            .load()
        )
        parsed_stream = parse_kafka_pings(kafka_stream)
        query = (
            parsed_stream.writeStream.foreachBatch(_process_microbatch)
            .option("checkpointLocation", str(checkpoint_dir))
            .trigger(availableNow=True)
            .start()
        )
        query.awaitTermination()
    finally:
        spark.stop()


def main() -> None:
    """Точка входа CLI для инкрементальной загрузки Kafka -> Bronze -> Silver."""
    run_kafka_to_bronze_silver()


if __name__ == "__main__":
    main()
