from src.detect_arrivals import (
    RouteStop,
    StopArrival,
    TripRow,
    interpolate_arrivals,
)
from src.detect_trips import DirectionTracker, min_trip_sec_for_length


def _make_trip() -> TripRow:
    return TripRow(
        trip_id=1,
        city_id="spb",
        route_id="1699",
        vehicle_id="v1",
        direction_id=0,
    )


class TestMinTripSecForLength:
    def test_uses_floor_for_short_route(self):
        assert min_trip_sec_for_length(1000.0) == 180

    def test_scales_with_length_for_long_route(self):
        assert min_trip_sec_for_length(18000.0) == 1000


class TestDirectionTracker:
    def test_full_valid_trip_emits_and_resets(self):
        tracker = DirectionTracker(min_trip_sec=180)
        positions = [0.01, 0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.84, 0.96]

        results = [tracker.process_point(1000 + i * 30, pos) for i, pos in enumerate(positions)]

        assert results[:-1] == [None] * (len(positions) - 1)
        assert results[-1] == (1000, 1270)
        assert tracker.start_ts is None

    def test_terminal_hysteresis_moves_start_ts_forward(self):
        tracker = DirectionTracker(min_trip_sec=180)
        assert tracker.process_point(1000, 0.00) is None
        assert tracker.process_point(1020, 0.02) is None
        assert tracker.process_point(1040, 0.03) is None
        assert tracker.start_ts == 1040

    def test_ignores_gps_teleport_without_breaking_trip(self):
        tracker = DirectionTracker(min_trip_sec=180)
        assert tracker.process_point(1000, 0.01) is None
        assert tracker.process_point(1030, 0.10) is None
        # Скачок > 0.15 за 20 сек — должен быть проигнорирован
        assert tracker.process_point(1050, 0.98) is None
        assert tracker.start_ts == 1000
        assert tracker.prev_pos == 0.10

        # Продолжаем нормальный рейс
        for i, pos in enumerate([0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.84, 0.96], start=1):
            finished = tracker.process_point(1050 + i * 30, pos)
            if pos < 0.95:
                assert finished is None
            else:
                assert finished == (1000, 1050 + i * 30)

    def test_silence_gap_resets_trip(self):
        tracker = DirectionTracker(min_trip_sec=180)
        assert tracker.process_point(1000, 0.01) is None
        assert tracker.process_point(1030, 0.15) is None
        assert tracker.process_point(2300, 0.96) is None
        assert tracker.start_ts is None

    def test_rejects_too_short_duration(self):
        tracker = DirectionTracker(min_trip_sec=500)
        positions = [0.01, 0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.84, 0.96]
        results = [tracker.process_point(1000 + i * 20, pos) for i, pos in enumerate(positions)]
        assert all(r is None for r in results)

    def test_rejects_too_few_points(self):
        tracker = DirectionTracker(min_trip_sec=180)
        points = [(1000, 0.01), (1050, 0.15), (1100, 0.30), (1150, 0.45), (1200, 0.60), (1250, 0.75), (1300, 0.96)]
        results = [tracker.process_point(ts, pos) for ts, pos in points]
        assert all(r is None for r in results)

    def test_circular_route_wrap_around_emits_trip_and_starts_next_loop(self):
        tracker = DirectionTracker(min_trip_sec=180, is_circular=True)
        # Автобус на кольце доходит до 0.92 и на общей конечной Shapely проецирует его в 0.01
        positions = [0.01, 0.12, 0.24, 0.36, 0.48, 0.60, 0.72, 0.84, 0.92, 0.01]
        results = [tracker.process_point(1000 + i * 30, pos) for i, pos in enumerate(positions)]

        assert results[:-1] == [None] * (len(positions) - 1)
        assert results[-1] == (1000, 1270)
        # Сразу открыт новый цикл от 1270, и повторный джиттер у 0.02 не даёт дубля
        assert tracker.start_ts == 1270
        assert tracker.process_point(1290, 0.02) is None
        assert tracker.start_ts == 1290

    def test_circular_route_still_rejects_early_teleport(self):
        tracker = DirectionTracker(min_trip_sec=180, is_circular=True)
        assert tracker.process_point(1000, 0.01) is None
        assert tracker.process_point(1020, 0.15) is None
        # Телепорт 0.15 -> 0.92 за 20 сек должен быть проигнорирован даже на кольцевом маршруте
        assert tracker.process_point(1040, 0.92) is None
        assert tracker.prev_pos == 0.15
        assert tracker.max_pos_in_trip == 0.15

    def test_circular_route_rejects_excessive_wrap_teleport(self):
        tracker = DirectionTracker(min_trip_sec=180, is_circular=True)
        positions = [0.01, 0.12, 0.24, 0.36, 0.48, 0.60, 0.72, 0.84, 0.86]
        for i, pos in enumerate(positions):
            assert tracker.process_point(1000 + i * 30, pos) is None
        # Скачок 0.86 -> 0.04 за 20 сек (18% кольца > MAX_JUMP_POS=15%) — телепорт, а не реальный финиш
        assert tracker.process_point(1260, 0.04) is None
        assert tracker.prev_pos == 0.86
        # А плавный доезд 0.94 -> 0.01 (7% кольца) корректно завершает круг
        assert tracker.process_point(1290, 0.94) is None
        assert tracker.process_point(1320, 0.01) == (1000, 1320)


class TestInterpolateArrivals:
    def test_linear_interpolation_single_and_multiple_stops(self):
        trip = _make_trip()
        pings = [(1000, 0.10), (1100, 0.20), (1200, 0.34)]
        stops = [
            RouteStop("s1", 0.15),
            RouteStop("s2", 0.27),
            RouteStop("s3", 0.34),
        ]

        arrivals = interpolate_arrivals(trip, pings, stops)

        assert arrivals == [
            StopArrival("spb", 1, "1699", 0, "v1", "s1", 1050),
            StopArrival("spb", 1, "1699", 0, "v1", "s2", 1150),
            StopArrival("spb", 1, "1699", 0, "v1", "s3", 1200),
        ]

    def test_skips_stops_before_first_ping(self):
        trip = _make_trip()
        pings = [(1000, 0.25), (1100, 0.35)]
        stops = [RouteStop("s0", 0.10), RouteStop("s1", 0.30)]

        arrivals = interpolate_arrivals(trip, pings, stops)

        assert [a.stop_id for a in arrivals] == ["s1"]
        assert arrivals[0].arrival_ts == 1050

    def test_skips_teleport_jump(self):
        trip = _make_trip()
        pings = [(1000, 0.10), (1020, 0.90), (1100, 0.20)]
        stops = [RouteStop("s1", 0.15), RouteStop("s2", 0.50)]

        arrivals = interpolate_arrivals(trip, pings, stops)

        assert arrivals == [StopArrival("spb", 1, "1699", 0, "v1", "s1", 1050)]

    def test_edge_cases_return_empty(self):
        trip = _make_trip()
        assert interpolate_arrivals(trip, [], [RouteStop("s1", 0.2)]) == []
        assert interpolate_arrivals(trip, [(1000, 0.1)], [RouteStop("s1", 0.2)]) == []
        assert interpolate_arrivals(trip, [(1000, 0.1), (1100, 0.5)], []) == []

    def test_circular_wrap_interpolates_late_stops(self):
        trip = _make_trip()
        pings = [(1000, 0.80), (1060, 0.92), (1120, 0.02)]
        stops = [RouteStop("s_pre", 0.86), RouteStop("s_end", 0.97)]

        arrivals = interpolate_arrivals(trip, pings, stops, is_circular=True)

        assert [a.stop_id for a in arrivals] == ["s_pre", "s_end"]
        assert arrivals[0].arrival_ts == 1030
        assert arrivals[1].arrival_ts == 1090
