import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CA_FILE = BASE_DIR / "certs" / "Russian_Trusted_CA.pem"

DB_PARAMS = {
    "host": os.environ.get("POSTGRES_HOST", "localhost"),
    "port": int(os.environ.get("POSTGRES_PORT", "5432")),
    "user": os.environ.get("POSTGRES_USER", "transit"),
    "password": os.environ.get("POSTGRES_PASSWORD", "transit"),
    "dbname": os.environ.get("POSTGRES_DB", "transit_dwh"),
}

KAFKA_BOOTSTRAP_SERVERS = os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
KAFKA_TOPIC_POSITIONS = os.environ.get("KAFKA_TOPIC_POSITIONS", "transit.gtfs_rt.vehicle_positions")
KAFKA_TOPIC_DLQ = os.environ.get("KAFKA_TOPIC_DLQ", "transit.gtfs_rt.dlq")