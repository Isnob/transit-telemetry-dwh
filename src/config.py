import os
import ssl
from pathlib import Path

import yaml

BASE_DIR = Path(__file__).resolve().parent.parent
CITIES_CONFIG_FILE = BASE_DIR / "config" / "cities.yaml"


def env(name: str) -> str:
    """Читает обязательную переменную окружения (лениво, чтобы тесты работали без .env)."""
    return os.environ[name]


def load_cities(path: Path = CITIES_CONFIG_FILE) -> dict[str, dict]:
    """Загружает конфигурацию городов из YAML в обычные словари."""
    raw_cities = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    cities: dict[str, dict] = {}
    for city_id, raw in raw_cities.items():
        ca_rel = raw.get("ca_file")
        bbox = raw["bbox"]
        default_center = {
            "lat": round((bbox["lat_min"] + bbox["lat_max"]) / 2.0, 4),
            "lon": round((bbox["lon_min"] + bbox["lon_max"]) / 2.0, 4),
            "zoom": 12,
        }
        cities[city_id] = {
            "city_id": city_id,
            "display_name": raw.get("display_name") or city_id.upper(),
            "country": raw.get("country") or "",
            "gtfs_rt_url": raw["gtfs_rt_url"],
            "timezone": raw["timezone"],
            "bbox": bbox,
            "center": raw.get("center") or default_center,
            "landmarks": raw.get("landmarks") or [],
            "gtfs_rt_params": raw.get("gtfs_rt_params") or {},
            "gtfs_static_url": raw.get("gtfs_static_url"),
            "ca_file": (BASE_DIR / ca_rel) if ca_rel else None,
        }
    return cities


def build_ssl_verify(city: dict) -> ssl.SSLContext | bool:
    """Возвращает SSL-контекст с кастомным CA для города или стандартную проверку."""
    if city["ca_file"] is not None:
        return ssl.create_default_context(cafile=str(city["ca_file"]))
    return True
