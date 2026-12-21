"""Unit & integration tests for transit reliability math, Trino normalization, and FastAPI endpoints."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from src.api.app import create_app
from src.api.metrics import (
    classify_bottleneck,
    compute_bottleneck_severity,
    compute_ewt_min,
    compute_location_score,
    compute_reliability_breakdown,
    compute_renewal_wait_sec,
    compute_sla_risk_tier,
)
from src.api.repository import (
    RepositoryUnavailableError,
    TrinoAnalyticsRepository,
    _normalize_value,
    parse_wkt_to_latlon,
)


class StubAnalyticsRepository:
    """Минимальный in-memory stub-репозиторий для офлайн-проверки FastAPI-контрактов в pytest."""

    def __init__(self, unavailable: bool = False) -> None:
        self._unavailable = unavailable
        self._meta = {
            "mode": "live_trino",
            "label": "Live · Trino (iceberg.dwh)",
            "catalog": "iceberg",
            "schema_name": "dwh",
        }
        self._routes: dict[str, list[dict[str, Any]]] = {
            "spb": [
                {
                    "city_id": "spb",
                    "route_id": "24",
                    "direction_id": 0,
                    "route_short_name": "24",
                    "route_long_name": "ХАСАНСКАЯ УЛ. — ВАСИЛЬЕВСКИЙ ОСТРОВ",
                    "transport_mode": "bus",
                    "operator_name": "СПб ГУП «Пассажиравтотранс»",
                    "is_circular": False,
                    "is_night": False,
                    "route_color": "#2563EB",
                    "track_length_km": 14.2,
                    "stops_cnt": 28,
                    "completed_trips_cnt": 84,
                    "active_vehicles_cnt": 14,
                    "valid_headways_cnt": 420,
                    "avg_actual_headway_min": 8.4,
                    "median_actual_headway_min": 8.0,
                    "p90_actual_headway_min": 13.2,
                    "avg_scheduled_headway_min": 8.0,
                    "headway_cv": 0.24,
                    "awt_min": 4.9,
                    "swt_min": 4.0,
                    "ewt_min": 0.9,
                    "headway_adherence_pct": 81.5,
                    "bunching_rate_pct": 4.2,
                    "gap_rate_pct": 5.1,
                    "schedule_match_pct": 100.0,
                    "median_trip_duration_min": 46.0,
                    "p90_trip_duration_min": 58.0,
                    "commercial_speed_kmh": 18.5,
                    "score_adherence_component": 81.5,
                    "score_bunching_component": 86.0,
                    "score_gap_component": 79.6,
                    "score_ewt_component": 77.5,
                    "reliability_score": 81.6,
                    "reliability_grade": "B",
                    "confidence_level": "high",
                },
                {
                    "city_id": "spb",
                    "route_id": "8",
                    "direction_id": 0,
                    "route_short_name": "8",
                    "route_long_name": "ХАСАНСКАЯ УЛ. — ЛАДОЖСКИЙ ВОКЗАЛ",
                    "transport_mode": "tram",
                    "operator_name": "ООО «ТКК»",
                    "is_circular": False,
                    "is_night": False,
                    "route_color": "#059669",
                    "track_length_km": 7.1,
                    "stops_cnt": 11,
                    "completed_trips_cnt": 110,
                    "active_vehicles_cnt": 10,
                    "valid_headways_cnt": 510,
                    "avg_actual_headway_min": 5.2,
                    "median_actual_headway_min": 5.0,
                    "p90_actual_headway_min": 7.4,
                    "avg_scheduled_headway_min": 5.0,
                    "headway_cv": 0.14,
                    "awt_min": 2.8,
                    "swt_min": 2.5,
                    "ewt_min": 0.3,
                    "headway_adherence_pct": 91.2,
                    "bunching_rate_pct": 1.1,
                    "gap_rate_pct": 1.5,
                    "schedule_match_pct": 100.0,
                    "median_trip_duration_min": 20.5,
                    "p90_trip_duration_min": 24.0,
                    "commercial_speed_kmh": 20.8,
                    "score_adherence_component": 91.2,
                    "score_bunching_component": 96.3,
                    "score_gap_component": 94.0,
                    "score_ewt_component": 90.0,
                    "reliability_score": 92.9,
                    "reliability_grade": "A",
                    "confidence_level": "high",
                },
            ],
            "tampere": [
                {
                    "city_id": "tampere",
                    "route_id": "3",
                    "direction_id": 0,
                    "route_short_name": "3",
                    "route_long_name": "Hervantajärvi — Santalahti",
                    "transport_mode": "tram",
                    "operator_name": "Nysse",
                    "is_circular": False,
                    "is_night": False,
                    "route_color": "#DC2626",
                    "track_length_km": 11.4,
                    "stops_cnt": 19,
                    "completed_trips_cnt": 60,
                    "active_vehicles_cnt": 8,
                    "valid_headways_cnt": 310,
                    "avg_actual_headway_min": 7.6,
                    "median_actual_headway_min": 7.5,
                    "p90_actual_headway_min": 10.2,
                    "avg_scheduled_headway_min": 7.5,
                    "headway_cv": 0.17,
                    "awt_min": 4.1,
                    "swt_min": 3.75,
                    "ewt_min": 0.35,
                    "headway_adherence_pct": 88.0,
                    "bunching_rate_pct": 2.0,
                    "gap_rate_pct": 2.5,
                    "schedule_match_pct": 100.0,
                    "median_trip_duration_min": 31.0,
                    "p90_trip_duration_min": 35.0,
                    "commercial_speed_kmh": 22.1,
                    "score_adherence_component": 88.0,
                    "score_bunching_component": 93.3,
                    "score_gap_component": 90.0,
                    "score_ewt_component": 90.7,
                    "reliability_score": 90.1,
                    "reliability_grade": "A",
                    "confidence_level": "high",
                }
            ],
        }
        self._bottlenecks: dict[str, list[dict[str, Any]]] = {
            "spb": [
                {
                    "city_id": "spb",
                    "route_id": "24",
                    "route_short_name": "24",
                    "transport_mode": "bus",
                    "operator_name": "СПб ГУП «Пассажиравтотранс»",
                    "direction_id": 0,
                    "from_stop_id": "s1",
                    "from_stop_name": "Площадь Восстания",
                    "from_lat": 59.9311,
                    "from_lon": 30.3609,
                    "from_stop_pos": 0.42,
                    "to_stop_id": "s2",
                    "to_stop_name": "Аничков мост",
                    "to_lat": 59.9331,
                    "to_lon": 30.3435,
                    "to_stop_pos": 0.51,
                    "trips_cnt": 52,
                    "dist_m": 920.0,
                    "free_flow_travel_sec": 120.0,
                    "median_travel_sec": 260.0,
                    "p90_travel_sec": 340.0,
                    "free_flow_speed_kmh": 27.6,
                    "median_speed_kmh": 12.7,
                    "peak_median_speed_kmh": 9.8,
                    "offpeak_median_speed_kmh": 15.2,
                    "delay_sec_per_trip": 140.0,
                    "travel_time_index": 2.17,
                    "buffer_time_index": 0.31,
                    "severity_score": 68.4,
                    "bottleneck_class": "chronic_bottleneck",
                    "is_statistically_reliable": True,
                    "diagnosis": "Хронический затор: медианная скорость 12.7 км/ч, TTI 2.17× (в пик 9.8 км/ч).",
                }
            ],
            "tampere": [],
        }
        self._stops: dict[str, list[dict[str, Any]]] = {
            "spb": [
                {
                    "stop_id": "s1",
                    "stop_name": "Невский проспект",
                    "stop_lat": 59.9343,
                    "stop_lon": 30.3351,
                    "routes_cnt": 6,
                    "modes_csv": "bus,trolley",
                    "routes_csv": "3,7,22,24,27,191",
                    "actual_departures_per_hour_peak": 32.0,
                    "scheduled_departures_per_hour_peak": 36.0,
                    "actual_departures_per_hour_day": 28.0,
                    "stop_ewt_min": 0.85,
                    "stop_adherence_pct": 82.0,
                    "stop_bunching_rate_pct": 5.5,
                }
            ],
            "tampere": [
                {
                    "stop_id": "t1",
                    "stop_name": "Keskustori",
                    "stop_lat": 61.4981,
                    "stop_lon": 23.7608,
                    "routes_cnt": 5,
                    "modes_csv": "bus,tram",
                    "routes_csv": "1,3,2,6,8",
                    "actual_departures_per_hour_peak": 26.0,
                    "scheduled_departures_per_hour_peak": 28.0,
                    "actual_departures_per_hour_day": 22.0,
                    "stop_ewt_min": 0.4,
                    "stop_adherence_pct": 89.0,
                    "stop_bunching_rate_pct": 2.5,
                }
            ],
        }

    def _check_available(self) -> None:
        if self._unavailable:
            raise RepositoryUnavailableError("Trino unavailable")

    def _require_city(self, city_id: str) -> None:
        self._check_available()
        if city_id not in self._routes:
            raise KeyError(f"Unknown city_id: {city_id}")

    @property
    def data_source_meta(self) -> dict[str, Any]:
        return dict(self._meta)

    def list_cities(self) -> list[dict[str, Any]]:
        self._check_available()
        return [
            {
                "city_id": "spb",
                "display_name": "Saint Petersburg",
                "country": "Russia",
                "timezone": "Europe/Moscow",
                "center": {"lat": 59.9343, "lon": 30.3351, "zoom": 12},
                "bbox": {"lat_min": 59.6, "lat_max": 60.2, "lon_min": 29.4, "lon_max": 30.9},
                "modes": ["bus", "tram"],
                "routes_cnt": 2,
                "stops_cnt": 1,
                "landmarks": [{"name": "Невский проспект", "lat": 59.9343, "lon": 30.3351}],
            },
            {
                "city_id": "tampere",
                "display_name": "Tampere",
                "country": "Finland",
                "timezone": "Europe/Helsinki",
                "center": {"lat": 61.4978, "lon": 23.761, "zoom": 13},
                "bbox": {"lat_min": 61.3, "lat_max": 61.7, "lon_min": 23.4, "lon_max": 24.1},
                "modes": ["tram"],
                "routes_cnt": 1,
                "stops_cnt": 1,
                "landmarks": [{"name": "Keskustori", "lat": 61.4981, "lon": 23.7608}],
            },
        ]

    def get_overview(self, city_id: str, mode: str | None = None, day_type: str | None = None) -> dict[str, Any]:
        self._require_city(city_id)
        routes = [r for r in self._routes[city_id] if not mode or r["transport_mode"] == mode]
        return {
            "city_id": city_id,
            "data_source": self.data_source_meta,
            "kpis": {
                "reliability_score": routes[0]["reliability_score"] if routes else 0.0,
                "reliability_grade": routes[0]["reliability_grade"] if routes else "—",
                "awt_min": 4.2,
                "swt_min": 3.5,
                "ewt_min": 0.7,
                "headway_adherence_pct": 85.0,
                "bunching_rate_pct": 3.1,
                "gap_rate_pct": 3.8,
                "commercial_speed_kmh": 19.4,
                "completed_trips_cnt": sum(r["completed_trips_cnt"] for r in routes),
                "active_vehicles_cnt": sum(r["active_vehicles_cnt"] for r in routes),
                "observed_routes_cnt": len(routes),
                "valid_headways_cnt": sum(r["valid_headways_cnt"] for r in routes),
            },
            "hourly_pulse": [
                {
                    "local_hour": 17,
                    "time_band": "evening_peak",
                    "avg_actual_headway_min": 7.5,
                    "avg_scheduled_headway_min": 7.0,
                    "awt_min": 4.3,
                    "swt_min": 3.5,
                    "ewt_min": 0.8,
                    "headway_adherence_pct": 83.2,
                    "bunching_rate_pct": 4.1,
                    "gap_rate_pct": 4.5,
                    "valid_headways_cnt": 120,
                }
            ],
            "mode_comparison": [
                {
                    "transport_mode": routes[0]["transport_mode"],
                    "routes_cnt": len(routes),
                    "completed_trips_cnt": sum(r["completed_trips_cnt"] for r in routes),
                    "active_vehicles_cnt": sum(r["active_vehicles_cnt"] for r in routes),
                    "reliability_score": routes[0]["reliability_score"],
                    "ewt_min": routes[0]["ewt_min"],
                    "headway_adherence_pct": routes[0]["headway_adherence_pct"],
                    "bunching_rate_pct": routes[0]["bunching_rate_pct"],
                    "gap_rate_pct": routes[0]["gap_rate_pct"],
                    "commercial_speed_kmh": routes[0]["commercial_speed_kmh"],
                }
            ]
            if routes
            else [],
            "daily_trend": [
                {
                    "service_date": "2026-12-16",
                    "day_type": day_type or "weekday",
                    "reliability_score": 84.5,
                    "ewt_min": 0.72,
                    "headway_adherence_pct": 85.0,
                    "bunching_rate_pct": 3.1,
                    "gap_rate_pct": 3.8,
                    "completed_trips_cnt": 194,
                    "commercial_speed_kmh": 19.4,
                }
            ],
            "worst_routes": routes,
            "best_routes": list(reversed(routes)),
            "top_bottlenecks": self._bottlenecks[city_id],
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
        items = list(self._routes[city_id])
        if mode:
            items = [r for r in items if r["transport_mode"] == mode]
        if grade:
            items = [r for r in items if r["reliability_grade"] == grade.upper()]
        if operator:
            items = [r for r in items if operator.lower() in r["operator_name"].lower()]
        if direction_id is not None:
            items = [r for r in items if r["direction_id"] == direction_id]
        if search:
            q = search.lower()
            items = [r for r in items if q in r["route_short_name"].lower() or q in r["route_long_name"].lower()]
        items.sort(key=lambda r: float(r.get(sort_by) or 0.0), reverse=(sort_dir == "desc"))
        return {"city_id": city_id, "data_source": self.data_source_meta, "total": len(items), "items": items[:limit]}

    def get_route_detail(self, city_id: str, route_id: str, direction_id: int | None = None) -> dict[str, Any]:
        self._require_city(city_id)
        matches = [r for r in self._routes[city_id] if r["route_id"] == route_id]
        if not matches:
            raise KeyError(f"Route {route_id} not found in {city_id}")
        summary = matches[0]
        return {
            "city_id": city_id,
            "data_source": self.data_source_meta,
            "summary": summary,
            "available_directions": [summary["direction_id"]],
            "track_coords": [[59.9311, 30.3609], [59.9331, 30.3435]],
            "stop_profile": [
                {
                    "stop_id": "s1",
                    "stop_order": 1,
                    "stop_pos": 0.1,
                    "stop_name": "Старт",
                    "stop_lat": 59.9311,
                    "stop_lon": 30.3609,
                    "valid_headways_cnt": 40,
                    "avg_actual_headway_min": 8.1,
                    "avg_scheduled_headway_min": 8.0,
                    "ewt_min": 0.5,
                    "bunching_rate_pct": 2.5,
                    "gap_rate_pct": 3.0,
                    "headway_adherence_pct": 88.0,
                }
            ],
            "hourly_profile": [
                {
                    "local_hour": 17,
                    "time_band": "evening_peak",
                    "avg_actual_headway_min": 8.4,
                    "avg_scheduled_headway_min": 8.0,
                    "awt_min": 4.9,
                    "swt_min": 4.0,
                    "ewt_min": 0.9,
                    "headway_adherence_pct": 81.5,
                    "bunching_rate_pct": 4.2,
                    "gap_rate_pct": 5.1,
                    "valid_headways_cnt": 50,
                }
            ],
            "segments": self._bottlenecks[city_id],
            "headway_distribution": [
                {"bucket": "<0.5x", "label": "Пачка (<0.5×)", "status": "bunched", "count": 10, "share_pct": 5.0},
                {"bucket": "0.5-0.75x", "label": "Раньше (0.5–0.75×)", "status": "early", "count": 15, "share_pct": 7.5},
                {"bucket": "0.75-1.25x", "label": "В норме (0.75–1.25×)", "status": "on_target", "count": 150, "share_pct": 75.0},
                {"bucket": "1.25-1.5x", "label": "Опоздание (1.25–1.5×)", "status": "late", "count": 15, "share_pct": 7.5},
                {"bucket": ">1.5x", "label": "Разрыв (>1.5×)", "status": "gap", "count": 10, "share_pct": 5.0},
            ],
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
        items = [b for b in self._bottlenecks[city_id] if b["trips_cnt"] >= min_trips]
        if mode:
            items = [b for b in items if b["transport_mode"] == mode]
        if bottleneck_class:
            items = [b for b in items if b["bottleneck_class"] == bottleneck_class]
        return {
            "city_id": city_id,
            "data_source": self.data_source_meta,
            "total": len(items),
            "summary_stats": {
                "chronic_cnt": sum(1 for b in items if b["bottleneck_class"] == "chronic_bottleneck"),
                "erratic_cnt": 0,
                "avg_median_speed_kmh": items[0]["median_speed_kmh"] if items else 0.0,
                "avg_tti": items[0]["travel_time_index"] if items else 1.0,
                "total_vehicle_delay_hours": 2.0 if items else 0.0,
            },
            "items": items[:limit],
        }

    def get_location_score(self, city_id: str, lat: float, lon: float, radius_m: int = 500) -> dict[str, Any]:
        self._require_city(city_id)
        result = compute_location_score(lat, lon, radius_m, self._stops[city_id])
        return {
            "city_id": city_id,
            "lat": round(lat, 6),
            "lon": round(lon, 6),
            "radius_m": radius_m,
            "data_source": self.data_source_meta,
            **result,
        }

    def list_operators(self, city_id: str, sla_target_pct: float = 85.0, mode: str | None = None) -> dict[str, Any]:
        self._require_city(city_id)
        routes = [r for r in self._routes[city_id] if not mode or r["transport_mode"] == mode]
        items = []
        for r in routes:
            reg = float(r["headway_adherence_pct"])
            items.append(
                {
                    "city_id": city_id,
                    "operator_name": r["operator_name"],
                    "transport_mode": r["transport_mode"],
                    "routes_cnt": 1,
                    "completed_trips_cnt": r["completed_trips_cnt"],
                    "active_vehicles_cnt": r["active_vehicles_cnt"],
                    "valid_headways_cnt": r["valid_headways_cnt"],
                    "regularity_pct": reg,
                    "no_anomaly_rate_pct": 90.0,
                    "bunching_rate_pct": r["bunching_rate_pct"],
                    "gap_rate_pct": r["gap_rate_pct"],
                    "awt_min": r["awt_min"],
                    "swt_min": r["swt_min"],
                    "ewt_min": r["ewt_min"],
                    "avg_commercial_speed_kmh": r["commercial_speed_kmh"],
                    "avg_reliability_score": r["reliability_score"],
                    "routes_failing_sla_cnt": 1 if reg < sla_target_pct else 0,
                    "sla_gap_pp": round(reg - sla_target_pct, 1),
                    "penalty_risk_tier": compute_sla_risk_tier(reg, sla_target_pct),
                }
            )
        return {"city_id": city_id, "sla_target_pct": sla_target_pct, "data_source": self.data_source_meta, "items": items}

    def get_pipeline_health(self) -> dict[str, Any]:
        self._check_available()
        return {
            "data_source": self.data_source_meta,
            "cities": [
                {
                    "city_id": "spb",
                    "display_name": "Saint Petersburg",
                    "timezone": "Europe/Moscow",
                    "last_ingested_ts": "2026-12-19 19:29:00 UTC",
                    "feed_lag_minutes": 1.2,
                    "total_pings_cnt": 2960854,
                    "pings_24h": 132997,
                    "active_vehicles_1h": 1390,
                    "routes_observed_total": 532,
                    "routes_with_pings_24h": 410,
                    "gtfs_routes_cnt": 548,
                    "gtfs_stops_cnt": 6800,
                    "route_coverage_pct": 97.1,
                    "total_trips_cnt": 3843,
                    "trips_24h": 67,
                    "total_arrivals_cnt": 82560,
                    "arrivals_24h": 1200,
                    "valid_headways_cnt": 63500,
                    "schedule_match_rate_pct": 100.0,
                    "exact_calendar_match_pct": 100.0,
                    "status": "healthy",
                }
            ],
        }


@pytest.fixture(scope="module")
def client() -> TestClient:
    app = create_app(repo=StubAnalyticsRepository())
    return TestClient(app)


class TestTransitMetricsMath:
    def test_renewal_wait_inspection_paradox(self):
        awt_sec = compute_renewal_wait_sec([120, 1080])
        assert awt_sec == pytest.approx(492.0)

        awt, swt, ewt = compute_ewt_min([120, 1080], [600, 600])
        assert awt == pytest.approx(8.2)
        assert swt == pytest.approx(5.0)
        assert ewt == pytest.approx(3.2)

    def test_ewt_uses_matched_subset_only(self):
        awt, swt, ewt = compute_ewt_min([600, 600, 3600], [600, 600, None])
        assert swt == pytest.approx(5.0)
        assert ewt == pytest.approx(0.0)
        assert awt is not None and awt > swt

    def test_reliability_score_bounds_and_grades(self):
        excellent = compute_reliability_breakdown(95.0, 1.0, 1.0, 0.1, 5.0)
        assert excellent["reliability_grade"] == "A"
        assert 90.0 <= float(excellent["reliability_score"]) <= 100.0

        poor = compute_reliability_breakdown(35.0, 28.0, 22.0, 4.5, 5.0)
        assert poor["reliability_grade"] == "F"
        assert 0.0 <= float(poor["reliability_score"]) < 42.0

        no_sched = compute_reliability_breakdown(None, 5.0, 4.0, None, None, headway_cv=0.2)
        assert no_sched["score_adherence_component"] == pytest.approx(80.0)

    def test_bottleneck_classification_and_severity(self):
        assert classify_bottleneck(8.2, 2.1, 0.25) == "chronic_bottleneck"
        assert classify_bottleneck(16.0, 1.2, 0.55) == "erratic_congestion"
        assert classify_bottleneck(13.5, 1.4, 0.20) == "moderate_slowdown"
        assert classify_bottleneck(21.0, 1.1, 0.12) == "free_flow"
        assert 0.0 <= compute_bottleneck_severity(6.0, 2.5, 0.8) <= 100.0
        assert compute_sla_risk_tier(88.0, 85.0) == "low"
        assert compute_sla_risk_tier(62.0, 85.0) == "critical"

    def test_location_score_deduplicates_same_route_stops(self):
        single_stop = [
            {
                "stop_id": "s1",
                "stop_name": "Stop 1",
                "stop_lat": 59.9343,
                "stop_lon": 30.3351,
                "routes_cnt": 1,
                "modes_csv": "bus",
                "routes_csv": "24",
                "actual_departures_per_hour_peak": 6.0,
                "scheduled_departures_per_hour_peak": 6.0,
                "actual_departures_per_hour_day": 5.0,
                "stop_ewt_min": 0.5,
                "stop_adherence_pct": 85.0,
                "stop_bunching_rate_pct": 4.0,
            }
        ]
        two_same_route_stops = [
            *single_stop,
            {
                **single_stop[0],
                "stop_id": "s2",
                "stop_name": "Stop 2 (same route 24)",
                "stop_lat": 59.9360,
                "stop_lon": 30.3351,
            },
        ]
        res_one = compute_location_score(59.9343, 30.3351, 500, single_stop)
        res_two = compute_location_score(59.9343, 30.3351, 500, two_same_route_stops)
        assert res_one["unique_routes_cnt"] == 1
        assert res_two["unique_routes_cnt"] == 1
        assert res_two["effective_actual_veh_per_hour"] == pytest.approx(res_one["effective_actual_veh_per_hour"])

    def test_location_score_empty_area_is_transit_desert(self):
        res = compute_location_score(59.90, 29.10, 500, [])
        assert res["score"] == 0.0
        assert res["tier"] == "Transit Desert"
        assert res["stops_in_radius"] == 0

    def test_parse_wkt_and_decimal_normalization(self):
        coords = parse_wkt_to_latlon("LINESTRING (30.30 59.93, 30.31 59.94, 30.32 59.95)")
        assert coords == [[59.93, 30.3], [59.94, 30.31], [59.95, 30.32]]
        assert parse_wkt_to_latlon(None) == []
        assert _normalize_value(Decimal("74.1")) == pytest.approx(74.1)
        assert isinstance(_normalize_value(Decimal("74.1")), float)


class TestFastAPIEndpoints:
    def test_health_and_cities(self, client: TestClient):
        r = client.get("/api/v1/health")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "ok"
        assert body["data_source"]["mode"] == "live_trino"
        assert {"spb", "tampere"}.issubset(set(body["cities"]))

        rc = client.get("/api/v1/cities")
        assert rc.status_code == 200
        cities = {c["city_id"]: c for c in rc.json()}
        assert "tram" in cities["tampere"]["modes"]

    @pytest.mark.parametrize("city_id", ["spb", "tampere"])
    def test_overview_and_filters(self, client: TestClient, city_id: str):
        r = client.get("/api/v1/overview", params={"city_id": city_id})
        assert r.status_code == 200
        data = r.json()
        assert 0 < data["kpis"]["reliability_score"] <= 100
        assert len(data["hourly_pulse"]) >= 1
        assert len(data["daily_trend"]) >= 1

        r_wknd = client.get("/api/v1/overview", params={"city_id": city_id, "mode": "tram", "day_type": "weekend"})
        assert r_wknd.status_code == 200

    def test_routes_list_and_deep_dive(self, client: TestClient):
        r = client.get("/api/v1/routes", params={"city_id": "spb", "sort_by": "reliability_score", "sort_dir": "desc"})
        assert r.status_code == 200
        items = r.json()["items"]
        assert len(items) == 2
        assert items[0]["reliability_score"] >= items[-1]["reliability_score"]

        rd = client.get(f"/api/v1/routes/{items[0]['route_id']}", params={"city_id": "spb"})
        assert rd.status_code == 200
        detail = rd.json()
        assert len(detail["track_coords"]) >= 2
        assert len(detail["headway_distribution"]) == 5
        assert client.get("/api/v1/routes/nonexistent_999", params={"city_id": "spb"}).status_code == 404

    def test_bottlenecks_and_operators(self, client: TestClient):
        rb = client.get("/api/v1/bottlenecks", params={"city_id": "spb", "min_trips": 5})
        assert rb.status_code == 200
        assert rb.json()["total"] == 1

        ro80 = client.get("/api/v1/operators", params={"city_id": "spb", "sla_target_pct": 80})
        ro95 = client.get("/api/v1/operators", params={"city_id": "spb", "sla_target_pct": 95})
        assert ro80.status_code == 200 and ro95.status_code == 200
        fail80 = sum(o["routes_failing_sla_cnt"] for o in ro80.json()["items"])
        fail95 = sum(o["routes_failing_sla_cnt"] for o in ro95.json()["items"])
        assert fail95 >= fail80

    def test_location_score_and_desert(self, client: TestClient):
        nevsky = client.get(
            "/api/v1/location-score",
            params={"city_id": "spb", "lat": 59.9341, "lon": 30.3335, "radius_m": 500},
        )
        assert nevsky.status_code == 200
        assert nevsky.json()["stops_in_radius"] == 1

        water = client.get(
            "/api/v1/location-score",
            params={"city_id": "spb", "lat": 59.96, "lon": 29.50, "radius_m": 400},
        )
        assert water.status_code == 200
        assert water.json()["tier"] == "Transit Desert"

    def test_pipeline_health_unknown_city_and_503(self, client: TestClient):
        ph = client.get("/api/v1/pipeline-health")
        assert ph.status_code == 200
        assert ph.json()["cities"][0]["total_pings_cnt"] == 2960854
        assert client.get("/api/v1/overview", params={"city_id": "mars"}).status_code == 404

        down_client = TestClient(create_app(repo=StubAnalyticsRepository(unavailable=True)))
        assert down_client.get("/api/v1/health").status_code == 503


class TestTrinoRepositorySQLAndCache:
    def test_cache_is_bounded_ttl_and_locked(self):
        repo = TrinoAnalyticsRepository(
            host="localhost",
            port=8081,
            user="transit",
            cache_ttl_sec=60,
            cache_maxsize=2,
        )
        assert hasattr(repo, "_cache_lock")
        with repo._cache_lock:
            repo._cache[("q1", ())] = [{"v": 1}]
            repo._cache[("q2", ())] = [{"v": 2}]
            repo._cache[("q3", ())] = [{"v": 3}]
            assert len(repo._cache) <= 2
            assert repo._cache.get(("q3", ())) == [{"v": 3}]

    def test_list_cities_merges_route_reliability_queries(self, monkeypatch: pytest.MonkeyPatch):
        repo = TrinoAnalyticsRepository(host="localhost", port=8081, user="transit")
        executed_sql: list[str] = []

        def fake_query(sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
            executed_sql.append(sql)
            if "mart_route_reliability" in sql:
                return [{"city_id": "spb", "modes": ["tram", "bus"], "routes_cnt": 350}]
            if "mart_stop_accessibility" in sql:
                return [{"city_id": "spb", "stops_cnt": 5400}]
            return []

        monkeypatch.setattr(repo, "_query", fake_query)
        cities = {c["city_id"]: c for c in repo.list_cities()}
        assert len(executed_sql) == 2
        assert "array_agg(DISTINCT transport_mode)" in executed_sql[0]
        assert "COUNT(DISTINCT route_id)" in executed_sql[0]
        assert cities["spb"]["modes"] == ["bus", "tram"]
        assert cities["spb"]["routes_cnt"] == 350
        assert cities["spb"]["stops_cnt"] == 5400

    def test_get_overview_avoids_variance_mixing_and_limit_600(self, monkeypatch: pytest.MonkeyPatch):
        repo = TrinoAnalyticsRepository(host="localhost", port=8081, user="transit")
        executed_sql: list[str] = []

        def fake_query(sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
            executed_sql.append(sql)
            if "observed_routes_cnt" in sql:
                return [
                    {
                        "valid_headways_cnt": 1000,
                        "completed_trips_cnt": 200,
                        "observed_routes_cnt": 450,
                        "awt_min": 6.0,
                        "swt_min": 5.0,
                        "ewt_min": 1.0,
                        "headway_adherence_pct": 80.0,
                        "bunching_rate_pct": 5.0,
                        "gap_rate_pct": 6.0,
                        "commercial_speed_kmh": 20.5,
                    }
                ]
            if "COUNT(DISTINCT vehicle_id)" in sql and "GROUP BY transport_mode" not in sql:
                return [{"veh_cnt": 500}]
            if "ROW_NUMBER() OVER" in sql:
                return [
                    {"route_id": "10", "reliability_score": 95.0, "_rn": 1},
                ]
            return []

        monkeypatch.setattr(repo, "_query", fake_query)
        res = repo.get_overview("spb")
        assert res["kpis"]["observed_routes_cnt"] == 450
        assert all("LIMIT 600" not in q for q in executed_sql)

        timeline_queries = [q for q in executed_sql if "per_route_hour" in q]
        assert len(timeline_queries) == 1
        assert "GROUP BY route_id, direction_id, service_date, local_hour" in timeline_queries[0]
        assert "GROUP BY service_date, local_hour" in timeline_queries[0]

        ranked_queries = [q for q in executed_sql if "ROW_NUMBER() OVER" in q]
        assert len(ranked_queries) == 2
        assert all("_rn" not in r for r in res["worst_routes"])
        assert all("_rn" not in r for r in res["best_routes"])

    def test_list_bottlenecks_computes_unbounded_summary_stats_in_sql(self, monkeypatch: pytest.MonkeyPatch):
        repo = TrinoAnalyticsRepository(host="localhost", port=8081, user="transit")
        executed_sql: list[str] = []

        def fake_query(sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
            executed_sql.append(sql)
            if "COUNT_IF(bottleneck_class = 'chronic_bottleneck')" in sql:
                return [
                    {
                        "total_cnt": 25250,
                        "chronic_cnt": 4100,
                        "erratic_cnt": 1200,
                        "avg_median_speed_kmh": 14.3,
                        "avg_tti": 1.62,
                        "total_vehicle_delay_hours": 912.5,
                    }
                ]
            return [
                {
                    "bottleneck_class": "chronic_bottleneck",
                    "median_speed_kmh": 8.0,
                    "travel_time_index": 2.4,
                    "buffer_time_index": 0.25,
                    "delay_sec_per_trip": 90.0,
                    "trips_cnt": 20,
                }
            ]

        monkeypatch.setattr(repo, "_query", fake_query)
        res = repo.list_bottlenecks("spb", limit=120)
        assert len(executed_sql) == 2
        assert "LIMIT" not in executed_sql[0]
        assert "LIMIT 120" in executed_sql[1]
        assert res["total"] == 25250
        assert res["summary_stats"] == {
            "chronic_cnt": 4100,
            "erratic_cnt": 1200,
            "avg_median_speed_kmh": 14.3,
            "avg_tti": 1.62,
            "total_vehicle_delay_hours": 912.5,
        }

    def test_get_route_detail_uses_configured_schema_for_route_tracks(self, monkeypatch: pytest.MonkeyPatch):
        repo = TrinoAnalyticsRepository(host="localhost", port=8081, user="transit", schema="dwh_custom")
        executed_sql: list[str] = []

        def fake_query(sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
            executed_sql.append(sql)
            if "mart_route_reliability" in sql:
                return [{"route_id": "24", "direction_id": 0}]
            if "route_tracks" in sql:
                return [{"wkt": "LINESTRING (30.30 59.93, 30.31 59.94)"}]
            return []

        monkeypatch.setattr(repo, "_query", fake_query)
        detail = repo.get_route_detail("spb", "24")
        track_queries = [q for q in executed_sql if "route_tracks" in q]
        assert len(track_queries) == 1
        assert "iceberg.dwh_custom.route_tracks" in track_queries[0]
        assert ".silver.route_tracks" not in track_queries[0]
        assert len(detail["track_coords"]) == 2
