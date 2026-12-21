import pytest

from src.detect_trips import make_trip_id


class TestLakehouseGeometry:
    def test_haversine_and_linestring_length(self):
        pytest.importorskip("shapely")
        from src.utils import haversine_m, linestring_length_m

        coords = [(30.3000, 59.9300), (30.3100, 59.9300)]
        single = haversine_m(30.3000, 59.9300, 30.3100, 59.9300)
        assert 500 < single < 700
        assert linestring_length_m(coords) == pytest.approx(single)
        assert linestring_length_m([(30.3, 59.93)]) == 0.0

    def test_build_and_wkt_roundtrip(self):
        pytest.importorskip("shapely")
        from src.utils import build_track_line, line_from_wkt

        line = build_track_line([(30.30, 59.93), (30.32, 59.93)])
        parsed = line_from_wkt(line.wkt)
        assert parsed.equals(line)

    def test_project_point_within_and_outside_corridor(self):
        pytest.importorskip("shapely")
        from src.utils import build_track_line, project_point

        line = build_track_line([(30.30, 59.93), (30.32, 59.93)])
        assert project_point(line, 30.30, 59.93) == pytest.approx(0.0)
        assert project_point(line, 30.31, 59.93) == pytest.approx(0.5)
        assert project_point(line, 30.32, 59.93) == pytest.approx(1.0)
        assert project_point(line, 30.31, 59.95, max_dist_deg=0.0015) is None

    def test_is_closed_loop_detection(self):
        pytest.importorskip("shapely")
        from src.utils import build_track_line, is_closed_loop

        linear = build_track_line([(30.30, 59.93), (30.35, 59.93), (30.40, 59.93)])
        loop = build_track_line([(30.30, 59.93), (30.32, 59.94), (30.3005, 59.9302)])
        assert is_closed_loop(linear) is False
        assert is_closed_loop(loop) is True


class TestDeterministicTripId:
    def test_trip_id_is_positive_and_deterministic(self):
        id1 = make_trip_id("spb", "1699", "v1", 0, 1700000000)
        id2 = make_trip_id("spb", "1699", "v1", 0, 1700000000)
        id3 = make_trip_id("spb", "1699", "v1", 1, 1700000000)
        assert id1 == id2
        assert id1 != id3
        assert 0 < id1 < (1 << 63)
