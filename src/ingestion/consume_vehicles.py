import json

import psycopg
from confluent_kafka import Consumer, KafkaException

from src.config import get_db_params, get_kafka_config

GROUP_ID = "pg-vehicle-positions-writer"
BATCH_SIZE = 500
BATCH_TIMEOUT_SEC = 2.0

INSERT_SQL = """
INSERT INTO vehicle_positions (
    city_id, vehicle_id, route_id, trip_id, lat, lon, speed, event_ts, geom
)
VALUES (
    %s, %s, %s, %s, %s, %s, %s, %s,
    ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography
)
"""


def parse_message(raw_value: bytes) -> tuple | None:
    """Превращает JSON-сообщение из Kafka в кортеж для вставки в vehicle_positions."""
    try:
        data = json.loads(raw_value.decode("utf-8"))
        city_id = data["city_id"]
        if not city_id:
            return None
        lat = float(data["lat"])
        lon = float(data["lon"])
        return (
            city_id,
            data["vehicle_id"],
            data["route_id"],
            data.get("trip_id"),
            lat,
            lon,
            data.get("speed"),
            int(data["event_ts"]),
            lon,
            lat,
        )
    except (ValueError, KeyError, TypeError):
        return None


def main() -> None:
    """Читает батчи из Kafka, пишет в PostgreSQL и коммитит offset только после успеха."""
    kafka_cfg = get_kafka_config()
    db_params = get_db_params()

    consumer = Consumer(
        {
            "bootstrap.servers": kafka_cfg.bootstrap_servers,
            "group.id": GROUP_ID,
            "auto.offset.reset": "earliest",
            "enable.auto.commit": False,
        }
    )
    consumer.subscribe([kafka_cfg.topic_positions])
    print(f"Subscribed to {kafka_cfg.topic_positions} as {GROUP_ID}")

    try:
        while True:
            messages = consumer.consume(num_messages=BATCH_SIZE, timeout=BATCH_TIMEOUT_SEC)
            if not messages:
                continue

            rows = []
            for msg in messages:
                if msg.error():
                    print(f"Kafka message error: {msg.error()}")
                    continue
                row = parse_message(msg.value())
                if row is not None:
                    rows.append(row)

            if rows:
                try:
                    with psycopg.connect(**db_params) as conn, conn.cursor() as cur:
                        cur.executemany(INSERT_SQL, rows)
                    consumer.commit(asynchronous=False)
                    print(f"Inserted {len(rows)} rows into vehicle_positions")
                except (psycopg.Error, KafkaException) as exc:
                    print(f"Error writing batch / committing offset: {exc}")
    except KeyboardInterrupt:
        print("\nStopped")
    finally:
        consumer.close()


if __name__ == "__main__":
    main()
