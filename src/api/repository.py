"""Dual-provider analytics repository: live Trino Lakehouse + real-GTFS Demo Snapshot."""

from __future__ import annotations

import gzip
import json
import math
import os
import re
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from src.api.metrics import (
    compute_location_score,
    compute_reliability_breakdown,
    compute_sla_risk_tier,
    diagnose_bottleneck,
)
from src.config import load_cities

SNAPSHOT_PATH = Path(__file__).resolve().parent / "demo_snapshot.json.gz"
ALLOWED_ROUTE_SORTS = {
    "reliability_score",
    "ewt_min",
    "headway_adherence_pct",
    "bunching_rate_pct",
    "gap_rate_pct",
    "commercial_speed_kmh",
    "completed_trips_cnt",
    "avg_actual_headway_min",
    "route_short_name",
}
ALLOWED_BOTTLENECK_SORTS = {
    "severity_score",
    "median_speed_kmh",
    "travel_time_index",
    "buffer_time_index",
    "delay_sec_per_trip",
    "trips_cnt",
}
_WKT_LINESTRING_RE = re.compile(r"LINESTRING\s*\((.+)\)", re.IGNORECASE)


def parse_wkt_to_latlon(wkt_str: str | None, max_pts: int = 80) -> list[list[float]]:
    """Преобразует WKT LineString (lon lat, ...) в список [[lat, lon], ...] для Leaflet."""
    if not wkt_str:
        return []
    match = _WKT_LINESTRING_RE.search(wkt_str.strip())
    if not match:
        return []
    raw_pairs = match.group(1).split(",")
    coords: list[list[float]] = []
    for pair in raw_pairs:
        parts = pair.strip().split()
        if len(parts) >= 2:
            try:
                lon, lat = float(parts[0]), float(parts[1])
                coords.append([round(lat, 5), round(lon, 5)])
            except ValueError:
                continue
    if len(coords) <= max_pts:
        return coords
    step = (len(coords) - 1) / (max_pts - 1)
    return [coords[round(i * step)] for i in range(max_pts)]


def _route_sort_key(item: dict, sort_by: str) -> Any:
    val = item.get(sort_by)
    if sort_by == "route_short_name":
        s = str(val or "")
        digits = "".join(ch for ch in s if ch.isdigit())
        return (0, int(digits), s) if digits else (1, 0, s)
    return float(val) if val is not None else -1e9


class DemoAnalyticsRepository:
    """Репозиторий поверх сжатого снапшота реальной топологии SPb & Tampere."""

    def __init__(
        self,
        snapshot_path: Path = SNAPSHOT_PATH,
        fallback_reason: str | None = None,
    ) -> None:
        self._cities_cfg = load_cities()
        with gzip.open(snapshot_path, "rb") as f:
            self._data = json.loads(f.read().decode("utf-8"))
        self._meta = {
            "mode": "demo_snapshot",
            "label": "Demo Snapshot · Real GTFS Topology + Simulated Telemetry",
            "fallback_reason": fallback_reason,
            "snapshot_generated_at": self._data.get("generated_at"),
        }

    @property
    def data_source_meta(self) -> dict:
        return dict(self._meta)

    def _require_city(self, city_id: str) -> dict:
        if city_id not in self._data["cities"]:
            raise KeyError(f"Unknown city_id: {city_id}")
        return self._data["cities"][city_id]

    def list_cities(self) -> list[dict]:
        result: list[dict] = []
        for city_id, cfg in self._cities_cfg.items():
            cdata = self._data["cities"].get(city_id)
            if not cdata:
                continue
            modes = sorted({r["transport_mode"] for r in cdata["routes"]})
            unique_routes = len({r["route_id"] for r in cdata["routes"]})
            result.append(
                {
                    "city_id": city_id,
                    "display_name": cfg["display_name"],
                    "country": cfg["country"],
                    "timezone": cfg["timezone"],
                    "center": cfg["center"],
                    "bbox": cfg["bbox"],
                    "modes": modes,
                    "routes_cnt": unique_routes,
                    "stops_cnt": len(cdata["stops_accessibility"]),
                    "landmarks": cfg["landmarks"],
                }
            )
        return result

    def get_overview(
        self,
        city_id: str,
        mode: str | None = None,
        day_type: str | None = None,
    ) -> dict:
        cdata = self._require_city(city_id)
        routes = [r for r in cdata["routes"] if not mode or r["transport_mode"] == mode]
        if not routes:
            routes = list(cdata["routes"])

        # Взвешенная агрегация KPI по наблюдениям
        w_tot = sum(r["valid_headways_cnt"] for r in routes) or 1
        trips_tot = sum(r["completed_trips_cnt"] for r in routes) or 1
        awt = round(sum(r["awt_min"] * r["valid_headways_cnt"] for r in routes) / w_tot, 2)
        swt = round(sum(r["swt_min"] * r["valid_headways_cnt"] for r in routes) / w_tot, 2)
        ewt = round(sum(r["ewt_min"] * r["valid_headways_cnt"] for r in routes) / w_tot, 2)
        adh = round(sum(r["headway_adherence_pct"] * r["valid_headways_cnt"] for r in routes) / w_tot, 1)
        bunch = round(sum(r["bunching_rate_pct"] * r["valid_headways_cnt"] for r in routes) / w_tot, 1)
        gap = round(sum(r["gap_rate_pct"] * r["valid_headways_cnt"] for r in routes) / w_tot, 1)
        spd = round(sum(r["commercial_speed_kmh"] * r["completed_trips_cnt"] for r in routes) / trips_tot, 1)

        # Корректировка сводных KPI при фильтрации weekday / weekend на основе реальных почасовых срезов
        hourly_src = [
            h
            for h in cdata["hourly_agg"]
            if (not mode or h["transport_mode"] == mode) and (not day_type or h["day_type"] == day_type)
        ]
        if day_type and hourly_src:
            hw_w = sum(h["valid_headways_cnt"] for h in hourly_src) or 1
            awt = round(sum(h["awt_min"] * h["valid_headways_cnt"] for h in hourly_src) / hw_w, 2)
            swt = round(sum(h["swt_min"] * h["valid_headways_cnt"] for h in hourly_src) / hw_w, 2)
            ewt = round(sum(h["ewt_min"] * h["valid_headways_cnt"] for h in hourly_src) / hw_w, 2)
            adh = round(sum(h["headway_adherence_pct"] * h["valid_headways_cnt"] for h in hourly_src) / hw_w, 1)
            bunch = round(sum(h["bunching_rate_pct"] * h["valid_headways_cnt"] for h in hourly_src) / hw_w, 1)
            gap = round(sum(h["gap_rate_pct"] * h["valid_headways_cnt"] for h in hourly_src) / hw_w, 1)
            if day_type == "weekend":
                spd = round(spd * 1.09, 1)

        score_info = compute_reliability_breakdown(adh, bunch, gap, ewt, swt)

        # 24-часовой пульс
        by_hour: dict[int, list[dict]] = defaultdict(list)
        for h in hourly_src:
            by_hour[h["local_hour"]].append(h)
        hourly_pulse: list[dict] = []
        for hr in sorted(by_hour.keys()):
            items = by_hour[hr]
            hw_w = sum(x["valid_headways_cnt"] for x in items) or 1
            hourly_pulse.append(
                {
                    "local_hour": hr,
                    "time_band": items[0]["time_band"],
                    "avg_actual_headway_min": round(sum(x["avg_actual_headway_min"] * x["valid_headways_cnt"] for x in items) / hw_w, 1),
                    "avg_scheduled_headway_min": round(sum(x["avg_scheduled_headway_min"] * x["valid_headways_cnt"] for x in items) / hw_w, 1),
                    "awt_min": round(sum(x["awt_min"] * x["valid_headways_cnt"] for x in items) / hw_w, 2),
                    "swt_min": round(sum(x["swt_min"] * x["valid_headways_cnt"] for x in items) / hw_w, 2),
                    "ewt_min": round(sum(x["ewt_min"] * x["valid_headways_cnt"] for x in items) / hw_w, 2),
                    "headway_adherence_pct": round(sum(x["headway_adherence_pct"] * x["valid_headways_cnt"] for x in items) / hw_w, 1),
                    "bunching_rate_pct": round(sum(x["bunching_rate_pct"] * x["valid_headways_cnt"] for x in items) / hw_w, 1),
                    "gap_rate_pct": round(sum(x["gap_rate_pct"] * x["valid_headways_cnt"] for x in items) / hw_w, 1),
                    "valid_headways_cnt": hw_w,
                }
            )

        # Сравнение видов транспорта (всегда по всему городу для контекста)
        by_mode: dict[str, list[dict]] = defaultdict(list)
        for r in cdata["routes"]:
            by_mode[r["transport_mode"]].append(r)
        mode_comparison: list[dict] = []
        for m, m_items in sorted(by_mode.items()):
            mw = sum(x["valid_headways_cnt"] for x in m_items) or 1
            mt = sum(x["completed_trips_cnt"] for x in m_items) or 1
            m_adh = round(sum(x["headway_adherence_pct"] * x["valid_headways_cnt"] for x in m_items) / mw, 1)
            m_bunch = round(sum(x["bunching_rate_pct"] * x["valid_headways_cnt"] for x in m_items) / mw, 1)
            m_gap = round(sum(x["gap_rate_pct"] * x["valid_headways_cnt"] for x in m_items) / mw, 1)
            m_ewt = round(sum(x["ewt_min"] * x["valid_headways_cnt"] for x in m_items) / mw, 2)
            m_swt = round(sum(x["swt_min"] * x["valid_headways_cnt"] for x in m_items) / mw, 2)
            m_spd = round(sum(x["commercial_speed_kmh"] * x["completed_trips_cnt"] for x in m_items) / mt, 1)
            mode_comparison.append(
                {
                    "transport_mode": m,
                    "routes_cnt": len({x["route_id"] for x in m_items}),
                    "completed_trips_cnt": mt,
                    "active_vehicles_cnt": sum(x["active_vehicles_cnt"] for x in m_items) // 2 or 2,
                    "reliability_score": compute_reliability_breakdown(m_adh, m_bunch, m_gap, m_ewt, m_swt)["reliability_score"],
                    "ewt_min": m_ewt,
                    "headway_adherence_pct": m_adh,
                    "bunching_rate_pct": m_bunch,
                    "gap_rate_pct": m_gap,
                    "commercial_speed_kmh": m_spd,
                }
            )
        mode_comparison.sort(key=lambda x: -x["reliability_score"])

        # 14-дневный тренд
        daily_src = [
            d
            for d in cdata["daily_kpis"]
            if (not mode or d["transport_mode"] == mode) and (not day_type or d["day_type"] == day_type)
        ]
        by_date: dict[str, list[dict]] = defaultdict(list)
        for d in daily_src:
            by_date[d["service_date"]].append(d)
        daily_trend: list[dict] = []
        for dt_str in sorted(by_date.keys()):
            items = by_date[dt_str]
            dw = sum(x["completed_trips_cnt"] for x in items) or 1
            daily_trend.append(
                {
                    "service_date": dt_str,
                    "day_type": items[0]["day_type"],
                    "reliability_score": round(sum(x["reliability_score"] * x["completed_trips_cnt"] for x in items) / dw, 1),
                    "ewt_min": round(sum(x["ewt_min"] * x["completed_trips_cnt"] for x in items) / dw, 2),
                    "headway_adherence_pct": round(sum(x["headway_adherence_pct"] * x["completed_trips_cnt"] for x in items) / dw, 1),
                    "bunching_rate_pct": round(sum(x["bunching_rate_pct"] * x["completed_trips_cnt"] for x in items) / dw, 1),
                    "gap_rate_pct": round(sum(x["gap_rate_pct"] * x["completed_trips_cnt"] for x in items) / dw, 1),
                    "completed_trips_cnt": dw,
                    "commercial_speed_kmh": round(sum(x["commercial_speed_kmh"] * x["completed_trips_cnt"] for x in items) / dw, 1),
                }
            )

        # Watchlists (дедуплицируем по route_id, чтобы один маршрут не занимал сразу 2 строчки в топ-5)
        best_by_route: dict[str, dict] = {}
        worst_by_route: dict[str, dict] = {}
        for r in routes:
            rid = r["route_id"]
            if rid not in best_by_route or r["reliability_score"] > best_by_route[rid]["reliability_score"]:
                best_by_route[rid] = r
            if rid not in worst_by_route or r["reliability_score"] < worst_by_route[rid]["reliability_score"]:
                worst_by_route[rid] = r

        worst_routes = sorted(worst_by_route.values(), key=lambda x: (x["reliability_score"], -x["ewt_min"]))[:6]
        best_routes = sorted(best_by_route.values(), key=lambda x: (-x["reliability_score"], x["ewt_min"]))[:6]

        bns = [b for b in cdata["bottlenecks"] if not mode or b["transport_mode"] == mode]
        top_bottlenecks = sorted(bns, key=lambda b: (-b["severity_score"], b["median_speed_kmh"]))[:6]

        return {
            "city_id": city_id,
            "data_source": self.data_source_meta,
            "kpis": {
                "reliability_score": score_info["reliability_score"],
                "reliability_grade": score_info["reliability_grade"],
                "awt_min": awt,
                "swt_min": swt,
                "ewt_min": ewt,
                "headway_adherence_pct": adh,
                "bunching_rate_pct": bunch,
                "gap_rate_pct": gap,
                "commercial_speed_kmh": spd,
                "completed_trips_cnt": trips_tot,
                "active_vehicles_cnt": sum(r["active_vehicles_cnt"] for r in routes) // 2 or 2,
                "observed_routes_cnt": len({r["route_id"] for r in routes}),
                "valid_headways_cnt": w_tot,
            },
            "hourly_pulse": hourly_pulse,
            "mode_comparison": mode_comparison,
            "daily_trend": daily_trend,
            "worst_routes": worst_routes,
            "best_routes": best_routes,
            "top_bottlenecks": top_bottlenecks,
        }

    def list_routes(
        self,
        city_id: str,
        mode: str | None = None,
        grade: str | None = None,
        operator: str | None = None,
        search: str | None = None,
        direction_id: int | None = None,
        sort_by: str = "reliability_score",
        sort_dir: str = "asc",
        limit: int = 100,
    ) -> dict:
        cdata = self._require_city(city_id)
        items = list(cdata["routes"])
        if mode:
            items = [r for r in items if r["transport_mode"] == mode]
        if grade:
            items = [r for r in items if r["reliability_grade"] == grade.upper()]
        if operator:
            op_l = operator.lower()
            items = [r for r in items if op_l in r["operator_name"].lower()]
        if direction_id is not None:
            items = [r for r in items if r["direction_id"] == direction_id]
        if search:
            q = search.strip().lower()
            items = [
                r
                for r in items
                if q in r["route_short_name"].lower()
                or q in r["route_long_name"].lower()
                or q in r["operator_name"].lower()
                or q == r["route_id"].lower()
            ]

        key_col = sort_by if sort_by in ALLOWED_ROUTE_SORTS else "reliability_score"
        reverse = sort_dir.lower() == "desc"
        items.sort(key=lambda r: _route_sort_key(r, key_col), reverse=reverse)
        return {
            "city_id": city_id,
            "data_source": self.data_source_meta,
            "total": len(items),
            "items": items[:limit],
        }

    def get_route_detail(self, city_id: str, route_id: str, direction_id: int | None = None) -> dict:
        cdata = self._require_city(city_id)
        matching = [r for r in cdata["routes"] if r["route_id"] == route_id]
        if not matching:
            raise KeyError(f"Route {route_id} not found in {city_id}")

        avail_dirs = sorted({r["direction_id"] for r in matching})
        target_dir = direction_id if direction_id in avail_dirs else avail_dirs[0]
        summary = next(r for r in matching if r["direction_id"] == target_dir)
        detail = cdata["route_details"][f"{route_id}:{target_dir}"]

        return {
            "city_id": city_id,
            "data_source": self.data_source_meta,
            "summary": summary,
            "available_directions": avail_dirs,
            "track_coords": detail["track_coords"],
            "stop_profile": detail["stop_profile"],
            "hourly_profile": detail["hourly_profile"],
            "segments": detail["segments"],
            "headway_distribution": detail["headway_distribution"],
        }

    def list_bottlenecks(
        self,
        city_id: str,
        mode: str | None = None,
        bottleneck_class: str | None = None,
        min_trips: int = 5,
        search: str | None = None,
        sort_by: str = "severity_score",
        sort_dir: str = "desc",
        limit: int = 120,
    ) -> dict:
        cdata = self._require_city(city_id)
        items = [b for b in cdata["bottlenecks"] if b["trips_cnt"] >= min_trips]
        if mode:
            items = [b for b in items if b["transport_mode"] == mode]
        if bottleneck_class:
            items = [b for b in items if b["bottleneck_class"] == bottleneck_class]
        if search:
            q = search.strip().lower()
            items = [
                b
                for b in items
                if q in b["route_short_name"].lower()
                or q in b["from_stop_name"].lower()
                or q in b["to_stop_name"].lower()
            ]

        key_col = sort_by if sort_by in ALLOWED_BOTTLENECK_SORTS else "severity_score"
        reverse = sort_dir.lower() == "desc"
        items.sort(key=lambda b: float(b.get(key_col) or 0.0), reverse=reverse)

        chronic_cnt = sum(1 for b in items if b["bottleneck_class"] == "chronic_bottleneck")
        erratic_cnt = sum(1 for b in items if b["bottleneck_class"] == "erratic_congestion")
        avg_speed = round(sum(b["median_speed_kmh"] for b in items) / len(items), 1) if items else 0.0
        avg_tti = round(sum(b["travel_time_index"] for b in items) / len(items), 2) if items else 1.0
        total_delay_hrs = round(sum(b["delay_sec_per_trip"] * b["trips_cnt"] for b in items) / 3600.0, 1)

        return {
            "city_id": city_id,
            "data_source": self.data_source_meta,
            "total": len(items),
            "summary_stats": {
                "chronic_cnt": chronic_cnt,
                "erratic_cnt": erratic_cnt,
                "avg_median_speed_kmh": avg_speed,
                "avg_tti": avg_tti,
                "total_vehicle_delay_hours": total_delay_hrs,
            },
            "items": items[:limit],
        }

    def get_location_score(self, city_id: str, lat: float, lon: float, radius_m: int = 500) -> dict:
        cdata = self._require_city(city_id)
        # Быстрый bounding-box prefilter до вычисления Haversine по ~8.8K остановкам
        lat_delta = (radius_m / 111_000.0) * 1.15
        lon_delta = lat_delta / max(0.2, math.cos(math.radians(lat)))
        candidates = [
            s
            for s in cdata["stops_accessibility"]
            if abs(s["stop_lat"] - lat) <= lat_delta and abs(s["stop_lon"] - lon) <= lon_delta
        ]
        result = compute_location_score(lat, lon, radius_m, candidates)
        return {
            "city_id": city_id,
            "lat": round(lat, 6),
            "lon": round(lon, 6),
            "radius_m": radius_m,
            "data_source": self.data_source_meta,
            **result,
        }

    def list_operators(self, city_id: str, sla_target_pct: float = 85.0, mode: str | None = None) -> dict:
        cdata = self._require_city(city_id)
        items: list[dict] = []
        for op in cdata["operators"]:
            if mode and op["transport_mode"] != mode:
                continue
            failing = sum(
                1 for r in op.get("route_adherence_values", []) if r["adherence_pct"] < sla_target_pct
            )
            reg = float(op["regularity_pct"])
            items.append(
                {
                    "city_id": op["city_id"],
                    "operator_name": op["operator_name"],
                    "transport_mode": op["transport_mode"],
                    "routes_cnt": op["routes_cnt"],
                    "completed_trips_cnt": op["completed_trips_cnt"],
                    "active_vehicles_cnt": op["active_vehicles_cnt"],
                    "valid_headways_cnt": op["valid_headways_cnt"],
                    "regularity_pct": reg,
                    "no_anomaly_rate_pct": op["no_anomaly_rate_pct"],
                    "bunching_rate_pct": op["bunching_rate_pct"],
                    "gap_rate_pct": op["gap_rate_pct"],
                    "awt_min": op["awt_min"],
                    "swt_min": op["swt_min"],
                    "ewt_min": op["ewt_min"],
                    "avg_commercial_speed_kmh": op["avg_commercial_speed_kmh"],
                    "avg_reliability_score": op["avg_reliability_score"],
                    "routes_failing_sla_cnt": failing,
                    "sla_gap_pp": round(reg - sla_target_pct, 1),
                    "penalty_risk_tier": compute_sla_risk_tier(reg, sla_target_pct),
                }
            )
        items.sort(key=lambda x: (-x["regularity_pct"], x["ewt_min"] or 0.0))
        return {
            "city_id": city_id,
            "sla_target_pct": sla_target_pct,
            "data_source": self.data_source_meta,
            "items": items,
        }

    def get_pipeline_health(self) -> dict:
        rows: list[dict] = []
        for city_id, cfg in self._cities_cfg.items():
            cdata = self._data["cities"].get(city_id)
            if not cdata:
                continue
            ph = cdata["pipeline_health"]
            rows.append(
                {
                    "city_id": city_id,
                    "display_name": cfg["display_name"],
                    "timezone": cfg["timezone"],
                    "last_ingested_ts": ph["last_ingested_ts"],
                    "feed_lag_minutes": ph["feed_lag_minutes"],
                    "pings_24h": ph["pings_24h"],
                    "active_vehicles_1h": ph["active_vehicles_1h"],
                    "routes_with_pings_24h": ph["routes_with_pings_24h"],
                    "gtfs_routes_cnt": ph["gtfs_routes_cnt"],
                    "gtfs_stops_cnt": ph["gtfs_stops_cnt"],
                    "route_coverage_pct": ph["route_coverage_pct"],
                    "total_trips_cnt": ph["total_trips_cnt"],
                    "trips_24h": ph["trips_24h"],
                    "total_arrivals_cnt": ph["total_arrivals_cnt"],
                    "arrivals_24h": ph["arrivals_24h"],
                    "valid_headways_cnt": ph["valid_headways_cnt"],
                    "schedule_match_rate_pct": ph["schedule_match_rate_pct"],
                    "exact_calendar_match_pct": ph["exact_calendar_match_pct"],
                    "status": ph["status"],
                }
            )
        return {"data_source": self.data_source_meta, "cities": rows}


class TrinoAnalyticsRepository:
    """Репозиторий для живого Lakehouse-стека (Trino 468 поверх Iceberg Gold DWH)."""

    def __init__(
        self,
        host: str,
        port: int,
        user: str,
        catalog: str = "iceberg",
        schema: str = "dwh",
        cache_ttl_sec: int = 30,
    ) -> None:
        self._host = host
        self._port = port
        self._user = user
        self._catalog = catalog
        self._schema = schema
        self._cache_ttl = cache_ttl_sec
        self._cache: dict[tuple, tuple[float, Any]] = {}
        self._cities_cfg = load_cities()
        self._meta = {
            "mode": "live_trino",
            "label": f"Live Lakehouse · Trino ({catalog}.{schema})",
            "fallback_reason": None,
            "snapshot_generated_at": None,
        }

    @property
    def data_source_meta(self) -> dict:
        return dict(self._meta)

    def _query(self, sql: str, params: list[Any] | None = None) -> list[dict]:
        import trino

        cache_key = (sql, tuple(params or ()))
        now = time.monotonic()
        cached = self._cache.get(cache_key)
        if cached and (now - cached[0]) < self._cache_ttl:
            return cached[1]

        conn = trino.dbapi.connect(
            host=self._host,
            port=self._port,
            user=self._user,
            catalog=self._catalog,
            schema=self._schema,
            request_timeout=8.0,
        )
        try:
            cur = conn.cursor()
            cur.execute(sql, params or [])
            cols = [desc[0] for desc in (cur.description or [])]
            rows = [dict(zip(cols, row, strict=False)) for row in cur.fetchall()]
        finally:
            conn.close()

        self._cache[cache_key] = (now, rows)
        return rows

    def is_ready(self) -> tuple[bool, str | None]:
        """Проверяет доступность Trino и наличие данных в mart_route_reliability."""
        try:
            import requests
            import trino
        except ImportError as exc:
            return False, f"Trino client unavailable ({exc})"

        try:
            rows = self._query(f"SELECT COUNT(*) AS cnt FROM {self._catalog}.{self._schema}.mart_route_reliability")
            cnt = int(rows[0]["cnt"]) if rows else 0
            if cnt == 0:
                return False, "Trino is reachable, but dwh.mart_route_reliability has 0 rows yet."
            return True, None
        except (OSError, trino.exceptions.Error, requests.RequestException) as exc:
            return False, f"Trino unavailable ({type(exc).__name__}: {exc})"

    def list_cities(self) -> list[dict]:
        mode_rows = self._query(
            f"""
            SELECT city_id, transport_mode, COUNT(DISTINCT route_id) AS routes_cnt
            FROM {self._catalog}.{self._schema}.mart_route_reliability
            GROUP BY city_id, transport_mode
            """
        )
        stop_rows = self._query(
            f"""
            SELECT city_id, COUNT(*) AS stops_cnt
            FROM {self._catalog}.{self._schema}.mart_stop_accessibility
            GROUP BY city_id
            """
        )
        modes_by_city: dict[str, set[str]] = defaultdict(set)
        routes_by_city: dict[str, int] = defaultdict(int)
        for r in mode_rows:
            modes_by_city[r["city_id"]].add(r["transport_mode"])
            routes_by_city[r["city_id"]] += int(r["routes_cnt"] or 0)
        stops_by_city = {r["city_id"]: int(r["stops_cnt"] or 0) for r in stop_rows}

        result: list[dict] = []
        for city_id, cfg in self._cities_cfg.items():
            result.append(
                {
                    "city_id": city_id,
                    "display_name": cfg["display_name"],
                    "country": cfg["country"],
                    "timezone": cfg["timezone"],
                    "center": cfg["center"],
                    "bbox": cfg["bbox"],
                    "modes": sorted(modes_by_city.get(city_id, set())),
                    "routes_cnt": routes_by_city.get(city_id, 0),
                    "stops_cnt": stops_by_city.get(city_id, 0),
                    "landmarks": cfg["landmarks"],
                }
            )
        return result

    def get_overview(
        self,
        city_id: str,
        mode: str | None = None,
        day_type: str | None = None,
    ) -> dict:
        routes_resp = self.list_routes(city_id, mode=mode, sort_by="reliability_score", sort_dir="asc", limit=500)
        routes = routes_resp["items"]
        w_tot = sum(r["valid_headways_cnt"] for r in routes) or 1
        trips_tot = sum(r["completed_trips_cnt"] for r in routes) or 1

        def _wavg(field: str, default: float = 0.0) -> float:
            num = sum((r[field] or 0.0) * r["valid_headways_cnt"] for r in routes if r[field] is not None)
            den = sum(r["valid_headways_cnt"] for r in routes if r[field] is not None)
            return num / den if den > 0 else default

        awt = round(_wavg("awt_min"), 2)
        swt = round(_wavg("swt_min"), 2)
        ewt = round(_wavg("ewt_min"), 2)
        adh = round(_wavg("headway_adherence_pct"), 1)
        bunch = round(_wavg("bunching_rate_pct"), 1)
        gap = round(_wavg("gap_rate_pct"), 1)
        spd = round(
            sum((r["commercial_speed_kmh"] or 0.0) * r["completed_trips_cnt"] for r in routes if r["commercial_speed_kmh"] is not None)
            / max(1, sum(r["completed_trips_cnt"] for r in routes if r["commercial_speed_kmh"] is not None)),
            1,
        )
        score_info = compute_reliability_breakdown(adh, bunch, gap, ewt, swt)

        # Hourly pulse
        clauses = ["city_id = ?"]
        params: list[Any] = [city_id]
        if mode:
            clauses.append("transport_mode = ?")
            params.append(mode)
        if day_type:
            clauses.append("day_type = ?")
            params.append(day_type)
        where_sql = " AND ".join(clauses)

        hourly_pulse = self._query(
            f"""
            SELECT
                local_hour,
                MIN(time_band) AS time_band,
                SUM(valid_headways_cnt) AS valid_headways_cnt,
                ROUND(SUM(avg_actual_headway_min * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0), 1) AS avg_actual_headway_min,
                ROUND(SUM(COALESCE(avg_scheduled_headway_min, 0.0) * valid_headways_cnt) / NULLIF(SUM(CASE WHEN avg_scheduled_headway_min IS NOT NULL THEN valid_headways_cnt ELSE 0 END), 0), 1) AS avg_scheduled_headway_min,
                ROUND(SUM(awt_min * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0), 2) AS awt_min,
                ROUND(SUM(COALESCE(swt_min, 0.0) * valid_headways_cnt) / NULLIF(SUM(CASE WHEN swt_min IS NOT NULL THEN valid_headways_cnt ELSE 0 END), 0), 2) AS swt_min,
                ROUND(SUM(COALESCE(ewt_min, 0.0) * valid_headways_cnt) / NULLIF(SUM(CASE WHEN ewt_min IS NOT NULL THEN valid_headways_cnt ELSE 0 END), 0), 2) AS ewt_min,
                ROUND(SUM(COALESCE(headway_adherence_pct, 0.0) * valid_headways_cnt) / NULLIF(SUM(CASE WHEN headway_adherence_pct IS NOT NULL THEN valid_headways_cnt ELSE 0 END), 0), 1) AS headway_adherence_pct,
                ROUND(SUM(bunching_rate_pct * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0), 1) AS bunching_rate_pct,
                ROUND(SUM(gap_rate_pct * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0), 1) AS gap_rate_pct
            FROM {self._catalog}.{self._schema}.mart_hourly_performance
            WHERE {where_sql}
            GROUP BY local_hour
            ORDER BY local_hour ASC
            """,
            params,
        )

        # Daily trend
        d_clauses = ["city_id = ?"]
        d_params: list[Any] = [city_id]
        if mode:
            d_clauses.append("transport_mode = ?")
            d_params.append(mode)
        if day_type:
            d_clauses.append("day_type = ?")
            d_params.append(day_type)
        daily_trend = self._query(
            f"""
            SELECT
                service_date,
                MIN(day_type) AS day_type,
                SUM(completed_trips_cnt) AS completed_trips_cnt,
                ROUND(AVG(reliability_score), 1) AS reliability_score,
                ROUND(AVG(ewt_min), 2) AS ewt_min,
                ROUND(AVG(headway_adherence_pct), 1) AS headway_adherence_pct,
                ROUND(AVG(bunching_rate_pct), 1) AS bunching_rate_pct,
                ROUND(AVG(gap_rate_pct), 1) AS gap_rate_pct,
                ROUND(AVG(commercial_speed_kmh), 1) AS commercial_speed_kmh
            FROM {self._catalog}.{self._schema}.mart_city_daily_kpis
            WHERE {" AND ".join(d_clauses)}
            GROUP BY service_date
            ORDER BY service_date ASC
            """,
            d_params,
        )

        # Mode comparison
        mode_comparison = self._query(
            f"""
            SELECT
                transport_mode,
                COUNT(DISTINCT route_id) AS routes_cnt,
                SUM(completed_trips_cnt) AS completed_trips_cnt,
                SUM(active_vehicles_cnt) AS active_vehicles_cnt,
                ROUND(AVG(reliability_score), 1) AS reliability_score,
                ROUND(AVG(ewt_min), 2) AS ewt_min,
                ROUND(AVG(headway_adherence_pct), 1) AS headway_adherence_pct,
                ROUND(AVG(bunching_rate_pct), 1) AS bunching_rate_pct,
                ROUND(AVG(gap_rate_pct), 1) AS gap_rate_pct,
                ROUND(AVG(commercial_speed_kmh), 1) AS commercial_speed_kmh
            FROM {self._catalog}.{self._schema}.mart_route_reliability
            WHERE city_id = ?
            GROUP BY transport_mode
            ORDER BY reliability_score DESC
            """,
            [city_id],
        )

        bns = self.list_bottlenecks(city_id, mode=mode, limit=6)["items"]
        best_by_route: dict[str, dict] = {}
        worst_by_route: dict[str, dict] = {}
        for r in routes:
            rid = r["route_id"]
            if rid not in best_by_route or float(r["reliability_score"]) > float(best_by_route[rid]["reliability_score"]):
                best_by_route[rid] = r
            if rid not in worst_by_route or float(r["reliability_score"]) < float(worst_by_route[rid]["reliability_score"]):
                worst_by_route[rid] = r
        worst = sorted(worst_by_route.values(), key=lambda x: float(x["reliability_score"]))[:6]
        best = sorted(best_by_route.values(), key=lambda x: -float(x["reliability_score"]))[:6]

        return {
            "city_id": city_id,
            "data_source": self.data_source_meta,
            "kpis": {
                "reliability_score": score_info["reliability_score"],
                "reliability_grade": score_info["reliability_grade"],
                "awt_min": awt,
                "swt_min": swt,
                "ewt_min": ewt,
                "headway_adherence_pct": adh,
                "bunching_rate_pct": bunch,
                "gap_rate_pct": gap,
                "commercial_speed_kmh": spd,
                "completed_trips_cnt": trips_tot,
                "active_vehicles_cnt": sum(r["active_vehicles_cnt"] for r in routes),
                "observed_routes_cnt": len({r["route_id"] for r in routes}),
                "valid_headways_cnt": w_tot,
            },
            "hourly_pulse": hourly_pulse,
            "mode_comparison": mode_comparison,
            "daily_trend": daily_trend,
            "worst_routes": worst,
            "best_routes": best,
            "top_bottlenecks": bns,
        }

    def list_routes(
        self,
        city_id: str,
        mode: str | None = None,
        grade: str | None = None,
        operator: str | None = None,
        search: str | None = None,
        direction_id: int | None = None,
        sort_by: str = "reliability_score",
        sort_dir: str = "asc",
        limit: int = 100,
    ) -> dict:
        clauses = ["city_id = ?"]
        params: list[Any] = [city_id]
        if mode:
            clauses.append("transport_mode = ?")
            params.append(mode)
        if grade:
            clauses.append("reliability_grade = ?")
            params.append(grade.upper())
        if operator:
            clauses.append("LOWER(operator_name) LIKE ?")
            params.append(f"%{operator.lower()}%")
        if direction_id is not None:
            clauses.append("direction_id = ?")
            params.append(direction_id)
        if search:
            like = f"%{search.strip().lower()}%"
            clauses.append("(LOWER(route_short_name) LIKE ? OR LOWER(route_long_name) LIKE ? OR LOWER(operator_name) LIKE ?)")
            params.extend([like, like, like])

        safe_sort = sort_by if sort_by in ALLOWED_ROUTE_SORTS else "reliability_score"
        safe_dir = "DESC" if sort_dir.lower() == "desc" else "ASC"

        rows = self._query(
            f"""
            SELECT *
            FROM {self._catalog}.{self._schema}.mart_route_reliability
            WHERE {" AND ".join(clauses)}
            ORDER BY {safe_sort} {safe_dir} NULLS LAST
            LIMIT {int(limit)}
            """,
            params,
        )
        return {"city_id": city_id, "data_source": self.data_source_meta, "total": len(rows), "items": rows}

    def get_route_detail(self, city_id: str, route_id: str, direction_id: int | None = None) -> dict:
        matches = self._query(
            f"""
            SELECT *
            FROM {self._catalog}.{self._schema}.mart_route_reliability
            WHERE city_id = ? AND route_id = ?
            ORDER BY direction_id ASC
            """,
            [city_id, route_id],
        )
        if not matches:
            raise KeyError(f"Route {route_id} not found in {city_id}")

        avail_dirs = [int(r["direction_id"]) for r in matches]
        target_dir = direction_id if direction_id in avail_dirs else avail_dirs[0]
        summary = next(r for r in matches if int(r["direction_id"]) == target_dir)

        track_rows = self._query(
            f"""
            SELECT wkt
            FROM {self._catalog}.silver.route_tracks
            WHERE city_id = ? AND route_id = ? AND direction_id = ?
            ORDER BY length_m DESC, shape_id ASC
            LIMIT 1
            """,
            [city_id, route_id, target_dir],
        )
        track_coords = parse_wkt_to_latlon(track_rows[0]["wkt"]) if track_rows else []

        stop_profile = self._query(
            f"""
            SELECT *
            FROM {self._catalog}.{self._schema}.mart_route_stop_profile
            WHERE city_id = ? AND route_id = ? AND direction_id = ?
            ORDER BY stop_order ASC
            """,
            [city_id, route_id, target_dir],
        )

        hourly_profile = self._query(
            f"""
            SELECT
                local_hour,
                MIN(time_band) AS time_band,
                SUM(valid_headways_cnt) AS valid_headways_cnt,
                ROUND(AVG(avg_actual_headway_min), 1) AS avg_actual_headway_min,
                ROUND(AVG(avg_scheduled_headway_min), 1) AS avg_scheduled_headway_min,
                ROUND(AVG(awt_min), 2) AS awt_min,
                ROUND(AVG(swt_min), 2) AS swt_min,
                ROUND(AVG(ewt_min), 2) AS ewt_min,
                ROUND(AVG(headway_adherence_pct), 1) AS headway_adherence_pct,
                ROUND(AVG(bunching_rate_pct), 1) AS bunching_rate_pct,
                ROUND(AVG(gap_rate_pct), 1) AS gap_rate_pct
            FROM {self._catalog}.{self._schema}.mart_hourly_performance
            WHERE city_id = ? AND route_id = ? AND direction_id = ?
            GROUP BY local_hour
            ORDER BY local_hour ASC
            """,
            [city_id, route_id, target_dir],
        )

        raw_segs = self._query(
            f"""
            SELECT *
            FROM {self._catalog}.{self._schema}.mart_bottleneck_segments
            WHERE city_id = ? AND route_id = ? AND direction_id = ?
            ORDER BY from_stop_pos ASC
            """,
            [city_id, route_id, target_dir],
        )
        segments = [
            {
                **s,
                "diagnosis": diagnose_bottleneck(
                    s["bottleneck_class"],
                    float(s["median_speed_kmh"]),
                    float(s["travel_time_index"] or 1.0),
                    float(s["buffer_time_index"] or 0.0),
                    s.get("peak_median_speed_kmh"),
                    s.get("offpeak_median_speed_kmh"),
                ),
            }
            for s in raw_segs
        ]

        hist_rows = self._query(
            f"""
            SELECT
                CASE
                    WHEN headway_ratio < 0.5 THEN '<0.5x'
                    WHEN headway_ratio < 0.75 THEN '0.5-0.75x'
                    WHEN headway_ratio <= 1.25 THEN '0.75-1.25x'
                    WHEN headway_ratio <= 1.5 THEN '1.25-1.5x'
                    ELSE '>1.5x'
                END AS bucket,
                COUNT(*) AS cnt
            FROM {self._catalog}.{self._schema}.mart_headways
            WHERE city_id = ? AND route_id = ? AND direction_id = ?
              AND NOT is_service_break AND headway_ratio IS NOT NULL
            GROUP BY 1
            """,
            [city_id, route_id, target_dir],
        )
        counts_map = {r["bucket"]: int(r["cnt"]) for r in hist_rows}
        tot_hist = sum(counts_map.values()) or 1
        bucket_defs = [
            ("<0.5x", "Пачка (<0.5×)", "bunched"),
            ("0.5-0.75x", "Раньше (0.5–0.75×)", "early"),
            ("0.75-1.25x", "В норме (0.75–1.25×)", "on_target"),
            ("1.25-1.5x", "Опоздание (1.25–1.5×)", "late"),
            (">1.5x", "Разрыв (>1.5×)", "gap"),
        ]
        headway_distribution = [
            {
                "bucket": b,
                "label": lbl,
                "status": st,
                "count": counts_map.get(b, 0),
                "share_pct": round(100.0 * counts_map.get(b, 0) / tot_hist, 1),
            }
            for b, lbl, st in bucket_defs
        ]

        return {
            "city_id": city_id,
            "data_source": self.data_source_meta,
            "summary": summary,
            "available_directions": avail_dirs,
            "track_coords": track_coords,
            "stop_profile": stop_profile,
            "hourly_profile": hourly_profile,
            "segments": segments,
            "headway_distribution": headway_distribution,
        }

    def list_bottlenecks(
        self,
        city_id: str,
        mode: str | None = None,
        bottleneck_class: str | None = None,
        min_trips: int = 5,
        search: str | None = None,
        sort_by: str = "severity_score",
        sort_dir: str = "desc",
        limit: int = 120,
    ) -> dict:
        clauses = ["city_id = ?", "trips_cnt >= ?"]
        params: list[Any] = [city_id, int(min_trips)]
        if mode:
            clauses.append("transport_mode = ?")
            params.append(mode)
        if bottleneck_class:
            clauses.append("bottleneck_class = ?")
            params.append(bottleneck_class)
        if search:
            like = f"%{search.strip().lower()}%"
            clauses.append("(LOWER(route_short_name) LIKE ? OR LOWER(from_stop_name) LIKE ? OR LOWER(to_stop_name) LIKE ?)")
            params.extend([like, like, like])

        safe_sort = sort_by if sort_by in ALLOWED_BOTTLENECK_SORTS else "severity_score"
        safe_dir = "DESC" if sort_dir.lower() == "desc" else "ASC"

        raw = self._query(
            f"""
            SELECT *
            FROM {self._catalog}.{self._schema}.mart_bottleneck_segments
            WHERE {" AND ".join(clauses)}
            ORDER BY {safe_sort} {safe_dir} NULLS LAST
            LIMIT {int(limit)}
            """,
            params,
        )
        items = [
            {
                **b,
                "diagnosis": diagnose_bottleneck(
                    b["bottleneck_class"],
                    float(b["median_speed_kmh"]),
                    float(b["travel_time_index"] or 1.0),
                    float(b["buffer_time_index"] or 0.0),
                    b.get("peak_median_speed_kmh"),
                    b.get("offpeak_median_speed_kmh"),
                ),
            }
            for b in raw
        ]
        chronic_cnt = sum(1 for b in items if b["bottleneck_class"] == "chronic_bottleneck")
        erratic_cnt = sum(1 for b in items if b["bottleneck_class"] == "erratic_congestion")
        avg_speed = round(sum(float(b["median_speed_kmh"]) for b in items) / len(items), 1) if items else 0.0
        avg_tti = round(sum(float(b["travel_time_index"] or 1.0) for b in items) / len(items), 2) if items else 1.0
        total_delay_hrs = round(sum(float(b["delay_sec_per_trip"] or 0.0) * int(b["trips_cnt"]) for b in items) / 3600.0, 1)

        return {
            "city_id": city_id,
            "data_source": self.data_source_meta,
            "total": len(items),
            "summary_stats": {
                "chronic_cnt": chronic_cnt,
                "erratic_cnt": erratic_cnt,
                "avg_median_speed_kmh": avg_speed,
                "avg_tti": avg_tti,
                "total_vehicle_delay_hours": total_delay_hrs,
            },
            "items": items,
        }

    def get_location_score(self, city_id: str, lat: float, lon: float, radius_m: int = 500) -> dict:
        lat_delta = (radius_m / 111_000.0) * 1.15
        lon_delta = lat_delta / max(0.2, math.cos(math.radians(lat)))
        candidates = self._query(
            f"""
            SELECT *
            FROM {self._catalog}.{self._schema}.mart_stop_accessibility
            WHERE city_id = ?
              AND stop_lat BETWEEN ? AND ?
              AND stop_lon BETWEEN ? AND ?
            """,
            [city_id, lat - lat_delta, lat + lat_delta, lon - lon_delta, lon + lon_delta],
        )
        result = compute_location_score(lat, lon, radius_m, candidates)
        return {
            "city_id": city_id,
            "lat": round(lat, 6),
            "lon": round(lon, 6),
            "radius_m": radius_m,
            "data_source": self.data_source_meta,
            **result,
        }

    def list_operators(self, city_id: str, sla_target_pct: float = 85.0, mode: str | None = None) -> dict:
        clauses = ["city_id = ?"]
        params: list[Any] = [city_id]
        if mode:
            clauses.append("transport_mode = ?")
            params.append(mode)
        raw = self._query(
            f"""
            SELECT *
            FROM {self._catalog}.{self._schema}.mart_operator_sla
            WHERE {" AND ".join(clauses)}
            ORDER BY regularity_pct DESC NULLS LAST
            """,
            params,
        )
        fail_rows = self._query(
            f"""
            SELECT operator_name, transport_mode, COUNT(DISTINCT route_id) AS failing_cnt
            FROM {self._catalog}.{self._schema}.mart_route_reliability
            WHERE city_id = ? AND COALESCE(headway_adherence_pct, 0.0) < ?
            GROUP BY operator_name, transport_mode
            """,
            [city_id, float(sla_target_pct)],
        )
        fail_map = {(r["operator_name"], r["transport_mode"]): int(r["failing_cnt"]) for r in fail_rows}

        items: list[dict] = []
        for op in raw:
            reg = float(op.get("regularity_pct") or 0.0)
            items.append(
                {
                    "city_id": op["city_id"],
                    "operator_name": op["operator_name"],
                    "transport_mode": op["transport_mode"],
                    "routes_cnt": int(op["routes_cnt"] or 0),
                    "completed_trips_cnt": int(op["completed_trips_cnt"] or 0),
                    "active_vehicles_cnt": int(op["active_vehicles_cnt"] or 0),
                    "valid_headways_cnt": int(op["valid_headways_cnt"] or 0),
                    "regularity_pct": reg,
                    "no_anomaly_rate_pct": float(op.get("no_anomaly_rate_pct") or 0.0),
                    "bunching_rate_pct": float(op.get("bunching_rate_pct") or 0.0),
                    "gap_rate_pct": float(op.get("gap_rate_pct") or 0.0),
                    "awt_min": op.get("awt_min"),
                    "swt_min": op.get("swt_min"),
                    "ewt_min": op.get("ewt_min"),
                    "avg_commercial_speed_kmh": op.get("avg_commercial_speed_kmh"),
                    "avg_reliability_score": op.get("avg_reliability_score"),
                    "routes_failing_sla_cnt": fail_map.get((op["operator_name"], op["transport_mode"]), 0),
                    "sla_gap_pp": round(reg - sla_target_pct, 1),
                    "penalty_risk_tier": compute_sla_risk_tier(reg, sla_target_pct),
                }
            )
        return {
            "city_id": city_id,
            "sla_target_pct": sla_target_pct,
            "data_source": self.data_source_meta,
            "items": items,
        }

    def get_pipeline_health(self) -> dict:
        raw = self._query(f"SELECT * FROM {self._catalog}.{self._schema}.mart_pipeline_health ORDER BY city_id")
        rows: list[dict] = []
        for r in raw:
            cfg = self._cities_cfg.get(r["city_id"], {})
            lag = r.get("feed_lag_minutes")
            status = "healthy" if (lag is not None and float(lag) < 15.0) else ("degraded" if lag is not None and float(lag) < 60.0 else "stale")
            rows.append(
                {
                    "city_id": r["city_id"],
                    "display_name": cfg.get("display_name", r["city_id"].upper()),
                    "timezone": r["timezone"],
                    "last_ingested_ts": str(r["last_ingested_ts"]) if r.get("last_ingested_ts") else None,
                    "feed_lag_minutes": float(lag) if lag is not None else None,
                    "pings_24h": int(r["pings_24h"] or 0),
                    "active_vehicles_1h": int(r["active_vehicles_1h"] or 0),
                    "routes_with_pings_24h": int(r["routes_with_pings_24h"] or 0),
                    "gtfs_routes_cnt": int(r["gtfs_routes_cnt"] or 0),
                    "gtfs_stops_cnt": int(r["gtfs_stops_cnt"] or 0),
                    "route_coverage_pct": float(r["route_coverage_pct"] or 0.0),
                    "total_trips_cnt": int(r["total_trips_cnt"] or 0),
                    "trips_24h": int(r["trips_24h"] or 0),
                    "total_arrivals_cnt": int(r["total_arrivals_cnt"] or 0),
                    "arrivals_24h": int(r["arrivals_24h"] or 0),
                    "valid_headways_cnt": int(r["valid_headways_cnt"] or 0),
                    "schedule_match_rate_pct": float(r["schedule_match_rate_pct"] or 0.0),
                    "exact_calendar_match_pct": float(r["exact_calendar_match_pct"] or 0.0),
                    "status": status,
                }
            )
        return {"data_source": self.data_source_meta, "cities": rows}


def create_repository() -> DemoAnalyticsRepository | TrinoAnalyticsRepository:
    """Создаёт активный репозиторий согласно DATA_SOURCE (`auto` | `trino` | `demo`)."""
    mode = os.environ.get("DATA_SOURCE", "auto").strip().lower()
    if mode == "demo":
        return DemoAnalyticsRepository()

    trino_repo = TrinoAnalyticsRepository(
        host=os.environ.get("TRINO_HOST", "localhost"),
        port=int(os.environ.get("TRINO_PORT", "8081")),
        user=os.environ.get("TRINO_USER", "transit"),
        catalog=os.environ.get("TRINO_CATALOG", "iceberg"),
        schema=os.environ.get("TRINO_SCHEMA", "dwh"),
    )
    if mode == "trino":
        return trino_repo

    ready, reason = trino_repo.is_ready()
    if ready:
        return trino_repo
    return DemoAnalyticsRepository(fallback_reason=reason)
