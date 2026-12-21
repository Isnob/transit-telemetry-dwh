"""Live Trino Lakehouse analytics repository over Apache Iceberg Gold DWH marts."""

from __future__ import annotations

import math
import os
import re
import threading
import time
from collections import OrderedDict
from decimal import Decimal
from typing import Any, Protocol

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
            expired = [k for k, (exp, _) in self.items() if exp <= now]
            for k in expired:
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

from src.api.metrics import (
    compute_location_score,
    compute_reliability_breakdown,
    compute_sla_risk_tier,
    diagnose_bottleneck,
)
from src.config import load_cities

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


class RepositoryUnavailableError(RuntimeError):
    """Поднимается при недоступности Trino или пустом/неинициализированном DWH."""


class AnalyticsRepository(Protocol):
    """Контракт репозитория аналитики (Trino в продакшене, stub в unit-тестах)."""

    @property
    def data_source_meta(self) -> dict[str, Any]: ...

    def list_cities(self) -> list[dict[str, Any]]: ...

    def get_overview(
        self,
        city_id: str,
        mode: str | None = None,
        day_type: str | None = None,
    ) -> dict[str, Any]: ...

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
    ) -> dict[str, Any]: ...

    def get_route_detail(
        self,
        city_id: str,
        route_id: str,
        direction_id: int | None = None,
    ) -> dict[str, Any]: ...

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
    ) -> dict[str, Any]: ...

    def get_location_score(
        self,
        city_id: str,
        lat: float,
        lon: float,
        radius_m: int = 500,
    ) -> dict[str, Any]: ...

    def list_operators(
        self,
        city_id: str,
        sla_target_pct: float = 85.0,
        mode: str | None = None,
    ) -> dict[str, Any]: ...

    def get_pipeline_health(self) -> dict[str, Any]: ...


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


def _normalize_value(value: Any) -> Any:
    """Нормализует типы, возвращаемые trino-python-client (Decimal -> float)."""
    if isinstance(value, Decimal):
        return float(value)
    return value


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
        cache_maxsize: int = 256,
    ) -> None:
        self._host = host
        self._port = port
        self._user = user
        self._catalog = catalog
        self._schema = schema
        self._cache_ttl = cache_ttl_sec
        self._cache: TTLCache[tuple[str, tuple[Any, ...]], list[dict[str, Any]]] = TTLCache(
            maxsize=cache_maxsize,
            ttl=cache_ttl_sec,
        )
        self._cache_lock = threading.RLock()
        self._cities_cfg = load_cities()
        self._meta = {
            "mode": "live_trino",
            "label": f"Live · Trino ({catalog}.{schema})",
            "catalog": catalog,
            "schema_name": schema,
        }

    @property
    def data_source_meta(self) -> dict[str, Any]:
        return dict(self._meta)

    def _require_city(self, city_id: str) -> dict[str, Any]:
        if city_id not in self._cities_cfg:
            raise KeyError(f"Unknown city_id: {city_id}")
        return self._cities_cfg[city_id]

    def _query(self, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
        import requests
        import trino

        cache_key = (sql, tuple(params or ()))
        with self._cache_lock:
            cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        try:
            conn = trino.dbapi.connect(
                host=self._host,
                port=self._port,
                user=self._user,
                catalog=self._catalog,
                schema=self._schema,
                request_timeout=10.0,
            )
            try:
                cur = conn.cursor()
                cur.execute(sql, params or [])
                cols = [desc[0] for desc in (cur.description or [])]
                rows = [
                    {col: _normalize_value(val) for col, val in zip(cols, row, strict=False)}
                    for row in cur.fetchall()
                ]
            finally:
                conn.close()
        except (OSError, trino.exceptions.Error, requests.RequestException) as exc:
            raise RepositoryUnavailableError(
                f"Trino ({self._host}:{self._port}) недоступен или выполняется сборка витрин: {exc}"
            ) from exc

        with self._cache_lock:
            self._cache[cache_key] = rows
        return rows

    def list_cities(self) -> list[dict[str, Any]]:
        city_route_rows = self._query(
            f"""
            SELECT
                city_id,
                array_agg(DISTINCT transport_mode) FILTER (WHERE transport_mode IS NOT NULL) AS modes,
                COUNT(DISTINCT route_id) AS routes_cnt
            FROM {self._catalog}.{self._schema}.mart_route_reliability
            GROUP BY city_id
            """
        )
        stop_rows = self._query(
            f"""
            SELECT city_id, COUNT(*) AS stops_cnt
            FROM {self._catalog}.{self._schema}.mart_stop_accessibility
            GROUP BY city_id
            """
        )
        modes_by_city: dict[str, list[str]] = {}
        routes_by_city: dict[str, int] = {}
        for r in city_route_rows:
            cid = r["city_id"]
            raw_modes = r.get("modes") or []
            modes_by_city[cid] = sorted({str(m) for m in raw_modes if m is not None})
            routes_by_city[cid] = int(r["routes_cnt"] or 0)
        stops_by_city = {r["city_id"]: int(r["stops_cnt"] or 0) for r in stop_rows}

        result: list[dict[str, Any]] = []
        for city_id, cfg in self._cities_cfg.items():
            result.append(
                {
                    "city_id": city_id,
                    "display_name": cfg["display_name"],
                    "country": cfg["country"],
                    "timezone": cfg["timezone"],
                    "center": cfg["center"],
                    "bbox": cfg["bbox"],
                    "modes": modes_by_city.get(city_id, []),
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
    ) -> dict[str, Any]:
        self._require_city(city_id)

        # Hourly pulse (учитывает mode и day_type)
        clauses = ["city_id = ?"]
        params: list[Any] = [city_id]
        if mode:
            clauses.append("transport_mode = ?")
            params.append(mode)
        if day_type:
            clauses.append("day_type = ?")
            params.append(day_type)
        where_sql = " AND ".join(clauses)

        r_clauses = ["city_id = ?"]
        r_params: list[Any] = [city_id]
        if mode:
            r_clauses.append("transport_mode = ?")
            r_params.append(mode)
        r_where_sql = " AND ".join(r_clauses)

        hourly_pulse = self._query(
            f"""
            SELECT
                local_hour,
                MIN(time_band) AS time_band,
                SUM(valid_headways_cnt) AS valid_headways_cnt,
                ROUND(SUM(avg_actual_headway_min * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0), 1) AS avg_actual_headway_min,
                ROUND(SUM(COALESCE(avg_scheduled_headway_min, 0e0) * valid_headways_cnt) / NULLIF(SUM(CASE WHEN avg_scheduled_headway_min IS NOT NULL THEN valid_headways_cnt ELSE 0 END), 0), 1) AS avg_scheduled_headway_min,
                ROUND(SUM(awt_min * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0), 2) AS awt_min,
                ROUND(SUM(COALESCE(swt_min, 0e0) * valid_headways_cnt) / NULLIF(SUM(CASE WHEN swt_min IS NOT NULL THEN valid_headways_cnt ELSE 0 END), 0), 2) AS swt_min,
                ROUND(SUM(COALESCE(ewt_min, 0e0) * valid_headways_cnt) / NULLIF(SUM(CASE WHEN ewt_min IS NOT NULL THEN valid_headways_cnt ELSE 0 END), 0), 2) AS ewt_min,
                ROUND(SUM(COALESCE(headway_adherence_pct, 0e0) * valid_headways_cnt) / NULLIF(SUM(CASE WHEN headway_adherence_pct IS NOT NULL THEN valid_headways_cnt ELSE 0 END), 0), 1) AS headway_adherence_pct,
                ROUND(SUM(bunching_rate_pct * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0), 1) AS bunching_rate_pct,
                ROUND(SUM(gap_rate_pct * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0), 1) AS gap_rate_pct
            FROM {self._catalog}.{self._schema}.mart_hourly_performance
            WHERE {where_sql}
            GROUP BY local_hour
            ORDER BY local_hour ASC
            """,
            params,
        )

        # Хронологическая почасовая шкала по (service_date, local_hour):
        # сначала считаем renewal-theory AWT/SWT/EWT на уровне (route_id, direction_id, service_date, local_hour),
        # чтобы не смешивать дисперсии частых и редких маршрутов, затем взвешенно усредняем по часу.
        hourly_timeline = self._query(
            f"""
            WITH per_route_hour AS (
                SELECT
                    route_id,
                    direction_id,
                    service_date,
                    local_hour,
                    MIN(time_band) AS time_band,
                    COUNT(*) AS valid_headways_cnt,
                    COUNT(scheduled_headway_sec) AS matched_headways_cnt,
                    AVG(CAST(actual_headway_sec AS DOUBLE)) / 60.0 AS avg_actual_headway_min,
                    AVG(CAST(scheduled_headway_sec AS DOUBLE)) / 60.0 AS avg_scheduled_headway_min,
                    (
                        SUM(POWER(CAST(actual_headway_sec AS DOUBLE), 2))
                        / NULLIF(2.0 * SUM(CAST(actual_headway_sec AS DOUBLE)), 0.0)
                    ) / 60.0 AS awt_min,
                    (
                        SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN POWER(CAST(scheduled_headway_sec AS DOUBLE), 2) END)
                        / NULLIF(2.0 * SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN CAST(scheduled_headway_sec AS DOUBLE) END), 0.0)
                    ) / 60.0 AS swt_min,
                    (
                        (
                            SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN POWER(CAST(actual_headway_sec AS DOUBLE), 2) END)
                            / NULLIF(2.0 * SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN CAST(actual_headway_sec AS DOUBLE) END), 0.0)
                        )
                        - (
                            SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN POWER(CAST(scheduled_headway_sec AS DOUBLE), 2) END)
                            / NULLIF(2.0 * SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN CAST(scheduled_headway_sec AS DOUBLE) END), 0.0)
                        )
                    ) / 60.0 AS ewt_min,
                    100e0 * AVG(CASE WHEN is_adherent IS NOT NULL THEN CASE WHEN is_adherent THEN 1e0 ELSE 0e0 END END) AS headway_adherence_pct,
                    100e0 * AVG(CASE WHEN is_bunched THEN 1e0 ELSE 0e0 END) AS bunching_rate_pct,
                    100e0 * AVG(CASE WHEN is_gap THEN 1e0 ELSE 0e0 END) AS gap_rate_pct
                FROM {self._catalog}.{self._schema}.mart_headways
                WHERE NOT is_service_break AND {where_sql}
                GROUP BY route_id, direction_id, service_date, local_hour
            )
            SELECT
                service_date,
                local_hour,
                MIN(time_band) AS time_band,
                SUM(valid_headways_cnt) AS valid_headways_cnt,
                ROUND(SUM(avg_actual_headway_min * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0), 1) AS avg_actual_headway_min,
                ROUND(SUM(COALESCE(avg_scheduled_headway_min, 0e0) * matched_headways_cnt) / NULLIF(SUM(CASE WHEN avg_scheduled_headway_min IS NOT NULL THEN matched_headways_cnt ELSE 0 END), 0), 1) AS avg_scheduled_headway_min,
                ROUND(SUM(awt_min * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0), 2) AS awt_min,
                ROUND(SUM(COALESCE(swt_min, 0e0) * matched_headways_cnt) / NULLIF(SUM(CASE WHEN swt_min IS NOT NULL THEN matched_headways_cnt ELSE 0 END), 0), 2) AS swt_min,
                ROUND(SUM(COALESCE(ewt_min, 0e0) * matched_headways_cnt) / NULLIF(SUM(CASE WHEN ewt_min IS NOT NULL THEN matched_headways_cnt ELSE 0 END), 0), 2) AS ewt_min,
                ROUND(SUM(COALESCE(headway_adherence_pct, 0e0) * matched_headways_cnt) / NULLIF(SUM(CASE WHEN headway_adherence_pct IS NOT NULL THEN matched_headways_cnt ELSE 0 END), 0), 1) AS headway_adherence_pct,
                ROUND(SUM(bunching_rate_pct * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0), 1) AS bunching_rate_pct,
                ROUND(SUM(gap_rate_pct * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0), 1) AS gap_rate_pct
            FROM per_route_hour
            GROUP BY service_date, local_hour
            ORDER BY service_date ASC, local_hour ASC
            """,
            params,
        )

        # Daily trend (взвешенно по наблюдениям / рейсам)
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
                SUM(valid_headways_cnt) AS valid_headways_cnt,
                ROUND(SUM(reliability_score * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0), 1) AS reliability_score,
                ROUND(SUM(COALESCE(ewt_min, 0e0) * valid_headways_cnt) / NULLIF(SUM(CASE WHEN ewt_min IS NOT NULL THEN valid_headways_cnt ELSE 0 END), 0), 2) AS ewt_min,
                ROUND(SUM(COALESCE(headway_adherence_pct, 0e0) * valid_headways_cnt) / NULLIF(SUM(CASE WHEN headway_adherence_pct IS NOT NULL THEN valid_headways_cnt ELSE 0 END), 0), 1) AS headway_adherence_pct,
                ROUND(SUM(bunching_rate_pct * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0), 1) AS bunching_rate_pct,
                ROUND(SUM(gap_rate_pct * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0), 1) AS gap_rate_pct,
                ROUND(SUM(COALESCE(commercial_speed_kmh, 0e0) * completed_trips_cnt) / NULLIF(SUM(CASE WHEN commercial_speed_kmh IS NOT NULL THEN completed_trips_cnt ELSE 0 END), 0), 1) AS commercial_speed_kmh
            FROM {self._catalog}.{self._schema}.mart_city_daily_kpis
            WHERE {" AND ".join(d_clauses)}
            GROUP BY service_date
            ORDER BY service_date ASC
            """,
            d_params,
        )

        # Взвешенные сводные KPI (без обрезки по LIMIT; при day_type=weekday/weekend — строго по срезу)
        def _wavg(items: list[dict[str, Any]], field: str, weight_field: str = "valid_headways_cnt") -> float:
            num = sum(float(x[field]) * int(x[weight_field] or 0) for x in items if x.get(field) is not None)
            den = sum(int(x[weight_field] or 0) for x in items if x.get(field) is not None)
            return num / den if den > 0 else 0.0

        if day_type:
            w_tot = sum(int(h["valid_headways_cnt"] or 0) for h in hourly_pulse)
            trips_tot = sum(int(d["completed_trips_cnt"] or 0) for d in daily_trend)
            awt = round(_wavg(hourly_pulse, "awt_min"), 2)
            swt = round(_wavg(hourly_pulse, "swt_min"), 2)
            ewt = round(_wavg(hourly_pulse, "ewt_min"), 2)
            adh = round(_wavg(hourly_pulse, "headway_adherence_pct"), 1)
            bunch = round(_wavg(hourly_pulse, "bunching_rate_pct"), 1)
            gap = round(_wavg(hourly_pulse, "gap_rate_pct"), 1)
            spd = round(_wavg(daily_trend, "commercial_speed_kmh", "completed_trips_cnt"), 1)
            obs_routes_rows = self._query(
                f"""
                SELECT COUNT(DISTINCT route_id) AS routes_cnt
                FROM {self._catalog}.{self._schema}.mart_hourly_performance
                WHERE {where_sql}
                """,
                params,
            )
            veh_rows = self._query(
                f"""
                SELECT SUM(max_veh) AS veh_cnt
                FROM (
                    SELECT transport_mode, MAX(active_vehicles_cnt) AS max_veh
                    FROM {self._catalog}.{self._schema}.mart_city_daily_kpis
                    WHERE {" AND ".join(d_clauses)}
                    GROUP BY transport_mode
                )
                """,
                d_params,
            )
            obs_routes = int(obs_routes_rows[0]["routes_cnt"] or 0) if obs_routes_rows else 0
            active_veh = int(veh_rows[0]["veh_cnt"] or 0) if veh_rows else 0
        else:
            kpi_rows = self._query(
                f"""
                SELECT
                    COALESCE(SUM(valid_headways_cnt), 0) AS valid_headways_cnt,
                    COALESCE(SUM(completed_trips_cnt), 0) AS completed_trips_cnt,
                    COUNT(DISTINCT route_id) AS observed_routes_cnt,
                    ROUND(SUM(awt_min * valid_headways_cnt) / NULLIF(SUM(CASE WHEN awt_min IS NOT NULL THEN valid_headways_cnt ELSE 0 END), 0), 2) AS awt_min,
                    ROUND(SUM(COALESCE(swt_min, 0e0) * valid_headways_cnt) / NULLIF(SUM(CASE WHEN swt_min IS NOT NULL THEN valid_headways_cnt ELSE 0 END), 0), 2) AS swt_min,
                    ROUND(SUM(COALESCE(ewt_min, 0e0) * valid_headways_cnt) / NULLIF(SUM(CASE WHEN ewt_min IS NOT NULL THEN valid_headways_cnt ELSE 0 END), 0), 2) AS ewt_min,
                    ROUND(SUM(COALESCE(headway_adherence_pct, 0e0) * valid_headways_cnt) / NULLIF(SUM(CASE WHEN headway_adherence_pct IS NOT NULL THEN valid_headways_cnt ELSE 0 END), 0), 1) AS headway_adherence_pct,
                    ROUND(SUM(bunching_rate_pct * valid_headways_cnt) / NULLIF(SUM(CASE WHEN bunching_rate_pct IS NOT NULL THEN valid_headways_cnt ELSE 0 END), 0), 1) AS bunching_rate_pct,
                    ROUND(SUM(gap_rate_pct * valid_headways_cnt) / NULLIF(SUM(CASE WHEN gap_rate_pct IS NOT NULL THEN valid_headways_cnt ELSE 0 END), 0), 1) AS gap_rate_pct,
                    ROUND(SUM(COALESCE(commercial_speed_kmh, 0e0) * completed_trips_cnt) / NULLIF(SUM(CASE WHEN commercial_speed_kmh IS NOT NULL THEN completed_trips_cnt ELSE 0 END), 0), 1) AS commercial_speed_kmh
                FROM {self._catalog}.{self._schema}.mart_route_reliability
                WHERE {r_where_sql}
                """,
                r_params,
            )
            kpi_row = kpi_rows[0] if kpi_rows else {}
            w_tot = int(kpi_row.get("valid_headways_cnt") or 0)
            trips_tot = int(kpi_row.get("completed_trips_cnt") or 0)
            obs_routes = int(kpi_row.get("observed_routes_cnt") or 0)
            awt = float(kpi_row["awt_min"]) if kpi_row.get("awt_min") is not None else 0.0
            swt = float(kpi_row["swt_min"]) if kpi_row.get("swt_min") is not None else 0.0
            ewt = float(kpi_row["ewt_min"]) if kpi_row.get("ewt_min") is not None else 0.0
            adh = float(kpi_row["headway_adherence_pct"]) if kpi_row.get("headway_adherence_pct") is not None else 0.0
            bunch = float(kpi_row["bunching_rate_pct"]) if kpi_row.get("bunching_rate_pct") is not None else 0.0
            gap = float(kpi_row["gap_rate_pct"]) if kpi_row.get("gap_rate_pct") is not None else 0.0
            spd = float(kpi_row["commercial_speed_kmh"]) if kpi_row.get("commercial_speed_kmh") is not None else 0.0
            v_clauses = ["city_id = ?", "NOT is_service_break"]
            v_params: list[Any] = [city_id]
            if mode:
                v_clauses.append("transport_mode = ?")
                v_params.append(mode)
            veh_total_rows = self._query(
                f"""
                SELECT COUNT(DISTINCT vehicle_id) AS veh_cnt
                FROM {self._catalog}.{self._schema}.mart_headways
                WHERE {" AND ".join(v_clauses)}
                """,
                v_params,
            )
            active_veh = int(veh_total_rows[0]["veh_cnt"] or 0) if veh_total_rows else 0

        if w_tot > 0:
            score_info = compute_reliability_breakdown(adh, bunch, gap, ewt, swt)
            rel_score = float(score_info["reliability_score"])
            rel_grade = str(score_info["reliability_grade"])
        else:
            rel_score = 0.0
            rel_grade = "—"

        # Сравнение видов транспорта (взвешенно по наблюдениям / рейсам + точный подсчёт уникальных ТС)
        mode_veh_rows = self._query(
            f"""
            SELECT transport_mode, COUNT(DISTINCT vehicle_id) AS active_vehicles_cnt
            FROM {self._catalog}.{self._schema}.mart_headways
            WHERE city_id = ? AND NOT is_service_break
            GROUP BY transport_mode
            """,
            [city_id],
        )
        mode_veh_map = {r["transport_mode"]: int(r["active_vehicles_cnt"] or 0) for r in mode_veh_rows}
        mode_comparison_raw = self._query(
            f"""
            SELECT
                transport_mode,
                COUNT(DISTINCT route_id) AS routes_cnt,
                SUM(completed_trips_cnt) AS completed_trips_cnt,
                ROUND(SUM(reliability_score * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0), 1) AS reliability_score,
                ROUND(SUM(COALESCE(ewt_min, 0e0) * valid_headways_cnt) / NULLIF(SUM(CASE WHEN ewt_min IS NOT NULL THEN valid_headways_cnt ELSE 0 END), 0), 2) AS ewt_min,
                ROUND(SUM(COALESCE(headway_adherence_pct, 0e0) * valid_headways_cnt) / NULLIF(SUM(CASE WHEN headway_adherence_pct IS NOT NULL THEN valid_headways_cnt ELSE 0 END), 0), 1) AS headway_adherence_pct,
                ROUND(SUM(bunching_rate_pct * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0), 1) AS bunching_rate_pct,
                ROUND(SUM(gap_rate_pct * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0), 1) AS gap_rate_pct,
                ROUND(SUM(COALESCE(commercial_speed_kmh, 0e0) * completed_trips_cnt) / NULLIF(SUM(CASE WHEN commercial_speed_kmh IS NOT NULL THEN completed_trips_cnt ELSE 0 END), 0), 1) AS commercial_speed_kmh
            FROM {self._catalog}.{self._schema}.mart_route_reliability
            WHERE city_id = ?
            GROUP BY transport_mode
            ORDER BY reliability_score DESC
            """,
            [city_id],
        )
        mode_comparison = [
            {**row, "active_vehicles_cnt": mode_veh_map.get(row["transport_mode"], 0)}
            for row in mode_comparison_raw
        ]

        bns = self.list_bottlenecks(city_id, mode=mode, limit=6)["items"]

        worst_rows = self._query(
            f"""
            WITH ranked AS (
                SELECT
                    *,
                    ROW_NUMBER() OVER (
                        PARTITION BY route_id
                        ORDER BY
                            CASE WHEN COALESCE(valid_headways_cnt, 0) >= 15 THEN 0 ELSE 1 END ASC,
                            reliability_score ASC NULLS LAST,
                            COALESCE(ewt_min, 0e0) DESC
                    ) AS _rn
                FROM {self._catalog}.{self._schema}.mart_route_reliability
                WHERE {r_where_sql}
            )
            SELECT *
            FROM ranked
            WHERE _rn = 1
            ORDER BY
                CASE WHEN COALESCE(valid_headways_cnt, 0) >= 15 THEN 0 ELSE 1 END ASC,
                reliability_score ASC NULLS LAST,
                COALESCE(ewt_min, 0e0) DESC
            LIMIT 6
            """,
            r_params,
        )
        best_rows = self._query(
            f"""
            WITH ranked AS (
                SELECT
                    *,
                    ROW_NUMBER() OVER (
                        PARTITION BY route_id
                        ORDER BY
                            CASE WHEN COALESCE(valid_headways_cnt, 0) >= 15 THEN 0 ELSE 1 END ASC,
                            reliability_score DESC NULLS LAST,
                            COALESCE(ewt_min, 0e0) ASC
                    ) AS _rn
                FROM {self._catalog}.{self._schema}.mart_route_reliability
                WHERE {r_where_sql}
            )
            SELECT *
            FROM ranked
            WHERE _rn = 1
            ORDER BY
                CASE WHEN COALESCE(valid_headways_cnt, 0) >= 15 THEN 0 ELSE 1 END ASC,
                reliability_score DESC NULLS LAST,
                COALESCE(ewt_min, 0e0) ASC
            LIMIT 6
            """,
            r_params,
        )
        worst = [{k: v for k, v in r.items() if k != "_rn"} for r in worst_rows]
        best = [{k: v for k, v in r.items() if k != "_rn"} for r in best_rows]

        return {
            "city_id": city_id,
            "data_source": self.data_source_meta,
            "kpis": {
                "reliability_score": rel_score,
                "reliability_grade": rel_grade,
                "awt_min": awt,
                "swt_min": swt,
                "ewt_min": ewt,
                "headway_adherence_pct": adh,
                "bunching_rate_pct": bunch,
                "gap_rate_pct": gap,
                "commercial_speed_kmh": spd,
                "completed_trips_cnt": trips_tot,
                "active_vehicles_cnt": active_veh,
                "observed_routes_cnt": obs_routes,
                "valid_headways_cnt": w_tot,
            },
            "hourly_pulse": hourly_pulse,
            "hourly_timeline": hourly_timeline,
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
    ) -> dict[str, Any]:
        self._require_city(city_id)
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
            SELECT *, COUNT(*) OVER () AS _total_cnt
            FROM {self._catalog}.{self._schema}.mart_route_reliability
            WHERE {" AND ".join(clauses)}
            ORDER BY {safe_sort} {safe_dir} NULLS LAST
            LIMIT {int(limit)}
            """,
            params,
        )
        total = int(rows[0]["_total_cnt"]) if rows else 0
        clean_rows = [{k: v for k, v in r.items() if k != "_total_cnt"} for r in rows]
        return {"city_id": city_id, "data_source": self.data_source_meta, "total": total, "items": clean_rows}

    def get_route_detail(
        self,
        city_id: str,
        route_id: str,
        direction_id: int | None = None,
    ) -> dict[str, Any]:
        self._require_city(city_id)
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
            FROM {self._catalog}.{self._schema}.route_tracks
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
                ROUND(SUM(avg_actual_headway_min * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0), 1) AS avg_actual_headway_min,
                ROUND(SUM(COALESCE(avg_scheduled_headway_min, 0e0) * valid_headways_cnt) / NULLIF(SUM(CASE WHEN avg_scheduled_headway_min IS NOT NULL THEN valid_headways_cnt ELSE 0 END), 0), 1) AS avg_scheduled_headway_min,
                ROUND(SUM(awt_min * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0), 2) AS awt_min,
                ROUND(SUM(COALESCE(swt_min, 0e0) * valid_headways_cnt) / NULLIF(SUM(CASE WHEN swt_min IS NOT NULL THEN valid_headways_cnt ELSE 0 END), 0), 2) AS swt_min,
                ROUND(SUM(COALESCE(ewt_min, 0e0) * valid_headways_cnt) / NULLIF(SUM(CASE WHEN ewt_min IS NOT NULL THEN valid_headways_cnt ELSE 0 END), 0), 2) AS ewt_min,
                ROUND(SUM(COALESCE(headway_adherence_pct, 0e0) * valid_headways_cnt) / NULLIF(SUM(CASE WHEN headway_adherence_pct IS NOT NULL THEN valid_headways_cnt ELSE 0 END), 0), 1) AS headway_adherence_pct,
                ROUND(SUM(bunching_rate_pct * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0), 1) AS bunching_rate_pct,
                ROUND(SUM(gap_rate_pct * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0), 1) AS gap_rate_pct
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
    ) -> dict[str, Any]:
        self._require_city(city_id)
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
        where_sql = " AND ".join(clauses)

        stats_rows = self._query(
            f"""
            SELECT
                COUNT(*) AS total_cnt,
                COUNT_IF(bottleneck_class = 'chronic_bottleneck') AS chronic_cnt,
                COUNT_IF(bottleneck_class = 'erratic_congestion') AS erratic_cnt,
                ROUND(AVG(CAST(median_speed_kmh AS DOUBLE)), 1) AS avg_median_speed_kmh,
                ROUND(AVG(COALESCE(CAST(travel_time_index AS DOUBLE), 1.0)), 2) AS avg_tti,
                ROUND(SUM(COALESCE(CAST(delay_sec_per_trip AS DOUBLE), 0.0) * CAST(trips_cnt AS DOUBLE)) / 3600.0, 1) AS total_vehicle_delay_hours
            FROM {self._catalog}.{self._schema}.mart_bottleneck_segments
            WHERE {where_sql}
            """,
            params,
        )
        stats_row = stats_rows[0] if stats_rows else {}
        total = int(stats_row.get("total_cnt") or 0)

        raw = self._query(
            f"""
            SELECT *
            FROM {self._catalog}.{self._schema}.mart_bottleneck_segments
            WHERE {where_sql}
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

        return {
            "city_id": city_id,
            "data_source": self.data_source_meta,
            "total": total,
            "summary_stats": {
                "chronic_cnt": int(stats_row.get("chronic_cnt") or 0),
                "erratic_cnt": int(stats_row.get("erratic_cnt") or 0),
                "avg_median_speed_kmh": float(stats_row["avg_median_speed_kmh"]) if stats_row.get("avg_median_speed_kmh") is not None else 0.0,
                "avg_tti": float(stats_row["avg_tti"]) if stats_row.get("avg_tti") is not None else 1.0,
                "total_vehicle_delay_hours": float(stats_row["total_vehicle_delay_hours"]) if stats_row.get("total_vehicle_delay_hours") is not None else 0.0,
            },
            "items": items,
        }

    def get_location_score(
        self,
        city_id: str,
        lat: float,
        lon: float,
        radius_m: int = 500,
    ) -> dict[str, Any]:
        self._require_city(city_id)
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

    def list_operators(
        self,
        city_id: str,
        sla_target_pct: float = 85.0,
        mode: str | None = None,
    ) -> dict[str, Any]:
        self._require_city(city_id)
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
            WHERE city_id = ? AND COALESCE(headway_adherence_pct, 0e0) < ?
            GROUP BY operator_name, transport_mode
            """,
            [city_id, float(sla_target_pct)],
        )
        fail_map = {(r["operator_name"], r["transport_mode"]): int(r["failing_cnt"]) for r in fail_rows}

        items: list[dict[str, Any]] = []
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

    def get_pipeline_health(self) -> dict[str, Any]:
        raw = self._query(f"SELECT * FROM {self._catalog}.{self._schema}.mart_pipeline_health ORDER BY city_id")
        rows: list[dict[str, Any]] = []
        for r in raw:
            cfg = self._cities_cfg.get(r["city_id"], {})
            lag = r.get("feed_lag_minutes")
            status = (
                "healthy"
                if (lag is not None and float(lag) < 15.0)
                else ("degraded" if lag is not None and float(lag) < 60.0 else "stale")
            )
            rows.append(
                {
                    "city_id": r["city_id"],
                    "display_name": cfg.get("display_name", r["city_id"].upper()),
                    "timezone": r["timezone"],
                    "last_ingested_ts": str(r["last_ingested_ts"]) if r.get("last_ingested_ts") else None,
                    "feed_lag_minutes": float(lag) if lag is not None else None,
                    "total_pings_cnt": int(r.get("total_pings_cnt") or 0),
                    "pings_24h": int(r["pings_24h"] or 0),
                    "active_vehicles_1h": int(r["active_vehicles_1h"] or 0),
                    "routes_observed_total": int(r.get("routes_observed_total") or 0),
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


def create_repository() -> TrinoAnalyticsRepository:
    """Создаёт репозиторий поверх живого Trino / Apache Iceberg DWH."""
    return TrinoAnalyticsRepository(
        host=os.environ.get("TRINO_HOST", "localhost"),
        port=int(os.environ.get("TRINO_PORT", "8081")),
        user=os.environ.get("TRINO_USER", "transit"),
        catalog=os.environ.get("TRINO_CATALOG", "iceberg"),
        schema=os.environ.get("TRINO_SCHEMA", "dwh"),
    )
