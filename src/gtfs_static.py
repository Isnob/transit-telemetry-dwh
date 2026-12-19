from __future__ import annotations

import ssl
import zipfile
from pathlib import Path

import httpx
from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import (
    DoubleType,
    IntegerType,
    StringType,
    StructField,
    StructType,
)

from src.config import BASE_DIR, env, load_cities
from src.route_geometry import rebuild_route_geometry
from src.utils import create_spark_session, ensure_namespaces

GTFS_TABLES: list[tuple[str, str, StructType]] = [
    (
        "agencies",
        "agency.csv",
        StructType(
            [
                StructField("agency_id", StringType(), True),
                StructField("agency_name", StringType(), True),
                StructField("agency_url", StringType(), True),
                StructField("agency_phone", StringType(), True),
                StructField("agency_timezone", StringType(), True),
            ]
        ),
    ),
    (
        "calendar",
        "calendar.csv",
        StructType(
            [
                StructField("service_id", StringType(), True),
                StructField("monday", IntegerType(), True),
                StructField("tuesday", IntegerType(), True),
                StructField("wednesday", IntegerType(), True),
                StructField("thursday", IntegerType(), True),
                StructField("friday", IntegerType(), True),
                StructField("saturday", IntegerType(), True),
                StructField("sunday", IntegerType(), True),
                StructField("start_date", StringType(), True),
                StructField("end_date", StringType(), True),
                StructField("service_name", StringType(), True),
            ]
        ),
    ),
    (
        "calendar_dates",
        "calendar_dates.csv",
        StructType(
            [
                StructField("service_id", StringType(), True),
                StructField("date", StringType(), True),
                StructField("exception_type", IntegerType(), True),
            ]
        ),
    ),
    (
        "routes",
        "routes.csv",
        StructType(
            [
                StructField("route_id", StringType(), True),
                StructField("agency_id", StringType(), True),
                StructField("route_short_name", StringType(), True),
                StructField("route_long_name", StringType(), True),
                StructField("route_type", IntegerType(), True),
                StructField("transport_type", StringType(), True),
                StructField("circular", IntegerType(), True),
                StructField("urban", IntegerType(), True),
                StructField("night", IntegerType(), True),
                StructField("route_color", StringType(), True),
                StructField("route_text_color", StringType(), True),
            ]
        ),
    ),
    (
        "stops",
        "stops.csv",
        StructType(
            [
                StructField("stop_id", StringType(), True),
                StructField("stop_code", StringType(), True),
                StructField("stop_name", StringType(), True),
                StructField("stop_lat", DoubleType(), True),
                StructField("stop_lon", DoubleType(), True),
                StructField("location_type", IntegerType(), True),
                StructField("wheelchair_boarding", IntegerType(), True),
                StructField("transport_type", StringType(), True),
            ]
        ),
    ),
    (
        "trips",
        "trips.csv",
        StructType(
            [
                StructField("route_id", StringType(), True),
                StructField("service_id", StringType(), True),
                StructField("trip_id", StringType(), True),
                StructField("direction_id", IntegerType(), True),
                StructField("shape_id", StringType(), True),
            ]
        ),
    ),
    (
        "stop_times",
        "stop_times.csv",
        StructType(
            [
                StructField("trip_id", StringType(), True),
                StructField("arrival_time", StringType(), True),
                StructField("departure_time", StringType(), True),
                StructField("stop_id", StringType(), True),
                StructField("stop_sequence", IntegerType(), True),
                StructField("shape_id", StringType(), True),
                StructField("shape_dist_traveled", DoubleType(), True),
            ]
        ),
    ),
    (
        "frequencies",
        "frequencies.csv",
        StructType(
            [
                StructField("trip_id", StringType(), True),
                StructField("start_time", StringType(), True),
                StructField("end_time", StringType(), True),
                StructField("headway_secs", IntegerType(), True),
                StructField("exact_times", IntegerType(), True),
            ]
        ),
    ),
    (
        "shapes",
        "shapes.csv",
        StructType(
            [
                StructField("shape_id", StringType(), True),
                StructField("shape_pt_lat", DoubleType(), True),
                StructField("shape_pt_lon", DoubleType(), True),
                StructField("shape_pt_sequence", IntegerType(), True),
                StructField("shape_dist_traveled", DoubleType(), True),
            ]
        ),
    ),
    (
        "operators",
        "operators.csv",
        StructType(
            [
                StructField("operator_id", StringType(), True),
                StructField("operator_name", StringType(), True),
                StructField("operator_phone", StringType(), True),
                StructField("operator_address", StringType(), True),
            ]
        ),
    ),
    (
        "operator_routes",
        "operator_routes.csv",
        StructType(
            [
                StructField("operator_id", StringType(), True),
                StructField("route_id", StringType(), True),
            ]
        ),
    ),
]

SPARK_SQL_TYPE_MAP = {
    StringType: "STRING",
    IntegerType: "INT",
    DoubleType: "DOUBLE",
}


def download_gtfs(city: dict) -> Path:
    """Скачивает ZIP-архив GTFS Static города и распаковывает CSV-файлы."""
    if city["gtfs_static_url"] is None:
        raise ValueError(f"City {city['city_id']} has no gtfs_static_url configured")

    zip_path = BASE_DIR / "data" / f"gtfs_{city['city_id']}.zip"
    gtfs_dir = BASE_DIR / "data" / f"gtfs_{city['city_id']}"
    gtfs_dir.mkdir(parents=True, exist_ok=True)

    verify: ssl.SSLContext | bool = (
        ssl.create_default_context(cafile=str(city["ca_file"])) if city["ca_file"] is not None else True
    )
    with httpx.stream("GET", city["gtfs_static_url"], timeout=120, follow_redirects=True, verify=verify) as response:
        response.raise_for_status()
        with zip_path.open("wb") as f:
            for chunk in response.iter_bytes():
                f.write(chunk)

    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(gtfs_dir)

    for txt_path in gtfs_dir.glob("*.txt"):
        txt_path.rename(txt_path.with_suffix(".csv"))

    print(f"[{city['city_id']}] Downloaded and extracted GTFS static files to {gtfs_dir}")
    return gtfs_dir


def _ensure_gtfs_tables(spark: SparkSession, catalog: str) -> str:
    """Создаёт схему gtfs_static и таблицы в Iceberg, если их ещё нет."""
    ensure_namespaces(spark, catalog)
    cities_table = f"{catalog}.gtfs_static.cities"
    spark.sql(
        f"""
        CREATE TABLE IF NOT EXISTS {cities_table} (
            city_id STRING,
            timezone STRING
        )
        USING iceberg
        """
    )
    for table_name, _, schema in GTFS_TABLES:
        full_table = f"{catalog}.gtfs_static.{table_name}"
        cols_ddl = ", ".join(f"{f.name} {SPARK_SQL_TYPE_MAP[type(f.dataType)]}" for f in schema.fields)
        spark.sql(
            f"""
            CREATE TABLE IF NOT EXISTS {full_table} (
                city_id STRING,
                {cols_ddl}
            )
            USING iceberg
            PARTITIONED BY (city_id)
            """
        )
        # Безопасная эволюция схемы для уже созданных Iceberg-таблиц (например, новые колонки routes)
        existing_cols = set(spark.table(full_table).columns)
        missing_cols = [
            f"{f.name} {SPARK_SQL_TYPE_MAP[type(f.dataType)]}"
            for f in schema.fields
            if f.name not in existing_cols
        ]
        if missing_cols:
            spark.sql(f"ALTER TABLE {full_table} ADD COLUMNS ({', '.join(missing_cols)})")
    return cities_table


def _load_csv_to_iceberg(
    spark: SparkSession,
    catalog: str,
    city_id: str,
    table_name: str,
    schema: StructType,
    csv_path: Path,
) -> None:
    """Удаляет старые строки города и загружает CSV-файл в таблицу Iceberg."""
    full_table = f"{catalog}.gtfs_static.{table_name}"
    spark.sql(f"DELETE FROM {full_table} WHERE city_id = :city_id", args={"city_id": city_id})
    if not csv_path.exists():
        print(f"[{city_id}] Skipped {table_name} ({csv_path.name} not found)")
        return

    raw_df = (
        spark.read.option("header", "true")
        .option("encoding", "UTF-8")
        .option("escape", '"')
        .csv(str(csv_path))
    )
    existing_cols = set(raw_df.columns)
    projected_cols = [F.lit(city_id).alias("city_id")]
    for field in schema.fields:
        if field.name in existing_cols:
            col_expr = F.nullif(F.trim(F.col(field.name)), F.lit("")).cast(field.dataType)
        else:
            col_expr = F.lit(None).cast(field.dataType)
        projected_cols.append(col_expr.alias(field.name))

    raw_df.select(*projected_cols).writeTo(full_table).append()
    print(f"[{city_id}] Loaded {table_name} into Iceberg from {csv_path.name}")


def load_gtfs(city: dict, gtfs_dir: Path, spark: SparkSession | None = None) -> None:
    """Загружает GTFS Static одного города в Iceberg и пересчитывает геометрию треков/остановок."""
    catalog = env("ICEBERG_CATALOG")
    own_spark = spark is None
    active_spark = spark or create_spark_session("TransitPulseGTFSStatic")
    try:
        cities_table = _ensure_gtfs_tables(active_spark, catalog)
        city_df = active_spark.createDataFrame(
            [(city["city_id"], city["timezone"])],
            schema="city_id STRING, timezone STRING",
        )
        city_df.createOrReplaceTempView("city_upsert")
        active_spark.sql(
            f"""
            MERGE INTO {cities_table} AS target
            USING city_upsert AS source
            ON target.city_id = source.city_id
            WHEN MATCHED THEN UPDATE SET target.timezone = source.timezone
            WHEN NOT MATCHED THEN INSERT *
            """
        )

        for table_name, filename, schema in GTFS_TABLES:
            _load_csv_to_iceberg(active_spark, catalog, city["city_id"], table_name, schema, gtfs_dir / filename)

        rebuild_route_geometry(active_spark, city_id=city["city_id"], catalog=catalog)
    finally:
        if own_spark:
            active_spark.stop()


def main() -> None:
    """Скачивает и загружает GTFS Static всех настроенных городов в Iceberg."""
    city_dirs = [
        (city, download_gtfs(city))
        for city in load_cities().values()
        if city["gtfs_static_url"]
    ]
    if not city_dirs:
        return

    spark = create_spark_session("TransitPulseGTFSStatic")
    try:
        for city, gtfs_dir in city_dirs:
            load_gtfs(city, gtfs_dir, spark=spark)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
