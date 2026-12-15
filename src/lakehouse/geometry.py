from __future__ import annotations

import itertools
import math
from collections.abc import Sequence

from shapely import wkt
from shapely.geometry import LineString, Point

EARTH_RADIUS_M = 6_371_008.8


def haversine_m(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """Вычисляет геодезическое расстояние между двумя WGS84-точками в метрах."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2.0) ** 2
    return 2.0 * EARTH_RADIUS_M * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def linestring_length_m(coords: Sequence[tuple[float, float]]) -> float:
    """Вычисляет длину полилинии [(lon, lat), ...] в метрах по формуле гаверсинусов."""
    if len(coords) < 2:
        return 0.0
    total = 0.0
    for (lon1, lat1), (lon2, lat2) in itertools.pairwise(coords):
        total += haversine_m(lon1, lat1, lon2, lat2)
    return total


def build_track_line(coords: Sequence[tuple[float, float]]) -> LineString:
    """Строит геометрию маршрута LineString в координатах (lon, lat)."""
    if len(coords) < 2:
        raise ValueError("Track requires at least 2 coordinate pairs")
    return LineString(coords)


def line_from_wkt(wkt_str: str) -> LineString:
    """Восстанавливает Shapely LineString из WKT-строки."""
    geom = wkt.loads(wkt_str)
    if not isinstance(geom, LineString):
        raise TypeError(f"Expected LineString WKT, got {geom.geom_type}")
    return geom


def project_point(
    line: LineString,
    lon: float,
    lat: float,
    max_dist_deg: float = 0.0015,
) -> float | None:
    """Проецирует точку (lon, lat) на линию маршрута в диапазон [0.0, 1.0] с отсечкой по расстоянию."""
    pt = Point(lon, lat)
    if line.distance(pt) > max_dist_deg:
        return None
    return float(line.project(pt, normalized=True))
