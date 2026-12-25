"""Pure formatting, SQL-fragment, and stop/route aggregation helpers for TransitPulse API."""

from __future__ import annotations

import re
import time
from collections import OrderedDict, defaultdict
from decimal import Decimal
from typing import Any

from src.api.metrics import clamp, diagnose_bottleneck, natural_route_key

try:
    from cachetools import TTLCache
except ImportError:  # pragma: no cover — fallback when cachetools is absent locally

    class TTLCache(OrderedDict):  # type: ignore[no-redef]
        """Minimal bounded TTL cache fallback matching cachetools.TTLCache."""

        def __init__(self, maxsize: int, ttl: float) -> None:
            super().__init__()
            self._maxsize = maxsize
            self._ttl = ttl

        def _expire(self) -> None:
            now = time.monotonic()
            for k in [k for k, (exp, _) in self.items() if exp <= now]:
                super().__delitem__(k)

        def get(self, key: Any, default: Any = None) -> Any:
            self._expire()
            item = super().get(key)
            return default if item is None else item[1]

        def __setitem__(self, key: Any, value: Any) -> None:
            self._expire()
            if key in self:
                super().__delitem__(key)
            elif len(self) >= self._maxsize:
                self.popitem(last=False)
            super().__setitem__(key, (time.monotonic() + self._ttl, value))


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
ALLOWED_STOP_SORTS = {
    "actual_departures_per_hour_peak",
    "actual_departures_per_hour_day",
    "actual_departures_per_hour_avg",
    "routes_cnt",
    "directions_cnt",
    "stop_ewt_min",
    "stop_adherence_pct",
    "valid_headways_cnt",
    "stop_name",
}

_WKT_LINESTRING_RE = re.compile(r"LINESTRING\s*\((.+)\)", re.IGNORECASE)


def split_csv(val: Any, *, natural_routes: bool = False) -> list[str]:
    items = [p.strip() for p in str(val or "").split(",") if p.strip()]
    return sorted(set(items), key=natural_route_key) if natural_routes else items


def sql_wavg(col: str, weight_col: str, digits: int) -> str:
    """Генерирует безопасное Trino SQL-выражение взвешенного среднего с отсечкой NULL."""
    return (
        f"ROUND(SUM(COALESCE({col}, 0e0) * ({weight_col})) "
        f"/ NULLIF(SUM(CASE WHEN {col} IS NOT NULL THEN ({weight_col}) ELSE 0 END), 0), {digits})"
    )


def sql_page(limit: int, offset: int = 0) -> str:
    """Генерирует корректную пагинацию ANSI SQL для Trino (OFFSET обязан идти перед LIMIT)."""
    return f"OFFSET {int(offset)} LIMIT {int(limit)}" if offset > 0 else f"LIMIT {int(limit)}"


def sql_renewal_wait(col: str, *, condition: str | None = None, in_minutes: bool = True) -> str:
    """Trino SQL выражение времени ожидания по теории восстановления: Σh² / (2·Σh)."""
    val = f"CAST({col} AS DOUBLE)"
    sq = f"CASE WHEN {condition} THEN POWER({val}, 2) END" if condition else f"POWER({val}, 2)"
    lin = f"CASE WHEN {condition} THEN {val} END" if condition else val
    expr = f"(SUM({sq}) / NULLIF(2.0 * SUM({lin}), 0.0))"
    return f"({expr} / 60.0)" if in_minutes else expr


def sql_ewt(*, in_minutes: bool = True) -> str:
    """Trino SQL выражение Excess Wait Time (AWT_matched − SWT) строго на сопоставленной выборке."""
    cond = "scheduled_headway_sec IS NOT NULL"
    awt_m = sql_renewal_wait("actual_headway_sec", condition=cond, in_minutes=False)
    swt = sql_renewal_wait("scheduled_headway_sec", condition=cond, in_minutes=False)
    return f"(({awt_m} - {swt}) / 60.0)" if in_minutes else f"({awt_m} - {swt})"


def sql_merge_csv(col_a: str, col_b: str) -> str:
    """Trino SQL объединение двух CSV-списков (без пустых строк и дублей)."""
    return (
        f"ARRAY_JOIN(ARRAY_SORT(FILTER(ARRAY_DISTINCT("
        f"CONCAT(SPLIT(COALESCE({col_a}, ''), ','), SPLIT(COALESCE({col_b}, ''), ','))"
        f"), x -> x <> '')), ',')"
    )


def hourly_pulse_select_sql() -> str:
    """Общая проекция агрегации почасового профиля из mart_hourly_performance."""
    mw = "COALESCE(matched_headways_cnt, valid_headways_cnt)"
    return f"""
        local_hour,
        MIN(time_band) AS time_band,
        SUM(valid_headways_cnt) AS valid_headways_cnt,
        SUM({mw}) AS matched_headways_cnt,
        {sql_wavg("avg_actual_headway_min", "valid_headways_cnt", 1)} AS avg_actual_headway_min,
        {sql_wavg("avg_scheduled_headway_min", mw, 1)} AS avg_scheduled_headway_min,
        {sql_wavg("awt_min", "valid_headways_cnt", 2)} AS awt_min,
        {sql_wavg("swt_min", mw, 2)} AS swt_min,
        {sql_wavg("ewt_min", mw, 2)} AS ewt_min,
        {sql_wavg("headway_adherence_pct", mw, 1)} AS headway_adherence_pct,
        {sql_wavg("bunching_rate_pct", "valid_headways_cnt", 1)} AS bunching_rate_pct,
        {sql_wavg("gap_rate_pct", "valid_headways_cnt", 1)} AS gap_rate_pct
    """


def parse_wkt_to_latlon(wkt_str: str | None, max_pts: int = 400) -> list[list[float]]:
    """Преобразует WKT LineString (lon lat, ...) в список [[lat, lon], ...] для Leaflet."""
    if not wkt_str:
        return []
    match = _WKT_LINESTRING_RE.search(wkt_str.strip())
    if not match:
        return []
    coords: list[list[float]] = []
    for pair in match.group(1).split(","):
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


def normalize_value(value: Any) -> Any:
    """Нормализует типы, возвращаемые trino-python-client (Decimal -> float)."""
    return float(value) if isinstance(value, Decimal) else value


def headway_to_veh_per_hour(hw_sec: Any, valid_cnt: int, *, is_actual: bool) -> float:
    """Переводит средний интервал (сек) в интенсивность (ТС/ч), синхронно с mart_stop_accessibility.sql."""
    if hw_sec is None or float(hw_sec) <= 0:
        return 0.0
    if is_actual and valid_cnt < 2:
        return 0.0
    floor_sec = (120.0 if valid_cnt >= 5 else 180.0) if is_actual else 120.0
    return round(3600.0 / max(floor_sec, float(hw_sec)), 2)


def empty_route_summary(r: dict[str, Any]) -> dict[str, Any]:
    """Строит паспорт маршрута из справочника route_catalog при отсутствии накопленных GPS-интервалов."""
    return {
        "city_id": r["city_id"],
        "route_id": r["route_id"],
        "direction_id": int(r["direction_id"]),
        "route_short_name": r["route_short_name"],
        "route_long_name": r["route_long_name"],
        "transport_mode": r["transport_mode"],
        "operator_name": r["operator_name"],
        "is_circular": bool(r.get("is_circular")),
        "is_night": bool(r.get("is_night")),
        "route_color": r.get("route_color"),
        "track_length_km": r.get("track_length_km"),
        "stops_cnt": int(r.get("stops_cnt") or 0),
        "origin_stop_name": r.get("origin_stop_name"),
        "destination_stop_name": r.get("destination_stop_name"),
        "completed_trips_cnt": 0,
        "active_vehicles_cnt": 0,
        "valid_headways_cnt": 0,
        "avg_actual_headway_min": None,
        "median_actual_headway_min": None,
        "p90_actual_headway_min": None,
        "avg_scheduled_headway_min": None,
        "headway_cv": None,
        "awt_min": None,
        "swt_min": None,
        "ewt_min": None,
        "headway_adherence_pct": None,
        "bunching_rate_pct": 0.0,
        "gap_rate_pct": 0.0,
        "schedule_match_pct": 0.0,
        "median_trip_duration_min": None,
        "p90_trip_duration_min": None,
        "commercial_speed_kmh": None,
        "score_adherence_component": 0.0,
        "score_bunching_component": 0.0,
        "score_gap_component": 0.0,
        "score_ewt_component": 0.0,
        "reliability_score": 0.0,
        "reliability_grade": "—",
        "confidence_level": "low",
    }


def attach_bottleneck_diagnosis(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Добавляет человекочитаемое диагностическое правило к строкам mart_bottleneck_segments."""
    return [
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
        for b in rows
    ]


def format_stop_summary_row(r: dict[str, Any], city_id: str) -> dict[str, Any]:
    """Нормализует сводную карточку остановки для /stops и /stops/{stop_id}."""
    act_peak = float(r.get("actual_departures_per_hour_peak") or 0.0)
    sched_peak = float(r.get("scheduled_departures_per_hour_peak") or 0.0)
    act_day = float(r.get("actual_departures_per_hour_day") or 0.0)
    sched_day = float(r.get("scheduled_departures_per_hour_day") or 0.0)
    act_avg = float(r.get("actual_departures_per_hour_avg") or act_day or act_peak)
    sched_avg = float(r.get("scheduled_departures_per_hour_avg") or sched_day or sched_peak)
    routes = split_csv(r.get("routes_csv"), natural_routes=True)
    modes = split_csv(r.get("modes_csv"))
    valid_hw = int(r.get("valid_headways_cnt") or 0)
    routes_cnt = max(int(r.get("routes_cnt") or 0), len(routes))
    directions_cnt = max(int(r.get("directions_cnt") or 0), routes_cnt)
    delivery = (
        round(clamp(100.0 * act_peak / sched_peak, 0.0, 150.0), 1)
        if sched_peak > 0 and (valid_hw > 0 or act_peak > 0)
        else None
    )
    return {
        "city_id": city_id,
        "stop_id": str(r["stop_id"]),
        "stop_code": str(r["stop_code"]) if r.get("stop_code") else None,
        "stop_name": str(r["stop_name"]),
        "stop_lat": float(r["stop_lat"]),
        "stop_lon": float(r["stop_lon"]),
        "wheelchair_boarding": int(r["wheelchair_boarding"]) if r.get("wheelchair_boarding") is not None else None,
        "routes_cnt": routes_cnt,
        "directions_cnt": directions_cnt,
        "modes": modes,
        "routes": routes,
        "valid_headways_cnt": valid_hw,
        "total_arrivals_cnt": int(r.get("total_arrivals_cnt") or 0),
        "observed_days_cnt": int(r.get("observed_days_cnt") or 0),
        "actual_departures_per_hour_peak": round(act_peak, 1),
        "scheduled_departures_per_hour_peak": round(sched_peak, 1),
        "actual_departures_per_hour_day": round(act_day, 1),
        "scheduled_departures_per_hour_day": round(sched_day, 1),
        "actual_departures_per_hour_avg": round(act_avg, 1),
        "scheduled_departures_per_hour_avg": round(sched_avg, 1),
        "supply_delivery_pct": delivery,
        "stop_awt_min": r.get("stop_awt_min"),
        "stop_swt_min": r.get("stop_swt_min"),
        "stop_ewt_min": r.get("stop_ewt_min"),
        "stop_adherence_pct": r.get("stop_adherence_pct"),
        "stop_bunching_rate_pct": r.get("stop_bunching_rate_pct"),
        "stop_gap_rate_pct": r.get("stop_gap_rate_pct"),
    }


def aggregate_stop_corridors_and_modes(
    directions: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Группирует маршруты остановки по направлениям (конечным пунктам) и по видам транспорта."""
    corridor_acc: dict[str, dict[str, Any]] = {}
    mode_acc: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"routes": set(), "dirs": 0, "act_peak": 0.0, "sched_peak": 0.0, "act_avg": 0.0}
    )

    for d in directions:
        dest = d.get("destination_stop_name")
        if d.get("is_circular") and dest:
            dest_label = f"↻ {dest} (кольцо)"
        elif dest:
            dest_label = f"→ {dest}"
        else:
            dest_label = "Туда" if d["direction_id"] == 0 else "Обратно"

        c = corridor_acc.setdefault(
            dest_label,
            {"route_ids": set(), "routes": set(), "modes": set(), "dirs": 0, "act_peak": 0.0, "sched_peak": 0.0, "act_avg": 0.0},
        )
        c["route_ids"].add(d["route_id"])
        c["routes"].add(d["route_short_name"])
        c["modes"].add(d["transport_mode"])
        c["dirs"] += 1
        c["act_peak"] += d["actual_vehicles_per_hour_peak"]
        c["sched_peak"] += d["scheduled_vehicles_per_hour_peak"]
        c["act_avg"] += d["actual_vehicles_per_hour_avg"]

        m = mode_acc[d["transport_mode"]]
        m["routes"].add(d["route_id"])
        m["dirs"] += 1
        m["act_peak"] += d["actual_vehicles_per_hour_peak"]
        m["sched_peak"] += d["scheduled_vehicles_per_hour_peak"]
        m["act_avg"] += d["actual_vehicles_per_hour_avg"]

    corridors: list[dict[str, Any]] = []
    for lbl, info in sorted(corridor_acc.items(), key=lambda kv: (-kv[1]["act_peak"], -kv[1]["sched_peak"], kv[0])):
        eff_rate = info["act_peak"] if info["act_peak"] > 0 else info["sched_peak"]
        corridors.append(
            {
                "destination_label": lbl,
                "routes_cnt": len(info["route_ids"]),
                "directions_cnt": info["dirs"],
                "routes": sorted(info["routes"], key=natural_route_key),
                "modes": sorted(info["modes"]),
                "actual_vehicles_per_hour_peak": round(info["act_peak"], 1),
                "scheduled_vehicles_per_hour_peak": round(info["sched_peak"], 1),
                "actual_vehicles_per_hour_avg": round(info["act_avg"], 1),
                "combined_headway_min": round(60.0 / eff_rate, 1) if eff_rate > 0 else None,
            }
        )

    mode_breakdown = [
        {
            "transport_mode": m_key,
            "routes_cnt": len(info["routes"]),
            "directions_cnt": info["dirs"],
            "actual_vehicles_per_hour_peak": round(info["act_peak"], 1),
            "scheduled_vehicles_per_hour_peak": round(info["sched_peak"], 1),
            "actual_vehicles_per_hour_avg": round(info["act_avg"], 1),
        }
        for m_key, info in sorted(mode_acc.items(), key=lambda kv: (-kv[1]["act_peak"], -kv[1]["sched_peak"], kv[0]))
    ]
    return corridors, mode_breakdown


def merge_stop_meta_with_directions(
    stop_meta: dict[str, Any],
    directions: list[dict[str, Any]],
) -> dict[str, Any]:
    """Синхронизирует заголовок остановки с полным перечнем маршрутов/направлений (включая ненаблюдавшиеся в GPS)."""
    merged = dict(stop_meta)
    if not directions:
        return merged

    dir_route_ids = {d["route_id"] for d in directions}
    existing_modes = set(split_csv(merged.get("modes_csv")))
    existing_routes = set(split_csv(merged.get("routes_csv")))
    merged["routes_cnt"] = max(int(merged.get("routes_cnt") or 0), len(dir_route_ids))
    merged["directions_cnt"] = max(int(merged.get("directions_cnt") or 0), len(directions))
    merged["modes_csv"] = ",".join(sorted(existing_modes | {d["transport_mode"] for d in directions}))
    merged["routes_csv"] = ",".join(
        sorted(existing_routes | {d["route_short_name"] for d in directions}, key=natural_route_key)
    )

    if not int(merged.get("valid_headways_cnt") or 0):
        merged["scheduled_departures_per_hour_peak"] = round(
            sum(d["scheduled_vehicles_per_hour_peak"] for d in directions), 2
        )
        merged["scheduled_departures_per_hour_day"] = round(
            sum(d["scheduled_vehicles_per_hour_day"] for d in directions), 2
        )
        merged["scheduled_departures_per_hour_avg"] = round(
            sum(d["scheduled_vehicles_per_hour_avg"] for d in directions), 2
        )
    return merged


def build_24h_stop_hourly_profile(
    arr_rows: list[dict[str, Any]],
    wait_rows: list[dict[str, Any]],
    city_hour_days: dict[int, int] | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Формирует полный 24-часовой профиль прибытий и ожидания на остановке [00:00..23:00]."""
    arr_by_hour = {int(r["local_hour"]): r for r in arr_rows}
    wait_by_hour = {int(r["local_hour"]): r for r in wait_rows}
    stop_observed_days = max((int(r.get("stop_observed_days_cnt") or 0) for r in arr_rows), default=0)

    profile: list[dict[str, Any]] = []
    for hr in range(24):
        ar = arr_by_hour.get(hr, {})
        wr = wait_by_hour.get(hr, {})
        total_arr = int(ar.get("total_arrivals_cnt") or 0)
        obs_days = int(ar.get("observed_days_cnt") or 0)
        if ar.get("avg_arrivals_cnt") is not None:
            avg_arr = round(float(ar["avg_arrivals_cnt"]), 2)
        elif total_arr > 0:
            denom = max(1, (city_hour_days or {}).get(hr, 0), obs_days)
            avg_arr = round(total_arr / denom, 2)
        else:
            avg_arr = 0.0
        profile.append(
            {
                "local_hour": hr,
                "avg_arrivals_cnt": avg_arr,
                "total_arrivals_cnt": total_arr,
                "observed_days_cnt": obs_days,
                "awt_min": wr.get("awt_min"),
                "swt_min": wr.get("swt_min"),
                "ewt_min": wr.get("ewt_min"),
                "bunching_rate_pct": wr.get("bunching_rate_pct"),
            }
        )
    return profile, stop_observed_days
