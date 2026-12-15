from __future__ import annotations

import os
from pathlib import Path

from pyspark.sql import SparkSession

from src.config import (
    ICEBERG_CATALOG,
    ICEBERG_REST_URI,
    ICEBERG_WAREHOUSE,
    MINIO_ENDPOINT,
    MINIO_ROOT_PASSWORD,
    MINIO_ROOT_USER,
)

ICEBERG_PACKAGES = (
    "org.apache.iceberg:iceberg-spark-runtime-3.5_2.12:1.6.1,"
    "org.apache.iceberg:iceberg-aws-bundle:1.6.1,"
    "org.apache.spark:spark-sql-kafka-0-10_2.12:3.5.3,"
    "org.apache.hadoop:hadoop-aws:3.3.4"
)

NAMESPACES = ("gtfs_static", "bronze", "silver", "facts", "dwh", "snapshots")


def create_spark_session(app_name: str = "TransitPulseLakehouse") -> SparkSession:
    """Создаёт SparkSession, подключённый к Iceberg REST Catalog и MinIO S3."""
    builder = (
        SparkSession.builder.appName(app_name)
        .master(os.environ.get("SPARK_MASTER", "local[*]"))
        .config("spark.driver.memory", os.environ.get("SPARK_DRIVER_MEMORY", "1g"))
        .config("spark.sql.shuffle.partitions", os.environ.get("SPARK_SHUFFLE_PARTITIONS", "4"))
        .config("spark.sql.extensions", "org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions")
        .config(f"spark.sql.catalog.{ICEBERG_CATALOG}", "org.apache.iceberg.spark.SparkCatalog")
        .config(f"spark.sql.catalog.{ICEBERG_CATALOG}.type", "rest")
        .config(f"spark.sql.catalog.{ICEBERG_CATALOG}.uri", ICEBERG_REST_URI)
        .config(f"spark.sql.catalog.{ICEBERG_CATALOG}.warehouse", ICEBERG_WAREHOUSE)
        .config(f"spark.sql.catalog.{ICEBERG_CATALOG}.io-impl", "org.apache.iceberg.aws.s3.S3FileIO")
        .config(f"spark.sql.catalog.{ICEBERG_CATALOG}.s3.endpoint", MINIO_ENDPOINT)
        .config(f"spark.sql.catalog.{ICEBERG_CATALOG}.s3.path-style-access", "true")
        .config(f"spark.sql.catalog.{ICEBERG_CATALOG}.s3.access-key-id", MINIO_ROOT_USER)
        .config(f"spark.sql.catalog.{ICEBERG_CATALOG}.s3.secret-access-key", MINIO_ROOT_PASSWORD)
        .config(f"spark.sql.catalog.{ICEBERG_CATALOG}.client.region", "us-east-1")
        .config("spark.hadoop.fs.s3a.endpoint", MINIO_ENDPOINT)
        .config("spark.hadoop.fs.s3a.access.key", MINIO_ROOT_USER)
        .config("spark.hadoop.fs.s3a.secret.key", MINIO_ROOT_PASSWORD)
        .config("spark.hadoop.fs.s3a.path.style.access", "true")
        .config("spark.hadoop.fs.s3a.impl", "org.apache.hadoop.fs.s3a.S3AFileSystem")
    )

    jars_dir = os.environ.get("SPARK_JARS_DIR")
    if jars_dir and Path(jars_dir).is_dir():
        jar_paths = sorted(str(p) for p in Path(jars_dir).glob("*.jar"))
        if jar_paths:
            builder = builder.config("spark.jars", ",".join(jar_paths))
    else:
        builder = builder.config("spark.jars.packages", ICEBERG_PACKAGES)

    return builder.getOrCreate()


def ensure_namespaces(spark: SparkSession) -> None:
    """Создаёт все рабочие схемы (namespaces) в Iceberg Catalog, если их ещё нет."""
    for ns in NAMESPACES:
        spark.sql(f"CREATE NAMESPACE IF NOT EXISTS {ICEBERG_CATALOG}.{ns}")
