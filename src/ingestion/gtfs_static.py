import ssl
import zipfile
from pathlib import Path

import httpx
import psycopg

from src.config import BASE_DIR, CA_FILE, DB_PARAMS

GTFS_URL = "https://transport.orgp.spb.ru/Portal/transport/internalapi/gtfs/feed.zip"
ZIP_PATH = BASE_DIR / "data" / "feed.zip"
GTFS_DIR = BASE_DIR / "data" / "gtfs_spb"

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


def download_gtfs() -> None:
    """Download the SPb GTFS static archive and extract CSV files."""
    GTFS_DIR.mkdir(parents=True, exist_ok=True)
    ZIP_PATH.parent.mkdir(parents=True, exist_ok=True)
    ssl_ctx = ssl.create_default_context(cafile=str(CA_FILE))

    response = httpx.get(GTFS_URL, timeout=60, follow_redirects=True, verify=ssl_ctx)
    response.raise_for_status()
    ZIP_PATH.write_bytes(response.content)

    with zipfile.ZipFile(ZIP_PATH) as zf:
        zf.extractall(GTFS_DIR)

    for txt_path in GTFS_DIR.glob("*.txt"):
        txt_path.rename(txt_path.with_suffix(".csv"))

    print(f"Downloaded and extracted GTFS static files to {GTFS_DIR}")


def _load_csv(cur: psycopg.Cursor, table: str, csv_path: Path) -> None:
    """Truncate target table and bulk-load a GTFS CSV file via COPY."""
    with csv_path.open("r", encoding="utf-8-sig") as f:
        header = f.readline().strip()
        f.seek(0)
        cur.execute(f"TRUNCATE TABLE {table}")
        sql = f"COPY {table} ({header}) FROM STDIN WITH (FORMAT csv, HEADER true)"
        with cur.copy(sql) as copy:
            while chunk := f.read(1024 * 1024):
                copy.write(chunk)


def load_gtfs() -> None:
    """Load extracted GTFS CSV files into PostgreSQL and populate stop geometries."""
    with psycopg.connect(**DB_PARAMS) as conn, conn.cursor() as cur:
        for table, filename in TABLES:
            _load_csv(cur, table, GTFS_DIR / filename)
            print(f"Loaded {table} from {filename}")

        cur.execute(
            """
            UPDATE stops
            SET geom = ST_SetSRID(ST_MakePoint(stop_lon, stop_lat), 4326)::geography
            WHERE stop_lat IS NOT NULL AND stop_lon IS NOT NULL
            """
        )
        print("Updated stops.geom")


if __name__ == "__main__":
    download_gtfs()
    load_gtfs()
