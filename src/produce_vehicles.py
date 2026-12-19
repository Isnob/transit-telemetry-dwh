import json
import ssl
import time
from collections import Counter
from contextlib import ExitStack

import httpx
from confluent_kafka import KafkaException, Producer
from google.transit import gtfs_realtime_pb2

from src.config import env, load_cities

POLL_INTERVAL_SEC = 20
MAX_SPEED_MS = 45.0


def validate_ping(payload: dict, now_ts: int, bbox: dict) -> str | None:
    """Проверяет пинг: возвращает код ошибки для DLQ или None, если всё ок."""
    if not payload.get("vehicle_id") or not payload.get("route_id"):
        return "missing_ids"

    lat, lon = payload.get("lat"), payload.get("lon")
    if (
        lat is None
        or lon is None
        or not (bbox["lat_min"] <= lat <= bbox["lat_max"] and bbox["lon_min"] <= lon <= bbox["lon_max"])
    ):
        return "out_of_bbox"

    speed = payload.get("speed")
    if speed is not None and (speed < 0 or speed > MAX_SPEED_MS):
        return "invalid_speed"

    event_ts = payload.get("event_ts")
    if not event_ts or (now_ts - event_ts) > 3600 or (event_ts - now_ts) > 300:
        return "invalid_timestamp"

    return None


def build_ssl_verify(city: dict) -> ssl.SSLContext | bool:
    """Возвращает SSL-контекст с кастомным CA для города или стандартную проверку."""
    if city["ca_file"] is not None:
        return ssl.create_default_context(cafile=str(city["ca_file"]))
    return True


def parse_vehicle_entity(
    entity: gtfs_realtime_pb2.FeedEntity,
    city_id: str,
    feed_ts: int,
    now_ts: int,
) -> dict | None:
    """Извлекает словарь телеметрии ТС из GTFS-RT FeedEntity с проверкой опциональных полей."""
    if not entity.HasField("vehicle"):
        return None

    v = entity.vehicle
    has_pos = v.HasField("position")
    return {
        "city_id": city_id,
        "vehicle_id": v.vehicle.id or None,
        "route_id": v.trip.route_id or None,
        "trip_id": v.trip.trip_id or None,
        "lat": float(v.position.latitude) if has_pos and v.position.HasField("latitude") else None,
        "lon": float(v.position.longitude) if has_pos and v.position.HasField("longitude") else None,
        "speed": float(v.position.speed) if has_pos and v.position.HasField("speed") else None,
        "event_ts": int(v.timestamp or feed_ts),
        "ingested_at": now_ts,
    }


def poll_city(
    client: httpx.Client,
    city: dict,
    producer: Producer,
    topic_positions: str,
    topic_dlq: str,
) -> tuple[int, int, Counter[str]]:
    """Выполняет один опрос GTFS-RT для города, валидирует пинги и отправляет в Kafka/DLQ."""
    response = client.get(city["gtfs_rt_url"], params=city["gtfs_rt_params"] or None)
    response.raise_for_status()

    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(response.content)

    now_ts = int(time.time())
    valid_cnt = 0
    dlq_cnt = 0
    dlq_reasons: Counter[str] = Counter()

    for entity in feed.entity:
        payload = parse_vehicle_entity(entity, city["city_id"], int(feed.header.timestamp), now_ts)
        if payload is None:
            continue

        key = f"{city['city_id']}:{payload['vehicle_id'] or 'unknown'}"

        error = validate_ping(payload, now_ts, city["bbox"])
        if error is None:
            producer.produce(topic_positions, key=key, value=json.dumps(payload))
            valid_cnt += 1
        else:
            dlq_event = {"error_reason": error, "payload": payload}
            producer.produce(topic_dlq, key=key, value=json.dumps(dlq_event))
            dlq_cnt += 1
            dlq_reasons[error] += 1

    producer.flush(timeout=10)
    return valid_cnt, dlq_cnt, dlq_reasons


def main() -> None:
    """Опрашивает GTFS-RT всех городов из конфига каждые 20 сек и пишет в Kafka/DLQ."""
    cities = list(load_cities().values())
    bootstrap_servers = env("KAFKA_BOOTSTRAP_SERVERS")
    topic_positions = env("KAFKA_TOPIC_POSITIONS")
    topic_dlq = env("KAFKA_TOPIC_DLQ")

    producer = Producer({"bootstrap.servers": bootstrap_servers})
    city_names = ", ".join(c["city_id"] for c in cities)
    print(f"[{city_names}] Publishing -> {topic_positions} (DLQ: {topic_dlq})")

    try:
        with ExitStack() as stack:
            clients = {
                city["city_id"]: stack.enter_context(httpx.Client(timeout=30, verify=build_ssl_verify(city)))
                for city in cities
            }

            while True:
                for city in cities:
                    try:
                        valid_cnt, dlq_cnt, dlq_reasons = poll_city(
                            clients[city["city_id"]],
                            city,
                            producer,
                            topic_positions,
                            topic_dlq,
                        )
                        summary = f"[{city['city_id']}] Published {valid_cnt} valid, {dlq_cnt} dlq"
                        if dlq_cnt > 0:
                            summary += f" (reasons: {dict(dlq_reasons)})"
                        print(summary)
                    except (httpx.HTTPError, KafkaException) as exc:
                        print(f"[{city['city_id']}] Error polling/publishing vehicles: {exc}")

                time.sleep(POLL_INTERVAL_SEC)
    except KeyboardInterrupt:
        print("\nStopped")
    finally:
        producer.flush(timeout=10)


if __name__ == "__main__":
    main()
