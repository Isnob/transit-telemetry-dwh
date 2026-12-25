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

    def test_project_stops_along_track_monotonic_on_spur_and_outliers(self):
        pytest.importorskip("shapely")
        from src.utils import build_track_line, project_stops_along_track

        # Out-and-back spur along the same avenue: (30.30 -> 30.34 -> 30.30)
        spur_line = build_track_line([(30.30, 59.93), (30.34, 59.93), (30.30, 59.9302)])
        ordered_stops = [
            ("s1_out", 30.305, 59.93),
            ("s2_turn", 30.339, 59.93),
            # Extended-corridor stop (~220 m north of return leg, closer to outbound if unconstrained)
            ("s3_wide_station", 30.320, 59.9320),
            # Corrupt GTFS outlier 5 km away — must not drag cursor to 1.0 or break monotonicity
            ("s4_corrupt_gtfs", 30.450, 59.9800),
            ("s5_back", 30.305, 59.9302),
        ]
        projected = project_stops_along_track(spur_line, ordered_stops)
        positions = [pos for _, pos in projected]
        assert len(positions) == 5
        assert all(0.0 <= p <= 1.0 for p in positions)
        assert positions == sorted(positions)
        assert positions[1] == pytest.approx(0.5, abs=0.03)
        assert positions[2] > 0.5
        assert positions[4] > 0.9


class TestDeterministicTripId:
    def test_trip_id_is_positive_and_deterministic(self):
        id1 = make_trip_id("spb", "1699", "v1", 0, 1700000000)
        id2 = make_trip_id("spb", "1699", "v1", 0, 1700000000)
        id3 = make_trip_id("spb", "1699", "v1", 1, 1700000000)
        assert id1 == id2
        assert id1 != id3
        assert 0 < id1 < (1 << 63)
