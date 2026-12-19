import os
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
        cities[city_id] = {
            "city_id": city_id,
            "gtfs_rt_url": raw["gtfs_rt_url"],
            "timezone": raw["timezone"],
            "bbox": raw["bbox"],
            "gtfs_rt_params": raw.get("gtfs_rt_params") or {},
            "gtfs_static_url": raw.get("gtfs_static_url"),
            "ca_file": (BASE_DIR / ca_rel) if ca_rel else None,
        }
    return cities
