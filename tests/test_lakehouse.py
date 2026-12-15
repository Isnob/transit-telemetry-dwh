import pytest

from src.lakehouse.geometry import (
    build_track_line,
    haversine_m,
    line_from_wkt,
    linestring_length_m,
    project_point,
)
from src.processing.detect_trips import make_trip_id


class TestLakehouseGeometry:
    def test_haversine_and_linestring_length(self):
        coords = [(30.3000, 59.9300), (30.3100, 59.9300)]
        single = haversine_m(30.3000, 59.9300, 30.3100, 59.9300)
        assert 500 < single < 700
        assert linestring_length_m(coords) == pytest.approx(single)
        assert linestring_length_m([(30.3, 59.93)]) == 0.0

    def test_build_and_wkt_roundtrip(self):
        line = build_track_line([(30.30, 59.93), (30.32, 59.93)])
        parsed = line_from_wkt(line.wkt)
        assert parsed.equals(line)

    def test_project_point_within_and_outside_corridor(self):
        line = build_track_line([(30.30, 59.93), (30.32, 59.93)])
        assert project_point(line, 30.30, 59.93) == pytest.approx(0.0)
        assert project_point(line, 30.31, 59.93) == pytest.approx(0.5)
        assert project_point(line, 30.32, 59.93) == pytest.approx(1.0)
        # Точка далеко от коридора > 0.0015 градуса отбрасывается
        assert project_point(line, 30.31, 59.95, max_dist_deg=0.0015) is None


class TestDeterministicTripId:
    def test_trip_id_is_positive_and_deterministic(self):
        id1 = make_trip_id("spb", "1699", "v1", 0, 1700000000)
        id2 = make_trip_id("spb", "1699", "v1", 0, 1700000000)
        id3 = make_trip_id("spb", "1699", "v1", 1, 1700000000)
        assert id1 == id2
        assert id1 != id3
        assert 0 < id1 < (1 << 63)
