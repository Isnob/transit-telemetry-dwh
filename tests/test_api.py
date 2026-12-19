"""Unit & integration tests for transit reliability math and FastAPI endpoints."""

from __future__ import annotations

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
from src.api.repository import DemoAnalyticsRepository, parse_wkt_to_latlon


@pytest.fixture(scope="module")
def client() -> TestClient:
    repo = DemoAnalyticsRepository()
    app = create_app(repo=repo)
    return TestClient(app)


class TestTransitMetricsMath:
    def test_renewal_wait_inspection_paradox(self):
        # 2 min (120s) + 18 min (1080s): mean = 10 min, но AWT = (120^2 + 1080^2) / (2 * 1200) = 492s = 8.2 min
        awt_sec = compute_renewal_wait_sec([120, 1080])
        assert awt_sec == pytest.approx(492.0)

        awt, swt, ewt = compute_ewt_min([120, 1080], [600, 600])
        assert awt == pytest.approx(8.2)
        assert swt == pytest.approx(5.0)
        assert ewt == pytest.approx(3.2)

    def test_ewt_uses_matched_subset_only(self):
        # Нематченные (None) наблюдения не искажают EWT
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

        # Без расписания используется fallback через headway_cv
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
        # Две соседние остановки ОДНОГО И ТОГО ЖЕ маршрута 24 в радиусе 500м не должны удваивать его частоту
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

    def test_parse_wkt_to_latlon(self):
        coords = parse_wkt_to_latlon("LINESTRING (30.30 59.93, 30.31 59.94, 30.32 59.95)")
        assert coords == [[59.93, 30.3], [59.94, 30.31], [59.95, 30.32]]
        assert parse_wkt_to_latlon(None) == []


class TestFastAPIEndpoints:
    def test_health_and_cities(self, client: TestClient):
        r = client.get("/api/v1/health")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "ok"
        assert body["data_source"]["mode"] == "demo_snapshot"
        assert {"spb", "tampere"}.issubset(set(body["cities"]))

        rc = client.get("/api/v1/cities")
        assert rc.status_code == 200
        cities = {c["city_id"]: c for c in rc.json()}
        assert cities["spb"]["stops_cnt"] > 5000
        assert cities["tampere"]["stops_cnt"] > 2000
        assert "tram" in cities["tampere"]["modes"]

    @pytest.mark.parametrize("city_id", ["spb", "tampere"])
    def test_overview_and_filters(self, client: TestClient, city_id: str):
        r = client.get("/api/v1/overview", params={"city_id": city_id})
        assert r.status_code == 200
        data = r.json()
        assert 0 < data["kpis"]["reliability_score"] <= 100
        assert len(data["hourly_pulse"]) >= 12
        assert len(data["daily_trend"]) == 14
        assert len(data["worst_routes"]) > 0
        assert len(data["top_bottlenecks"]) > 0

        r_wknd = client.get("/api/v1/overview", params={"city_id": city_id, "mode": "tram", "day_type": "weekend"})
        assert r_wknd.status_code == 200
        assert r_wknd.json()["kpis"]["reliability_score"] > 0

    def test_routes_list_and_deep_dive(self, client: TestClient):
        r = client.get("/api/v1/routes", params={"city_id": "spb", "mode": "tram", "sort_by": "reliability_score", "sort_dir": "desc"})
        assert r.status_code == 200
        items = r.json()["items"]
        assert len(items) >= 4
        assert items[0]["reliability_score"] >= items[-1]["reliability_score"]

        first_id = items[0]["route_id"]
        rd = client.get(f"/api/v1/routes/{first_id}", params={"city_id": "spb"})
        assert rd.status_code == 200
        detail = rd.json()
        assert len(detail["track_coords"]) >= 10
        assert len(detail["stop_profile"]) >= 4
        assert len(detail["hourly_profile"]) >= 12
        assert len(detail["headway_distribution"]) == 5

        assert client.get("/api/v1/routes/nonexistent_999", params={"city_id": "spb"}).status_code == 404

    def test_bottlenecks_and_operators(self, client: TestClient):
        rb = client.get("/api/v1/bottlenecks", params={"city_id": "spb", "min_trips": 5})
        assert rb.status_code == 200
        bdata = rb.json()
        assert bdata["total"] > 20
        assert bdata["items"][0]["diagnosis"]

        ro80 = client.get("/api/v1/operators", params={"city_id": "spb", "sla_target_pct": 80})
        ro95 = client.get("/api/v1/operators", params={"city_id": "spb", "sla_target_pct": 95})
        assert ro80.status_code == 200 and ro95.status_code == 200
        # При более жёстком SLA (95%) суммарное число проблемных маршрутов не может быть меньше, чем при 80%
        fail80 = sum(o["routes_failing_sla_cnt"] for o in ro80.json()["items"])
        fail95 = sum(o["routes_failing_sla_cnt"] for o in ro95.json()["items"])
        assert fail95 >= fail80

    def test_location_score_real_landmarks_and_desert(self, client: TestClient):
        # Невский проспект (СПб) — высокий транспортный узел
        nevsky = client.get(
            "/api/v1/location-score",
            params={"city_id": "spb", "lat": 59.9341, "lon": 30.3335, "radius_m": 500},
        )
        assert nevsky.status_code == 200
        ndata = nevsky.json()
        assert ndata["stops_in_radius"] >= 5
        assert ndata["score"] >= 60.0
        assert ndata["nearest_stop_walk_min"] is not None

        # Keskustori (Tampere) — центр города с трамваями и автобусами
        keskustori = client.get(
            "/api/v1/location-score",
            params={"city_id": "tampere", "lat": 61.4981, "lon": 23.7608, "radius_m": 500},
        )
        assert keskustori.status_code == 200
        kdata = keskustori.json()
        assert kdata["stops_in_radius"] >= 5
        assert "tram" in kdata["modes_available"]

        # Финский залив — 0 остановок -> Transit Desert
        water = client.get(
            "/api/v1/location-score",
            params={"city_id": "spb", "lat": 59.96, "lon": 29.50, "radius_m": 400},
        )
        assert water.status_code == 200
        assert water.json()["tier"] == "Transit Desert"

    def test_pipeline_health_and_unknown_city(self, client: TestClient):
        ph = client.get("/api/v1/pipeline-health")
        assert ph.status_code == 200
        assert len(ph.json()["cities"]) == 2
        assert client.get("/api/v1/overview", params={"city_id": "mars"}).status_code == 404
