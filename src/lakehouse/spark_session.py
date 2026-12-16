from __future__ import annotations

import os
from pathlib import Path

from pyspark.sql import SparkSession

from src.config import get_lakehouse_config

ICEBERG_PACKAGES = (
    "org.apache.iceberg:iceberg-spark-runtime-3.5_2.12:1.6.1,"
    "org.apache.iceberg:iceberg-aws-bundle:1.6.1,"
    "org.apache.spark:spark-sql-kafka-0-10_2.12:3.5.3,"
    "org.apache.hadoop:hadoop-aws:3.3.4"
)

NAMESPACES = ("gtfs_static", "bronze", "silver", "facts", "dwh", "snapshots")


def create_spark_session(app_name: str = "TransitPulseLakehouse") -> SparkSession:
    """Создаёт SparkSession, подключённый к Iceberg REST Catalog и MinIO S3."""
    cfg = get_lakehouse_config()
    catalog = cfg.iceberg_catalog

    builder = (
        SparkSession.builder.appName(app_name)
        .master(os.environ.get("SPARK_MASTER", "local[*]"))
        .config("spark.driver.memory", os.environ.get("SPARK_DRIVER_MEMORY", "1g"))
        .config("spark.sql.shuffle.partitions", os.environ.get("SPARK_SHUFFLE_PARTITIONS", "4"))
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.execution.arrow.pyspark.enabled", "true")
        .config("spark.sql.extensions", "org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions")
        .config(f"spark.sql.catalog.{catalog}", "org.apache.iceberg.spark.SparkCatalog")
        .config(f"spark.sql.catalog.{catalog}.type", "rest")
        .config(f"spark.sql.catalog.{catalog}.uri", cfg.iceberg_rest_uri)
        .config(f"spark.sql.catalog.{catalog}.warehouse", cfg.iceberg_warehouse)
        .config(f"spark.sql.catalog.{catalog}.io-impl", "org.apache.iceberg.io.ResolvingFileIO")
        .config(f"spark.sql.catalog.{catalog}.s3.endpoint", cfg.minio_endpoint)
        .config(f"spark.sql.catalog.{catalog}.s3.path-style-access", "true")
        .config(f"spark.sql.catalog.{catalog}.s3.access-key-id", cfg.minio_root_user)
        .config(f"spark.sql.catalog.{catalog}.s3.secret-access-key", cfg.minio_root_password)
        .config(f"spark.sql.catalog.{catalog}.client.region", "us-east-1")
        .config("spark.hadoop.fs.s3a.endpoint", cfg.minio_endpoint)
        .config("spark.hadoop.fs.s3a.access.key", cfg.minio_root_user)
        .config("spark.hadoop.fs.s3a.secret.key", cfg.minio_root_password)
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


def ensure_namespaces(spark: SparkSession, catalog: str | None = None) -> None:
    """Создаёт все рабочие схемы (namespaces) в Iceberg Catalog, если их ещё нет."""
    target_catalog = catalog or get_lakehouse_config().iceberg_catalog
    for ns in NAMESPACES:
        spark.sql(f"CREATE NAMESPACE IF NOT EXISTS {target_catalog}.{ns}")
