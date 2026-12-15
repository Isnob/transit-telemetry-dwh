import csv
import ssl
import zipfile
from pathlib import Path

import httpx
import psycopg

from src.config import BASE_DIR, CityConfig, get_db_params, load_cities

TABLES = [
    ("agencies", "agency.csv"),
    ("calendar", "calendar.csv"),
    ("calendar_dates", "calendar_dates.csv"),
    ("routes", "routes.csv"),
    ("stops", "stops.csv"),
    ("trips", "trips.csv"),
    ("stop_times", "stop_times.csv"),
    ("frequencies", "frequencies.csv"),
    ("shapes", "shapes.csv"),
]

TABLE_COLUMNS_SQL = """
SELECT column_name
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name = %s
  AND column_name NOT IN ('city_id', 'geom')
ORDER BY ordinal_position
"""


def download_gtfs(city: CityConfig) -> Path:
    """Download a city's GTFS static archive and extract CSV files."""
    assert city.gtfs_static_url is not None
    zip_path = BASE_DIR / "data" / f"gtfs_{city.city_id}.zip"
    gtfs_dir = BASE_DIR / "data" / f"gtfs_{city.city_id}"
    gtfs_dir.mkdir(parents=True, exist_ok=True)
    zip_path.parent.mkdir(parents=True, exist_ok=True)

    verify: ssl.SSLContext | bool = (
        ssl.create_default_context(cafile=str(city.ca_file)) if city.ca_file is not None else True
    )
    response = httpx.get(city.gtfs_static_url, timeout=120, follow_redirects=True, verify=verify)
    response.raise_for_status()
    zip_path.write_bytes(response.content)

    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(gtfs_dir)

    for txt_path in gtfs_dir.glob("*.txt"):
        txt_path.rename(txt_path.with_suffix(".csv"))

    print(f"[{city.city_id}] Downloaded and extracted GTFS static files to {gtfs_dir}")
    return gtfs_dir


def _load_csv(cur: psycopg.Cursor, city_id: str, table: str, csv_path: Path) -> None:
    """Delete city's previous rows and bulk-load a GTFS CSV file via COPY."""
    cur.execute(f"DELETE FROM {table} WHERE city_id = %s", (city_id,))
    if not csv_path.exists():
        print(f"[{city_id}] Skipped {table} ({csv_path.name} not found)")
        return

    cur.execute(TABLE_COLUMNS_SQL, (table,))
    table_cols = [row[0] for row in cur.fetchall()]

    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        csv_cols = set(reader.fieldnames or [])
        cols = [col for col in table_cols if col in csv_cols]
        col_list = ", ".join(cols)
        sql = f"COPY {table} (city_id, {col_list}) FROM STDIN"
        with cur.copy(sql) as copy:
            for row in reader:
                copy.write_row((city_id, *(row[col] or None for col in cols)))

    print(f"[{city_id}] Loaded {table} from {csv_path.name}")


def load_gtfs(city: CityConfig, gtfs_dir: Path) -> None:
    """Load extracted GTFS CSV files for one city into PostgreSQL."""
    with psycopg.connect(**get_db_params()) as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO cities (city_id, timezone)
            VALUES (%s, %s)
            ON CONFLICT (city_id) DO UPDATE SET timezone = EXCLUDED.timezone
            """,
            (city.city_id, city.timezone),
        )
        for table, filename in TABLES:
            _load_csv(cur, city.city_id, table, gtfs_dir / filename)

        cur.execute(
            """
            UPDATE stops
            SET geom = ST_SetSRID(ST_MakePoint(stop_lon, stop_lat), 4326)::geography
            WHERE city_id = %s AND stop_lat IS NOT NULL AND stop_lon IS NOT NULL
            """,
            (city.city_id,),
        )
        print(f"[{city.city_id}] Updated stops.geom")


def main() -> None:
    """Download and load GTFS static feeds for all configured cities."""
    for city in load_cities().values():
        if not city.gtfs_static_url:
            continue
        gtfs_dir = download_gtfs(city)
        load_gtfs(city, gtfs_dir)


if __name__ == "__main__":
    main()
