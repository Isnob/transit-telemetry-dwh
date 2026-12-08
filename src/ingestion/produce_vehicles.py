import json
import ssl
import time

import httpx
from confluent_kafka import KafkaException, Producer
from google.transit import gtfs_realtime_pb2

from src.config import (
    CA_FILE,
    KAFKA_BOOTSTRAP_SERVERS,
    KAFKA_TOPIC_DLQ,
    KAFKA_TOPIC_POSITIONS,
)

URL = "https://transport.orgp.spb.ru/Portal/transport/internalapi/gtfs/realtime/vehicle"
PARAMS = {"bbox": "29.5,59.6,31.0,60.3", "transports": "bus,trolley,tram"}
POLL_INTERVAL_SEC = 20

SPB_LAT_MIN, SPB_LAT_MAX = 59.4, 60.5
SPB_LON_MIN, SPB_LON_MAX = 29.0, 31.5
MAX_SPEED_MS = 45.0


def validate_ping(payload: dict, now_ts: int) -> str | None:
    """Проверяет пинг: возвращает код ошибки для DLQ или None, если всё ок."""
    if not payload.get("vehicle_id") or not payload.get("route_id"):
        return "missing_ids"

    lat, lon = payload.get("lat"), payload.get("lon")
    if lat is None or lon is None or not (SPB_LAT_MIN <= lat <= SPB_LAT_MAX and SPB_LON_MIN <= lon <= SPB_LON_MAX):
        return "out_of_bbox"

    speed = payload.get("speed")
    if speed is not None and (speed < 0 or speed > MAX_SPEED_MS):
        return "invalid_speed"

    event_ts = payload.get("event_ts")
    if not event_ts or (now_ts - event_ts) > 3600 or (event_ts - now_ts) > 300:
        return "invalid_timestamp"

    return None


def main() -> None:
    """Опрашивает GTFS-RT раз в 20 сек, валидирует пинги и отправляет в Kafka или DLQ."""
    ssl_ctx = ssl.create_default_context(cafile=str(CA_FILE))
    producer = Producer({"bootstrap.servers": KAFKA_BOOTSTRAP_SERVERS})
    print(f"Publishing to {KAFKA_TOPIC_POSITIONS} (DLQ: {KAFKA_TOPIC_DLQ})")

    try:
        with httpx.Client(timeout=30, verify=ssl_ctx) as client:
            while True:
                try:
                    response = client.get(URL, params=PARAMS)
                    response.raise_for_status()

                    feed = gtfs_realtime_pb2.FeedMessage()
                    feed.ParseFromString(response.content)

                    now_ts = int(time.time())
                    valid_cnt = 0
                    dlq_cnt = 0

                    for entity in feed.entity:
                        if not entity.HasField("vehicle"):
                            continue

                        v = entity.vehicle
                        payload = {
                            "city_id": "spb",
                            "vehicle_id": v.vehicle.id or None,
                            "route_id": v.trip.route_id or None,
                            "trip_id": v.trip.trip_id or None,
                            "lat": float(v.position.latitude),
                            "lon": float(v.position.longitude),
                            "speed": float(v.position.speed),
                            "event_ts": int(v.timestamp),
                            "ingested_at": now_ts,
                        }
                        key = f"spb:{payload['vehicle_id'] or 'unknown'}"

                        error = validate_ping(payload, now_ts)
                        if error is None:
                            producer.produce(KAFKA_TOPIC_POSITIONS, key=key, value=json.dumps(payload))
                            valid_cnt += 1
                        else:
                            dlq_event = {"error_reason": error, "payload": payload}
                            producer.produce(KAFKA_TOPIC_DLQ, key=key, value=json.dumps(dlq_event))
                            dlq_cnt += 1

                    producer.flush(timeout=10)
                    print(f"Published {valid_cnt} valid, {dlq_cnt} dlq")
                except (httpx.HTTPError, KafkaException) as exc:
                    print(f"Error polling/publishing vehicles: {exc}")
                time.sleep(POLL_INTERVAL_SEC)
    except KeyboardInterrupt:
        print("\nStopped")
    finally:
        producer.flush(timeout=10)


if __name__ == "__main__":
    main()
