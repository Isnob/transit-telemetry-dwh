"""Live Trino Lakehouse analytics repository over Apache Iceberg Gold DWH marts."""

from __future__ import annotations

import math
import os
import threading
from typing import Any, Protocol

from src.api.helpers import (
    ALLOWED_BOTTLENECK_SORTS,
    ALLOWED_ROUTE_SORTS,
    ALLOWED_STOP_SORTS,
    TTLCache,
    aggregate_stop_corridors_and_modes,
    attach_bottleneck_diagnosis,
    build_24h_stop_hourly_profile,
    empty_route_summary,
    format_stop_summary_row,
    headway_to_veh_per_hour,
    hourly_pulse_select_sql,
    natural_route_key,
    normalize_value,
    parse_wkt_to_latlon,
    split_csv,
    sql_page,
    sql_wavg,
)
from src.api.metrics import (
    compute_location_score,
    compute_reliability_breakdown,
    compute_sla_risk_tier,
)
from src.config import load_cities
from src.utils import haversine_m

# Backward-compatible re-export for tests
_normalize_value = normalize_value

__all__ = [
    "AnalyticsRepository",
    "RepositoryUnavailableError",
    "TrinoAnalyticsRepository",
    "_normalize_value",
    "create_repository",
    "parse_wkt_to_latlon",
]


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
        include_unobserved: bool = False,
        sort_by: str = "reliability_score",
        sort_dir: str = "asc",
        limit: int = 300,
        offset: int = 0,
    ) -> dict[str, Any]: ...

    def get_route_detail(
        self,
        city_id: str,
        route_id: str,
        direction_id: int | None = None,
    ) -> dict[str, Any]: ...

    def list_stops(
        self,
        city_id: str,
        mode: str | None = None,
        search: str | None = None,
        include_unobserved: bool = False,
        sort_by: str = "actual_departures_per_hour_peak",
        sort_dir: str = "desc",
        limit: int = 200,
        offset: int = 0,
    ) -> dict[str, Any]: ...

    def get_stop_detail(
        self,
        city_id: str,
        stop_id: str,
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

    def _dwh(self, table: str) -> str:
        return f"{self._catalog}.{self._schema}.{table}"

    def _require_city(self, city_id: str) -> dict[str, Any]:
        if city_id not in self._cities_cfg:
            raise KeyError(f"Unknown city_id: {city_id}")
        return self._cities_cfg[city_id]

    @staticmethod
    def _build_filters(
        city_id: str,
        *,
        mode: str | None = None,
        day_type: str | None = None,
        prefix: str = "",
    ) -> tuple[str, list[Any]]:
        p = f"{prefix}." if prefix else ""
        clauses = [f"{p}city_id = ?"]
        params: list[Any] = [city_id]
        if mode:
            clauses.append(f"{p}transport_mode = ?")
            params.append(mode)
        if day_type:
            clauses.append(f"{p}day_type = ?")
            params.append(day_type)
        return " AND ".join(clauses), params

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
                request_timeout=15.0,
            )
            try:
                cur = conn.cursor()
                cur.execute(sql, params or [])
                cols = [desc[0] for desc in (cur.description or [])]
                rows = [
                    {col: normalize_value(val) for col, val in zip(cols, row, strict=False)}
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
            FROM {self._dwh("mart_route_reliability")}
            GROUP BY city_id
            """
        )
        stop_rows = self._query(
            f"""
            SELECT city_id, COUNT(*) AS stops_cnt
            FROM {self._dwh("mart_stop_accessibility")}
            GROUP BY city_id
            """
        )
        modes_by_city: dict[str, list[str]] = {}
        routes_by_city: dict[str, int] = {}
        for r in city_route_rows:
            cid = r["city_id"]
            modes_by_city[cid] = sorted({str(m) for m in (r.get("modes") or []) if m is not None})
            routes_by_city[cid] = int(r["routes_cnt"] or 0)
        stops_by_city = {r["city_id"]: int(r["stops_cnt"] or 0) for r in stop_rows}

        return [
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
            for city_id, cfg in self._cities_cfg.items()
        ]

    def get_overview(
        self,
        city_id: str,
        mode: str | None = None,
        day_type: str | None = None,
    ) -> dict[str, Any]:
        self._require_city(city_id)
        where_sql, params = self._build_filters(city_id, mode=mode, day_type=day_type)
        r_where_sql, r_params = self._build_filters(city_id, mode=mode)
        mw = "COALESCE(matched_headways_cnt, valid_headways_cnt)"

        hourly_pulse = self._query(
            f"""
            SELECT {hourly_pulse_select_sql()}
            FROM {self._dwh("mart_hourly_performance")}
            WHERE {where_sql}
            GROUP BY local_hour
            ORDER BY local_hour ASC
            """,
            params,
        )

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
                FROM {self._dwh("mart_headways")}
                WHERE NOT is_service_break AND {where_sql}
                GROUP BY route_id, direction_id, service_date, local_hour
            )
            SELECT
                service_date,
                local_hour,
                MIN(time_band) AS time_band,
                SUM(valid_headways_cnt) AS valid_headways_cnt,
                {sql_wavg("avg_actual_headway_min", "valid_headways_cnt", 1)} AS avg_actual_headway_min,
                {sql_wavg("avg_scheduled_headway_min", "matched_headways_cnt", 1)} AS avg_scheduled_headway_min,
                {sql_wavg("awt_min", "valid_headways_cnt", 2)} AS awt_min,
                {sql_wavg("swt_min", "matched_headways_cnt", 2)} AS swt_min,
                {sql_wavg("ewt_min", "matched_headways_cnt", 2)} AS ewt_min,
                {sql_wavg("headway_adherence_pct", "matched_headways_cnt", 1)} AS headway_adherence_pct,
                {sql_wavg("bunching_rate_pct", "valid_headways_cnt", 1)} AS bunching_rate_pct,
                {sql_wavg("gap_rate_pct", "valid_headways_cnt", 1)} AS gap_rate_pct
            FROM per_route_hour
            GROUP BY service_date, local_hour
            ORDER BY service_date ASC, local_hour ASC
            """,
            params,
        )

        daily_trend = self._query(
            f"""
            SELECT
                service_date,
                MIN(day_type) AS day_type,
                SUM(completed_trips_cnt) AS completed_trips_cnt,
                SUM(valid_headways_cnt) AS valid_headways_cnt,
                {sql_wavg("reliability_score", "valid_headways_cnt", 1)} AS reliability_score,
                {sql_wavg("ewt_min", mw, 2)} AS ewt_min,
                {sql_wavg("headway_adherence_pct", mw, 1)} AS headway_adherence_pct,
                {sql_wavg("bunching_rate_pct", "valid_headways_cnt", 1)} AS bunching_rate_pct,
                {sql_wavg("gap_rate_pct", "valid_headways_cnt", 1)} AS gap_rate_pct,
                {sql_wavg("commercial_speed_kmh", "completed_trips_cnt", 1)} AS commercial_speed_kmh
            FROM {self._dwh("mart_city_daily_kpis")}
            WHERE {where_sql}
            GROUP BY service_date
            ORDER BY service_date ASC
            """,
            params,
        )

        def _wavg(items: list[dict[str, Any]], field: str, weight_field: str = "valid_headways_cnt") -> float:
            num = sum(float(x[field]) * int(x[weight_field] or 0) for x in items if x.get(field) is not None)
            den = sum(int(x[weight_field] or 0) for x in items if x.get(field) is not None)
            return num / den if den > 0 else 0.0

        if day_type:
            w_tot = sum(int(h["valid_headways_cnt"] or 0) for h in hourly_pulse)
            trips_tot = sum(int(d["completed_trips_cnt"] or 0) for d in daily_trend)
            awt, swt, ewt = round(_wavg(hourly_pulse, "awt_min"), 2), round(_wavg(hourly_pulse, "swt_min"), 2), round(_wavg(hourly_pulse, "ewt_min"), 2)
            adh = round(_wavg(hourly_pulse, "headway_adherence_pct"), 1)
            bunch = round(_wavg(hourly_pulse, "bunching_rate_pct"), 1)
            gap = round(_wavg(hourly_pulse, "gap_rate_pct"), 1)
            spd = round(_wavg(daily_trend, "commercial_speed_kmh", "completed_trips_cnt"), 1)
            obs_routes_rows = self._query(
                f"SELECT COUNT(DISTINCT route_id) AS routes_cnt FROM {self._dwh('mart_hourly_performance')} WHERE {where_sql}",
                params,
            )
            veh_rows = self._query(
                f"""
                SELECT SUM(max_veh) AS veh_cnt
                FROM (
                    SELECT transport_mode, MAX(active_vehicles_cnt) AS max_veh
                    FROM {self._dwh("mart_city_daily_kpis")}
                    WHERE {where_sql}
                    GROUP BY transport_mode
                )
                """,
                params,
            )
            obs_routes = int(obs_routes_rows[0]["routes_cnt"] or 0) if obs_routes_rows else 0
            active_veh = int(veh_rows[0]["veh_cnt"] or 0) if veh_rows else 0
        else:
            rmw = "COALESCE(matched_headways_cnt, CAST(ROUND(valid_headways_cnt * COALESCE(schedule_match_pct, 100e0) / 100e0) AS BIGINT))"
            kpi_rows = self._query(
                f"""
                SELECT
                    COALESCE(SUM(valid_headways_cnt), 0) AS valid_headways_cnt,
                    COALESCE(SUM(completed_trips_cnt), 0) AS completed_trips_cnt,
                    COUNT(DISTINCT route_id) AS observed_routes_cnt,
                    {sql_wavg("awt_min", "valid_headways_cnt", 2)} AS awt_min,
                    {sql_wavg("swt_min", rmw, 2)} AS swt_min,
                    {sql_wavg("ewt_min", rmw, 2)} AS ewt_min,
                    {sql_wavg("headway_adherence_pct", rmw, 1)} AS headway_adherence_pct,
                    {sql_wavg("bunching_rate_pct", "valid_headways_cnt", 1)} AS bunching_rate_pct,
                    {sql_wavg("gap_rate_pct", "valid_headways_cnt", 1)} AS gap_rate_pct,
                    {sql_wavg("commercial_speed_kmh", "completed_trips_cnt", 1)} AS commercial_speed_kmh
                FROM {self._dwh("mart_route_reliability")}
                WHERE {r_where_sql}
                """,
                r_params,
            )
            kr = kpi_rows[0] if kpi_rows else {}
            w_tot = int(kr.get("valid_headways_cnt") or 0)
            trips_tot = int(kr.get("completed_trips_cnt") or 0)
            obs_routes = int(kr.get("observed_routes_cnt") or 0)
            awt = float(kr["awt_min"]) if kr.get("awt_min") is not None else 0.0
            swt = float(kr["swt_min"]) if kr.get("swt_min") is not None else 0.0
            ewt = float(kr["ewt_min"]) if kr.get("ewt_min") is not None else 0.0
            adh = float(kr["headway_adherence_pct"]) if kr.get("headway_adherence_pct") is not None else 0.0
            bunch = float(kr["bunching_rate_pct"]) if kr.get("bunching_rate_pct") is not None else 0.0
            gap = float(kr["gap_rate_pct"]) if kr.get("gap_rate_pct") is not None else 0.0
            spd = float(kr["commercial_speed_kmh"]) if kr.get("commercial_speed_kmh") is not None else 0.0
            veh_total_rows = self._query(
                f"SELECT COUNT(DISTINCT vehicle_id) AS veh_cnt FROM {self._dwh('mart_headways')} WHERE NOT is_service_break AND {r_where_sql}",
                r_params,
            )
            active_veh = int(veh_total_rows[0]["veh_cnt"] or 0) if veh_total_rows else 0

        if w_tot > 0:
            score_info = compute_reliability_breakdown(adh, bunch, gap, ewt, swt)
            rel_score, rel_grade = float(score_info["reliability_score"]), str(score_info["reliability_grade"])
        else:
            rel_score, rel_grade = 0.0, "—"

        mode_veh_rows = self._query(
            f"""
            SELECT transport_mode, COUNT(DISTINCT vehicle_id) AS active_vehicles_cnt
            FROM {self._dwh("mart_headways")}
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
                {sql_wavg("reliability_score", "valid_headways_cnt", 1)} AS reliability_score,
                {sql_wavg("ewt_min", mw, 2)} AS ewt_min,
                {sql_wavg("headway_adherence_pct", mw, 1)} AS headway_adherence_pct,
                {sql_wavg("bunching_rate_pct", "valid_headways_cnt", 1)} AS bunching_rate_pct,
                {sql_wavg("gap_rate_pct", "valid_headways_cnt", 1)} AS gap_rate_pct,
                {sql_wavg("commercial_speed_kmh", "completed_trips_cnt", 1)} AS commercial_speed_kmh
            FROM {self._dwh("mart_route_reliability")}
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

        def _query_ranked_routes(score_dir: str, ewt_dir: str) -> list[dict[str, Any]]:
            order_clause = (
                f"CASE WHEN COALESCE(valid_headways_cnt, 0) >= 15 THEN 0 ELSE 1 END ASC, "
                f"reliability_score {score_dir} NULLS LAST, COALESCE(ewt_min, 0e0) {ewt_dir}"
            )
            rows = self._query(
                f"""
                WITH ranked AS (
                    SELECT *, ROW_NUMBER() OVER (PARTITION BY route_id ORDER BY {order_clause}) AS _rn
                    FROM {self._dwh("mart_route_reliability")}
                    WHERE {r_where_sql}
                )
                SELECT * FROM ranked WHERE _rn = 1 ORDER BY {order_clause} LIMIT 6
                """,
                r_params,
            )
            return [{k: v for k, v in r.items() if k != "_rn"} for r in rows]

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
            "worst_routes": _query_ranked_routes("ASC", "DESC"),
            "best_routes": _query_ranked_routes("DESC", "ASC"),
            "top_bottlenecks": self.list_bottlenecks(city_id, mode=mode, limit=6)["items"],
        }

    def list_routes(
        self,
        city_id: str,
        mode: str | None = None,
        grade: str | None = None,
        operator: str | None = None,
        search: str | None = None,
        direction_id: int | None = None,
        include_unobserved: bool = False,
        sort_by: str = "reliability_score",
        sort_dir: str = "asc",
        limit: int = 300,
        offset: int = 0,
    ) -> dict[str, Any]:
        self._require_city(city_id)
        safe_sort = sort_by if sort_by in ALLOWED_ROUTE_SORTS else "reliability_score"
        safe_dir = "DESC" if sort_dir.lower() == "desc" else "ASC"

        if safe_sort == "route_short_name":
            order_sql = (
                f"TRY_CAST(regexp_extract(route_short_name, '^\\d+') AS INTEGER) {safe_dir} NULLS LAST, "
                f"route_short_name {safe_dir}, direction_id ASC"
            )
        else:
            order_sql = (
                f"CASE WHEN valid_headways_cnt > 0 THEN 0 ELSE 1 END ASC, "
                f"{safe_sort} {safe_dir} NULLS LAST, route_short_name ASC"
            )

        if include_unobserved:
            base_sql = f"""
                WITH unioned_routes AS (
                    SELECT
                        rc.city_id,
                        rc.route_id,
                        rc.direction_id,
                        rc.route_short_name,
                        rc.route_long_name,
                        rc.transport_mode,
                        rc.operator_name,
                        rc.is_circular,
                        rc.is_night,
                        rc.route_color,
                        rc.track_length_km,
                        rc.stops_cnt,
                        rc.origin_stop_name,
                        rc.destination_stop_name,
                        COALESCE(mr.completed_trips_cnt, 0) AS completed_trips_cnt,
                        COALESCE(mr.active_vehicles_cnt, 0) AS active_vehicles_cnt,
                        COALESCE(mr.valid_headways_cnt, 0) AS valid_headways_cnt,
                        mr.avg_actual_headway_min,
                        mr.median_actual_headway_min,
                        mr.p90_actual_headway_min,
                        mr.avg_scheduled_headway_min,
                        mr.headway_cv,
                        mr.awt_min,
                        mr.swt_min,
                        mr.ewt_min,
                        mr.headway_adherence_pct,
                        COALESCE(mr.bunching_rate_pct, 0e0) AS bunching_rate_pct,
                        COALESCE(mr.gap_rate_pct, 0e0) AS gap_rate_pct,
                        COALESCE(mr.schedule_match_pct, 0e0) AS schedule_match_pct,
                        mr.median_trip_duration_min,
                        mr.p90_trip_duration_min,
                        mr.commercial_speed_kmh,
                        COALESCE(mr.score_adherence_component, 0e0) AS score_adherence_component,
                        COALESCE(mr.score_bunching_component, 0e0) AS score_bunching_component,
                        COALESCE(mr.score_gap_component, 0e0) AS score_gap_component,
                        COALESCE(mr.score_ewt_component, 0e0) AS score_ewt_component,
                        COALESCE(mr.reliability_score, 0e0) AS reliability_score,
                        COALESCE(mr.reliability_grade, '—') AS reliability_grade,
                        COALESCE(mr.confidence_level, 'low') AS confidence_level
                    FROM {self._dwh("route_catalog")} rc
                    LEFT JOIN {self._dwh("mart_route_reliability")} mr
                        ON mr.city_id = rc.city_id
                       AND mr.route_id = rc.route_id
                       AND mr.direction_id = rc.direction_id
                )
            """
            from_table = "unioned_routes"
        else:
            base_sql = ""
            from_table = self._dwh("mart_route_reliability")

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
            clauses.append(
                "(LOWER(route_short_name) LIKE ? OR LOWER(route_long_name) LIKE ? OR LOWER(operator_name) LIKE ?)"
            )
            params.extend([like, like, like])

        rows = self._query(
            f"""
            {base_sql}
            SELECT *, COUNT(*) OVER () AS _total_cnt
            FROM {from_table}
            WHERE {" AND ".join(clauses)}
            ORDER BY {order_sql}
            {sql_page(limit, offset)}
            """,
            params,
        )
        total = int(rows[0]["_total_cnt"]) if rows else 0
        items = [{k: v for k, v in r.items() if k != "_total_cnt"} for r in rows]
        return {"city_id": city_id, "data_source": self.data_source_meta, "total": total, "items": items}

    def get_route_detail(
        self,
        city_id: str,
        route_id: str,
        direction_id: int | None = None,
    ) -> dict[str, Any]:
        self._require_city(city_id)
        matches = self._query(
            f"SELECT * FROM {self._dwh('mart_route_reliability')} WHERE city_id = ? AND route_id = ? ORDER BY direction_id ASC",
            [city_id, route_id],
        )
        if not matches:
            cat_rows = self._query(
                f"SELECT * FROM {self._dwh('route_catalog')} WHERE city_id = ? AND route_id = ? ORDER BY direction_id ASC",
                [city_id, route_id],
            )
            if not cat_rows:
                raise KeyError(f"Route {route_id} not found in {city_id}")
            matches = [empty_route_summary(r) for r in cat_rows]

        avail_dirs = [int(r["direction_id"]) for r in matches]
        target_dir = direction_id if direction_id in avail_dirs else avail_dirs[0]
        summary = next(r for r in matches if int(r["direction_id"]) == target_dir)

        track_rows = self._query(
            f"""
            SELECT wkt
            FROM {self._dwh("route_tracks")}
            WHERE city_id = ? AND route_id = ? AND direction_id = ?
            ORDER BY is_primary DESC, length_m DESC, shape_id ASC
            LIMIT 1
            """,
            [city_id, route_id, target_dir],
        )
        stop_profile = self._query(
            f"""
            SELECT *
            FROM {self._dwh("mart_route_stop_profile")}
            WHERE city_id = ? AND route_id = ? AND direction_id = ?
            ORDER BY stop_order ASC
            """,
            [city_id, route_id, target_dir],
        )
        hourly_profile = self._query(
            f"""
            SELECT {hourly_pulse_select_sql()}
            FROM {self._dwh("mart_hourly_performance")}
            WHERE city_id = ? AND route_id = ? AND direction_id = ?
            GROUP BY local_hour
            ORDER BY local_hour ASC
            """,
            [city_id, route_id, target_dir],
        )
        raw_segs = self._query(
            f"""
            SELECT *
            FROM {self._dwh("mart_bottleneck_segments")}
            WHERE city_id = ? AND route_id = ? AND direction_id = ?
            ORDER BY from_stop_pos ASC
            """,
            [city_id, route_id, target_dir],
        )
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
            FROM {self._dwh("mart_headways")}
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

        return {
            "city_id": city_id,
            "data_source": self.data_source_meta,
            "summary": summary,
            "available_directions": avail_dirs,
            "track_coords": parse_wkt_to_latlon(track_rows[0]["wkt"]) if track_rows else [],
            "stop_profile": stop_profile,
            "hourly_profile": hourly_profile,
            "segments": attach_bottleneck_diagnosis(raw_segs),
            "headway_distribution": [
                {
                    "bucket": b,
                    "label": lbl,
                    "status": st,
                    "count": counts_map.get(b, 0),
                    "share_pct": round(100.0 * counts_map.get(b, 0) / tot_hist, 1),
                }
                for b, lbl, st in bucket_defs
            ],
        }

    def list_stops(
        self,
        city_id: str,
        mode: str | None = None,
        search: str | None = None,
        include_unobserved: bool = False,
        sort_by: str = "actual_departures_per_hour_peak",
        sort_dir: str = "desc",
        limit: int = 200,
        offset: int = 0,
    ) -> dict[str, Any]:
        self._require_city(city_id)
        safe_sort = sort_by if sort_by in ALLOWED_STOP_SORTS else "actual_departures_per_hour_peak"
        safe_dir = "DESC" if sort_dir.lower() == "desc" else "ASC"

        if include_unobserved:
            cte_sql = f"""
                WITH gtfs_stop_catalog AS (
                    SELECT
                        rs.city_id,
                        rs.stop_id,
                        COUNT(DISTINCT rs.route_id) AS gtfs_routes_cnt,
                        COUNT(*) AS gtfs_directions_cnt,
                        ARRAY_JOIN(ARRAY_SORT(ARRAY_AGG(DISTINCT rc.transport_mode)), ',') AS gtfs_modes_csv,
                        ARRAY_JOIN(ARRAY_SORT(ARRAY_AGG(DISTINCT rc.route_short_name)), ',') AS gtfs_routes_csv
                    FROM {self._dwh("route_stops")} rs
                    JOIN {self._dwh("route_catalog")} rc
                        ON rc.city_id = rs.city_id
                       AND rc.route_id = rs.route_id
                       AND rc.direction_id = rs.direction_id
                       AND rc.main_shape_id = rs.shape_id
                    WHERE rs.city_id = ?
                    GROUP BY rs.city_id, rs.stop_id
                ),
                stops_enriched AS (
                    SELECT
                        gs.city_id,
                        gs.stop_id,
                        gs.stop_code,
                        gs.stop_name,
                        gs.stop_lat,
                        gs.stop_lon,
                        gs.wheelchair_boarding,
                        COALESCE(sa.routes_cnt, gsc.gtfs_routes_cnt, 0) AS routes_cnt,
                        COALESCE(sa.directions_cnt, gsc.gtfs_directions_cnt, 0) AS directions_cnt,
                        COALESCE(sa.modes_csv, gsc.gtfs_modes_csv, '') AS modes_csv,
                        COALESCE(sa.routes_csv, gsc.gtfs_routes_csv, '') AS routes_csv,
                        COALESCE(sa.valid_headways_cnt, 0) AS valid_headways_cnt,
                        COALESCE(sa.actual_departures_per_hour_peak, 0e0) AS actual_departures_per_hour_peak,
                        COALESCE(sa.scheduled_departures_per_hour_peak, 0e0) AS scheduled_departures_per_hour_peak,
                        COALESCE(sa.actual_departures_per_hour_day, 0e0) AS actual_departures_per_hour_day,
                        COALESCE(sa.scheduled_departures_per_hour_day, 0e0) AS scheduled_departures_per_hour_day,
                        COALESCE(sa.actual_departures_per_hour_avg, 0e0) AS actual_departures_per_hour_avg,
                        COALESCE(sa.scheduled_departures_per_hour_avg, 0e0) AS scheduled_departures_per_hour_avg,
                        sa.stop_awt_min,
                        sa.stop_swt_min,
                        sa.stop_ewt_min,
                        sa.stop_adherence_pct,
                        sa.stop_bunching_rate_pct,
                        sa.stop_gap_rate_pct
                    FROM {self._catalog}.gtfs_static.stops gs
                    LEFT JOIN {self._dwh("mart_stop_accessibility")} sa
                        ON sa.city_id = gs.city_id AND sa.stop_id = gs.stop_id
                    LEFT JOIN gtfs_stop_catalog gsc
                        ON gsc.city_id = gs.city_id AND gsc.stop_id = gs.stop_id
                    WHERE gs.city_id = ?
                      AND gs.stop_lat IS NOT NULL AND gs.stop_lon IS NOT NULL
                      AND (sa.stop_id IS NOT NULL OR gsc.stop_id IS NOT NULL)
                )
            """
            base_params: list[Any] = [city_id, city_id]
        else:
            cte_sql = f"""
                WITH stops_enriched AS (
                    SELECT
                        sa.city_id,
                        sa.stop_id,
                        gs.stop_code,
                        sa.stop_name,
                        sa.stop_lat,
                        sa.stop_lon,
                        gs.wheelchair_boarding,
                        sa.routes_cnt,
                        COALESCE(sa.directions_cnt, sa.routes_cnt) AS directions_cnt,
                        COALESCE(sa.modes_csv, '') AS modes_csv,
                        COALESCE(sa.routes_csv, '') AS routes_csv,
                        sa.valid_headways_cnt,
                        sa.actual_departures_per_hour_peak,
                        sa.scheduled_departures_per_hour_peak,
                        sa.actual_departures_per_hour_day,
                        COALESCE(sa.scheduled_departures_per_hour_day, sa.scheduled_departures_per_hour_peak) AS scheduled_departures_per_hour_day,
                        COALESCE(sa.actual_departures_per_hour_avg, sa.actual_departures_per_hour_day) AS actual_departures_per_hour_avg,
                        COALESCE(sa.scheduled_departures_per_hour_avg, sa.scheduled_departures_per_hour_peak) AS scheduled_departures_per_hour_avg,
                        sa.stop_awt_min,
                        sa.stop_swt_min,
                        sa.stop_ewt_min,
                        sa.stop_adherence_pct,
                        sa.stop_bunching_rate_pct,
                        sa.stop_gap_rate_pct
                    FROM {self._dwh("mart_stop_accessibility")} sa
                    LEFT JOIN {self._catalog}.gtfs_static.stops gs
                        ON gs.city_id = sa.city_id AND gs.stop_id = sa.stop_id
                    WHERE sa.city_id = ?
                )
            """
            base_params = [city_id]

        clauses = ["1 = 1"]
        filter_params: list[Any] = []
        if mode:
            clauses.append("CONTAINS(SPLIT(modes_csv, ','), ?)")
            filter_params.append(mode)
        if search:
            like = f"%{search.strip().lower()}%"
            clauses.append(
                "(LOWER(stop_name) LIKE ? OR LOWER(COALESCE(stop_code, '')) LIKE ? "
                "OR LOWER(stop_id) LIKE ? OR LOWER(routes_csv) LIKE ?)"
            )
            filter_params.extend([like, like, like, like])

        where_sql = " AND ".join(clauses)
        full_params = [*base_params, *filter_params]

        stats_rows = self._query(
            f"""
            {cte_sql}
            SELECT
                COUNT(*) AS total_cnt,
                COUNT_IF(valid_headways_cnt > 0) AS active_cnt,
                COUNT_IF(STRPOS(modes_csv, ',') > 0) AS multimodal_cnt,
                ROUND(AVG(CASE WHEN actual_departures_per_hour_peak > 0 THEN actual_departures_per_hour_peak END), 1) AS avg_peak_veh_per_hour,
                ROUND(AVG(stop_ewt_min), 2) AS avg_ewt_min,
                ROUND(AVG(stop_adherence_pct), 1) AS avg_adherence_pct
            FROM stops_enriched
            WHERE {where_sql}
            """,
            full_params,
        )
        st = stats_rows[0] if stats_rows else {}

        raw_items = self._query(
            f"""
            {cte_sql}
            SELECT *
            FROM stops_enriched
            WHERE {where_sql}
            ORDER BY {safe_sort} {safe_dir} NULLS LAST, stop_name ASC
            {sql_page(limit, offset)}
            """,
            full_params,
        )
        return {
            "city_id": city_id,
            "data_source": self.data_source_meta,
            "total": int(st.get("total_cnt") or 0),
            "summary_stats": {
                "active_stops_cnt": int(st.get("active_cnt") or 0),
                "multimodal_stops_cnt": int(st.get("multimodal_cnt") or 0),
                "avg_peak_veh_per_hour": float(st["avg_peak_veh_per_hour"]) if st.get("avg_peak_veh_per_hour") is not None else 0.0,
                "avg_ewt_min": float(st["avg_ewt_min"]) if st.get("avg_ewt_min") is not None else 0.0,
                "avg_adherence_pct": float(st["avg_adherence_pct"]) if st.get("avg_adherence_pct") is not None else 0.0,
            },
            "items": [format_stop_summary_row(r, city_id) for r in raw_items],
        }

    def get_stop_detail(self, city_id: str, stop_id: str) -> dict[str, Any]:
        city_cfg = self._require_city(city_id)
        tz = city_cfg["timezone"]

        stop_rows = self._query(
            f"""
            SELECT
                gs.city_id, gs.stop_id, gs.stop_code, gs.stop_name, gs.stop_lat, gs.stop_lon, gs.wheelchair_boarding,
                sa.routes_cnt, sa.directions_cnt, sa.modes_csv, sa.routes_csv, sa.valid_headways_cnt,
                sa.actual_departures_per_hour_peak, sa.scheduled_departures_per_hour_peak,
                sa.actual_departures_per_hour_day, sa.scheduled_departures_per_hour_day,
                sa.actual_departures_per_hour_avg, sa.scheduled_departures_per_hour_avg,
                sa.stop_awt_min, sa.stop_swt_min, sa.stop_ewt_min,
                sa.stop_adherence_pct, sa.stop_bunching_rate_pct, sa.stop_gap_rate_pct
            FROM {self._catalog}.gtfs_static.stops gs
            LEFT JOIN {self._dwh("mart_stop_accessibility")} sa
                ON sa.city_id = gs.city_id AND sa.stop_id = gs.stop_id
            WHERE gs.city_id = ? AND gs.stop_id = ?
            LIMIT 1
            """,
            [city_id, stop_id],
        )
        if not stop_rows or stop_rows[0].get("stop_lat") is None or stop_rows[0].get("stop_lon") is None:
            raise KeyError(f"Stop {stop_id} not found in {city_id}")

        stop_meta = dict(stop_rows[0])

        # Статистика по маршрутам и направлениям на остановке (гармоническое взвешивание плановых интервалов по длительности окон)
        dir_rows = self._query(
            f"""
            WITH gtfs_dirs AS (
                SELECT route_id, direction_id, stop_order, stop_pos
                FROM {self._dwh("mart_route_stop_profile")}
                WHERE city_id = ? AND stop_id = ?
            ),
            arr_by_dir AS (
                SELECT route_id, direction_id, COUNT(*) AS arrivals_cnt
                FROM {self._catalog}.facts.fct_stop_arrivals
                WHERE city_id = ? AND stop_id = ?
                GROUP BY route_id, direction_id
            ),
            hw_band AS (
                SELECT
                    route_id,
                    direction_id,
                    time_band,
                    COUNT(*) AS band_cnt,
                    COUNT_IF(scheduled_headway_sec IS NOT NULL) AS matched_cnt,
                    SUM(CAST(actual_headway_sec AS DOUBLE)) AS band_act_sum,
                    SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN CAST(scheduled_headway_sec AS DOUBLE) END) AS band_sched_sum,
                    SUM(CASE WHEN local_hour BETWEEN 7 AND 21 THEN CAST(actual_headway_sec AS DOUBLE) END) AS day_act_sum,
                    COUNT_IF(local_hour BETWEEN 7 AND 21) AS day_act_cnt,
                    SUM(CASE WHEN local_hour BETWEEN 7 AND 21 AND scheduled_headway_sec IS NOT NULL THEN CAST(scheduled_headway_sec AS DOUBLE) END) AS day_sched_sum,
                    COUNT_IF(local_hour BETWEEN 7 AND 21 AND scheduled_headway_sec IS NOT NULL) AS day_sched_cnt,
                    (
                        SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN POWER(CAST(actual_headway_sec AS DOUBLE), 2) END)
                        / NULLIF(2.0 * SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN CAST(actual_headway_sec AS DOUBLE) END), 0.0)
                    ) - (
                        SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN POWER(CAST(scheduled_headway_sec AS DOUBLE), 2) END)
                        / NULLIF(2.0 * SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN CAST(scheduled_headway_sec AS DOUBLE) END), 0.0)
                    ) AS band_ewt_sec,
                    COUNT_IF(is_bunched) AS bunched_cnt,
                    COUNT_IF(is_gap) AS gap_cnt,
                    COUNT_IF(is_adherent) AS adherent_cnt,
                    COUNT_IF(is_adherent IS NOT NULL) AS adherent_tot_cnt
                FROM {self._dwh("mart_headways")}
                WHERE city_id = ? AND stop_id = ? AND NOT is_service_break
                GROUP BY route_id, direction_id, time_band
            ),
            hw_by_dir AS (
                SELECT
                    route_id,
                    direction_id,
                    SUM(band_cnt) AS valid_headways_cnt,
                    SUM(band_act_sum) / NULLIF(SUM(band_cnt), 0) AS all_act_hw_sec,
                    SUM(band_sched_sum) / NULLIF(SUM(matched_cnt), 0) AS all_sched_hw_sec,
                    SUM(CASE WHEN time_band IN ('morning_peak', 'evening_peak') THEN band_act_sum END)
                        / NULLIF(SUM(CASE WHEN time_band IN ('morning_peak', 'evening_peak') THEN band_cnt END), 0) AS peak_act_hw_sec,
                    SUM(CASE WHEN time_band IN ('morning_peak', 'evening_peak') THEN band_sched_sum END)
                        / NULLIF(SUM(CASE WHEN time_band IN ('morning_peak', 'evening_peak') THEN matched_cnt END), 0) AS peak_sched_hw_sec,
                    SUM(day_act_sum) / NULLIF(SUM(day_act_cnt), 0) AS day_act_hw_sec,
                    SUM(day_sched_sum) / NULLIF(SUM(day_sched_cnt), 0) AS day_sched_hw_sec,
                    ROUND((SUM(CASE WHEN matched_cnt > 0 THEN band_ewt_sec * matched_cnt END) / NULLIF(SUM(matched_cnt), 0)) / 60.0, 2) AS ewt_min,
                    ROUND(100.0 * CAST(SUM(bunched_cnt) AS DOUBLE) / NULLIF(SUM(band_cnt), 0), 1) AS bunching_rate_pct,
                    ROUND(100.0 * CAST(SUM(gap_cnt) AS DOUBLE) / NULLIF(SUM(band_cnt), 0), 1) AS gap_rate_pct,
                    ROUND(100.0 * CAST(SUM(adherent_cnt) AS DOUBLE) / NULLIF(SUM(adherent_tot_cnt), 0), 1) AS headway_adherence_pct
                FROM hw_band
                GROUP BY route_id, direction_id
            ),
            all_dirs AS (
                SELECT route_id, direction_id FROM gtfs_dirs
                UNION
                SELECT route_id, direction_id FROM arr_by_dir
            ),
            plan_overlaps AS (
                SELECT
                    hp.route_id,
                    hp.direction_id,
                    CAST(hp.scheduled_headway_sec AS DOUBLE) AS hw_sec,
                    CAST(GREATEST(0, hp.end_sec - hp.start_sec) AS DOUBLE) AS all_dur,
                    CAST(GREATEST(0, LEAST(hp.end_sec, 79200) - GREATEST(hp.start_sec, 25200)) AS DOUBLE) AS day_dur,
                    CAST(
                        GREATEST(0, LEAST(hp.end_sec, 36000) - GREATEST(hp.start_sec, 25200))
                        + GREATEST(0, LEAST(hp.end_sec, 72000) - GREATEST(hp.start_sec, 61200))
                        AS DOUBLE
                    ) AS peak_dur
                FROM {self._dwh("route_headways_plan")} hp
                JOIN all_dirs ad ON ad.route_id = hp.route_id AND ad.direction_id = hp.direction_id
                WHERE hp.city_id = ? AND hp.scheduled_headway_sec > 0
            ),
            plan_by_dir AS (
                SELECT
                    route_id,
                    direction_id,
                    SUM(peak_dur) / NULLIF(SUM(peak_dur / hw_sec), 0.0) AS plan_peak_hw_sec,
                    SUM(day_dur) / NULLIF(SUM(day_dur / hw_sec), 0.0) AS plan_day_hw_sec,
                    SUM(all_dur) / NULLIF(SUM(all_dur / hw_sec), 0.0) AS plan_all_hw_sec
                FROM plan_overlaps
                GROUP BY route_id, direction_id
            )
            SELECT
                ad.route_id,
                ad.direction_id,
                COALESCE(rc.route_short_name, ad.route_id) AS route_short_name,
                COALESCE(rc.route_long_name, COALESCE(rc.route_short_name, ad.route_id)) AS route_long_name,
                COALESCE(rc.transport_mode, 'other') AS transport_mode,
                COALESCE(rc.operator_name, 'Municipal Transit') AS operator_name,
                rc.route_color,
                COALESCE(rc.is_circular, FALSE) AS is_circular,
                rc.origin_stop_name,
                rc.destination_stop_name,
                gd.stop_order,
                gd.stop_pos,
                COALESCE(ab.arrivals_cnt, 0) AS arrivals_cnt,
                COALESCE(hb.valid_headways_cnt, 0) AS valid_headways_cnt,
                hb.all_act_hw_sec,
                COALESCE(hb.all_sched_hw_sec, pb.plan_all_hw_sec) AS eff_all_sched_hw_sec,
                COALESCE(hb.peak_act_hw_sec, hb.day_act_hw_sec, hb.all_act_hw_sec) AS eff_peak_act_hw_sec,
                COALESCE(hb.peak_sched_hw_sec, hb.day_sched_hw_sec, hb.all_sched_hw_sec, pb.plan_peak_hw_sec, pb.plan_day_hw_sec, pb.plan_all_hw_sec) AS eff_peak_sched_hw_sec,
                COALESCE(hb.day_act_hw_sec, hb.all_act_hw_sec) AS eff_day_act_hw_sec,
                COALESCE(hb.day_sched_hw_sec, hb.all_sched_hw_sec, pb.plan_day_hw_sec, pb.plan_all_hw_sec) AS eff_day_sched_hw_sec,
                hb.ewt_min,
                hb.headway_adherence_pct,
                hb.bunching_rate_pct,
                hb.gap_rate_pct
            FROM all_dirs ad
            LEFT JOIN {self._dwh("route_catalog")} rc
                ON rc.city_id = ? AND rc.route_id = ad.route_id AND rc.direction_id = ad.direction_id
            LEFT JOIN gtfs_dirs gd ON gd.route_id = ad.route_id AND gd.direction_id = ad.direction_id
            LEFT JOIN arr_by_dir ab ON ab.route_id = ad.route_id AND ab.direction_id = ad.direction_id
            LEFT JOIN hw_by_dir hb ON hb.route_id = ad.route_id AND hb.direction_id = ad.direction_id
            LEFT JOIN plan_by_dir pb ON pb.route_id = ad.route_id AND pb.direction_id = ad.direction_id
            """,
            [city_id, stop_id, city_id, stop_id, city_id, stop_id, city_id, city_id],
        )

        directions: list[dict[str, Any]] = []
        for r in dir_rows:
            vhw = int(r.get("valid_headways_cnt") or 0)
            act_hw = r.get("all_act_hw_sec")
            sched_hw = r.get("eff_all_sched_hw_sec")
            directions.append(
                {
                    "route_id": str(r["route_id"]),
                    "route_short_name": str(r["route_short_name"]),
                    "route_long_name": str(r["route_long_name"]),
                    "transport_mode": str(r["transport_mode"]),
                    "operator_name": str(r["operator_name"]),
                    "route_color": r.get("route_color"),
                    "is_circular": bool(r.get("is_circular")),
                    "direction_id": int(r["direction_id"]),
                    "origin_stop_name": r.get("origin_stop_name"),
                    "destination_stop_name": r.get("destination_stop_name"),
                    "stop_order": int(r["stop_order"]) if r.get("stop_order") is not None else None,
                    "stop_pos": round(float(r["stop_pos"]), 4) if r.get("stop_pos") is not None else None,
                    "arrivals_cnt": int(r.get("arrivals_cnt") or 0),
                    "valid_headways_cnt": vhw,
                    "actual_vehicles_per_hour_peak": headway_to_veh_per_hour(r.get("eff_peak_act_hw_sec"), vhw, is_actual=True),
                    "scheduled_vehicles_per_hour_peak": headway_to_veh_per_hour(r.get("eff_peak_sched_hw_sec"), vhw, is_actual=False),
                    "actual_vehicles_per_hour_day": headway_to_veh_per_hour(r.get("eff_day_act_hw_sec"), vhw, is_actual=True),
                    "scheduled_vehicles_per_hour_day": headway_to_veh_per_hour(r.get("eff_day_sched_hw_sec"), vhw, is_actual=False),
                    "actual_vehicles_per_hour_avg": headway_to_veh_per_hour(act_hw, vhw, is_actual=True),
                    "scheduled_vehicles_per_hour_avg": headway_to_veh_per_hour(sched_hw, vhw, is_actual=False),
                    "avg_actual_headway_min": round(float(act_hw) / 60.0, 1) if (act_hw is not None and vhw >= 1) else None,
                    "avg_scheduled_headway_min": round(float(sched_hw) / 60.0, 1) if sched_hw is not None else None,
                    "ewt_min": r.get("ewt_min"),
                    "headway_adherence_pct": r.get("headway_adherence_pct"),
                    "bunching_rate_pct": r.get("bunching_rate_pct"),
                    "gap_rate_pct": r.get("gap_rate_pct"),
                }
            )

        directions.sort(
            key=lambda d: (
                -d["actual_vehicles_per_hour_peak"],
                -d["scheduled_vehicles_per_hour_peak"],
                natural_route_key(d["route_short_name"]),
                d["direction_id"],
            )
        )

        # Почасовой профиль прибытий (с нормировкой на активные дни наблюдений каждого часа в городе)
        hourly_arr_rows = self._query(
            f"""
            WITH city_hour_days AS (
                SELECT
                    hour(at_timezone(from_unixtime(arrival_ts), ?)) AS local_hour,
                    COUNT(DISTINCT date_format(at_timezone(from_unixtime(arrival_ts), ?), '%Y-%m-%d')) AS active_days
                FROM {self._catalog}.facts.fct_stop_arrivals
                WHERE city_id = ?
                GROUP BY 1
            ),
            arr_local AS (
                SELECT
                    date_format(at_timezone(from_unixtime(arrival_ts), ?), '%Y-%m-%d') AS service_date,
                    hour(at_timezone(from_unixtime(arrival_ts), ?)) AS local_hour
                FROM {self._catalog}.facts.fct_stop_arrivals
                WHERE city_id = ? AND stop_id = ?
            )
            SELECT
                al.local_hour,
                COUNT(*) AS total_arrivals_cnt,
                COUNT(DISTINCT al.service_date) AS observed_days_cnt,
                ROUND(
                    CAST(COUNT(*) AS DOUBLE)
                    / GREATEST(1, COALESCE(MAX(chd.active_days), COUNT(DISTINCT al.service_date))),
                    2
                ) AS avg_arrivals_cnt,
                MAX(tot.total_days) AS stop_observed_days_cnt
            FROM arr_local al
            LEFT JOIN city_hour_days chd ON chd.local_hour = al.local_hour
            CROSS JOIN (SELECT COUNT(DISTINCT service_date) AS total_days FROM arr_local) tot
            GROUP BY al.local_hour
            ORDER BY al.local_hour ASC
            """,
            [tz, tz, city_id, tz, tz, city_id, stop_id],
        )
        hourly_wait_rows = self._query(
            f"""
            WITH per_route_hour AS (
                SELECT
                    route_id,
                    direction_id,
                    local_hour,
                    COUNT(*) AS valid_cnt,
                    COUNT(scheduled_headway_sec) AS matched_cnt,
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
                    100e0 * AVG(CASE WHEN is_bunched THEN 1e0 ELSE 0e0 END) AS bunching_rate_pct
                FROM {self._dwh("mart_headways")}
                WHERE city_id = ? AND stop_id = ? AND NOT is_service_break
                GROUP BY route_id, direction_id, local_hour
            )
            SELECT
                local_hour,
                {sql_wavg("awt_min", "valid_cnt", 2)} AS awt_min,
                {sql_wavg("swt_min", "matched_cnt", 2)} AS swt_min,
                {sql_wavg("ewt_min", "matched_cnt", 2)} AS ewt_min,
                {sql_wavg("bunching_rate_pct", "valid_cnt", 1)} AS bunching_rate_pct
            FROM per_route_hour
            GROUP BY local_hour
            ORDER BY local_hour ASC
            """,
            [city_id, stop_id],
        )

        hourly_profile, stop_observed_days = build_24h_stop_hourly_profile(hourly_arr_rows, hourly_wait_rows)
        corridors, mode_breakdown = aggregate_stop_corridors_and_modes(directions)

        stop_meta["total_arrivals_cnt"] = sum(d["arrivals_cnt"] for d in directions)
        stop_meta["observed_days_cnt"] = stop_observed_days
        if not stop_meta.get("routes_cnt") and directions:
            stop_meta["routes_cnt"] = len({d["route_id"] for d in directions})
            stop_meta["directions_cnt"] = len(directions)
            stop_meta["modes_csv"] = ",".join(sorted({d["transport_mode"] for d in directions}))
            stop_meta["routes_csv"] = ",".join({d["route_short_name"] for d in directions})
            stop_meta["scheduled_departures_per_hour_peak"] = round(
                sum(d["scheduled_vehicles_per_hour_peak"] for d in directions), 2
            )
            stop_meta["scheduled_departures_per_hour_day"] = round(
                sum(d["scheduled_vehicles_per_hour_day"] for d in directions), 2
            )
            stop_meta["scheduled_departures_per_hour_avg"] = round(
                sum(d["scheduled_vehicles_per_hour_avg"] for d in directions), 2
            )

        summary = format_stop_summary_row(stop_meta, city_id)

        # Соседние и противоположные платформы узла в радиусе 220 м
        slat, slon = summary["stop_lat"], summary["stop_lon"]
        lat_d = 250.0 / 111_000.0
        lon_d = lat_d / max(0.2, math.cos(math.radians(slat)))
        near_raw = self._query(
            f"""
            SELECT
                gs.stop_id, gs.stop_code, gs.stop_name, gs.stop_lat, gs.stop_lon,
                sa.modes_csv, sa.routes_csv,
                COALESCE(sa.actual_departures_per_hour_peak, 0e0) AS actual_departures_per_hour_peak
            FROM {self._catalog}.gtfs_static.stops gs
            LEFT JOIN {self._dwh("mart_stop_accessibility")} sa
                ON sa.city_id = gs.city_id AND sa.stop_id = gs.stop_id
            WHERE gs.city_id = ?
              AND gs.stop_id <> ?
              AND gs.stop_lat BETWEEN ? AND ?
              AND gs.stop_lon BETWEEN ? AND ?
            """,
            [city_id, stop_id, slat - lat_d, slat + lat_d, slon - lon_d, slon + lon_d],
        )
        nearby_platforms: list[dict[str, Any]] = []
        norm_name = summary["stop_name"].strip().lower()
        for nr in near_raw:
            dist = haversine_m(slon, slat, float(nr["stop_lon"]), float(nr["stop_lat"]))
            if dist > 220.0:
                continue
            same_name = str(nr["stop_name"]).strip().lower() == norm_name
            n_routes = split_csv(nr.get("routes_csv"), natural_routes=True)
            if not same_name and not n_routes:
                continue
            nearby_platforms.append(
                {
                    "stop_id": str(nr["stop_id"]),
                    "stop_code": str(nr["stop_code"]) if nr.get("stop_code") else None,
                    "stop_name": str(nr["stop_name"]),
                    "stop_lat": float(nr["stop_lat"]),
                    "stop_lon": float(nr["stop_lon"]),
                    "distance_m": round(dist),
                    "is_same_name": same_name,
                    "modes": split_csv(nr.get("modes_csv")),
                    "routes": n_routes,
                    "actual_departures_per_hour_peak": round(float(nr.get("actual_departures_per_hour_peak") or 0.0), 1),
                }
            )
        nearby_platforms.sort(key=lambda p: (not p["is_same_name"], p["distance_m"], -p["actual_departures_per_hour_peak"]))

        return {
            "city_id": city_id,
            "data_source": self.data_source_meta,
            "summary": summary,
            "directions": directions,
            "corridors": corridors,
            "mode_breakdown": mode_breakdown,
            "hourly_profile": hourly_profile,
            "nearby_platforms": nearby_platforms[:8],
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
            clauses.append(
                "(LOWER(route_short_name) LIKE ? OR LOWER(from_stop_name) LIKE ? OR LOWER(to_stop_name) LIKE ?)"
            )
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
            FROM {self._dwh("mart_bottleneck_segments")}
            WHERE {where_sql}
            """,
            params,
        )
        sr = stats_rows[0] if stats_rows else {}

        raw = self._query(
            f"""
            SELECT *
            FROM {self._dwh("mart_bottleneck_segments")}
            WHERE {where_sql}
            ORDER BY {safe_sort} {safe_dir} NULLS LAST
            LIMIT {int(limit)}
            """,
            params,
        )
        return {
            "city_id": city_id,
            "data_source": self.data_source_meta,
            "total": int(sr.get("total_cnt") or 0),
            "summary_stats": {
                "chronic_cnt": int(sr.get("chronic_cnt") or 0),
                "erratic_cnt": int(sr.get("erratic_cnt") or 0),
                "avg_median_speed_kmh": float(sr["avg_median_speed_kmh"]) if sr.get("avg_median_speed_kmh") is not None else 0.0,
                "avg_tti": float(sr["avg_tti"]) if sr.get("avg_tti") is not None else 1.0,
                "total_vehicle_delay_hours": float(sr["total_vehicle_delay_hours"]) if sr.get("total_vehicle_delay_hours") is not None else 0.0,
            },
            "items": attach_bottleneck_diagnosis(raw),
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
            FROM {self._dwh("mart_stop_accessibility")}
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
        where_sql, params = self._build_filters(city_id, mode=mode)
        raw = self._query(
            f"SELECT * FROM {self._dwh('mart_operator_sla')} WHERE {where_sql} ORDER BY regularity_pct DESC NULLS LAST",
            params,
        )
        fail_rows = self._query(
            f"""
            SELECT operator_name, transport_mode, COUNT(DISTINCT route_id) AS failing_cnt
            FROM {self._dwh("mart_route_reliability")}
            WHERE {where_sql}
              AND headway_adherence_pct IS NOT NULL
              AND headway_adherence_pct < ?
            GROUP BY operator_name, transport_mode
            """,
            [*params, float(sla_target_pct)],
        )
        fail_map = {(r["operator_name"], r["transport_mode"]): int(r["failing_cnt"]) for r in fail_rows}

        items: list[dict[str, Any]] = []
        for op in raw:
            no_anom = float(op.get("no_anomaly_rate_pct") or 0.0)
            reg = float(op["regularity_pct"]) if op.get("regularity_pct") is not None else no_anom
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
                    "no_anomaly_rate_pct": no_anom,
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
        raw = self._query(f"SELECT * FROM {self._dwh('mart_pipeline_health')} ORDER BY city_id")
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
