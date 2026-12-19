import ssl

from src.config import load_cities
from src.produce_vehicles import build_ssl_verify, validate_ping

NOW_TS = 1_700_000_000
CITIES = load_cities()
SPB_CITY = CITIES["spb"]
TAMPERE_CITY = CITIES["tampere"]


def _valid_ping(**overrides) -> dict:
    payload = {
        "city_id": "spb",
        "vehicle_id": "v1",
        "route_id": "1699",
        "trip_id": None,
        "lat": 59.9343,
        "lon": 30.3351,
        "speed": 10.5,
        "event_ts": NOW_TS - 30,
        "ingested_at": NOW_TS,
    }
    payload.update(overrides)
    return payload


class TestValidatePing:
    def test_valid_ping_returns_none(self):
        assert validate_ping(_valid_ping(), NOW_TS, SPB_CITY["bbox"]) is None

    def test_missing_vehicle_id(self):
        assert validate_ping(_valid_ping(vehicle_id=None), NOW_TS, SPB_CITY["bbox"]) == "missing_ids"
        assert validate_ping(_valid_ping(vehicle_id=""), NOW_TS, SPB_CITY["bbox"]) == "missing_ids"

    def test_missing_route_id(self):
        assert validate_ping(_valid_ping(route_id=None), NOW_TS, SPB_CITY["bbox"]) == "missing_ids"
        assert validate_ping(_valid_ping(route_id=""), NOW_TS, SPB_CITY["bbox"]) == "missing_ids"

    def test_out_of_bbox(self):
        assert validate_ping(_valid_ping(lat=55.75, lon=37.61), NOW_TS, SPB_CITY["bbox"]) == "out_of_bbox"
        assert validate_ping(_valid_ping(lat=59.93, lon=28.0), NOW_TS, SPB_CITY["bbox"]) == "out_of_bbox"
        assert validate_ping(_valid_ping(lat=None), NOW_TS, SPB_CITY["bbox"]) == "out_of_bbox"
        assert validate_ping(_valid_ping(lon=None), NOW_TS, SPB_CITY["bbox"]) == "out_of_bbox"

    def test_tampere_bbox_validation(self):
        assert validate_ping(_valid_ping(city_id="tampere", lat=61.4978, lon=23.7610), NOW_TS, TAMPERE_CITY["bbox"]) is None
        assert validate_ping(_valid_ping(lat=59.9343, lon=30.3351), NOW_TS, TAMPERE_CITY["bbox"]) == "out_of_bbox"

    def test_invalid_speed(self):
        assert validate_ping(_valid_ping(speed=-1.0), NOW_TS, SPB_CITY["bbox"]) == "invalid_speed"
        assert validate_ping(_valid_ping(speed=50.0), NOW_TS, SPB_CITY["bbox"]) == "invalid_speed"

    def test_none_speed_is_allowed(self):
        assert validate_ping(_valid_ping(speed=None), NOW_TS, SPB_CITY["bbox"]) is None

    def test_invalid_timestamp(self):
        assert validate_ping(_valid_ping(event_ts=0), NOW_TS, SPB_CITY["bbox"]) == "invalid_timestamp"
        assert validate_ping(_valid_ping(event_ts=None), NOW_TS, SPB_CITY["bbox"]) == "invalid_timestamp"
        assert validate_ping(_valid_ping(event_ts=NOW_TS - 3601), NOW_TS, SPB_CITY["bbox"]) == "invalid_timestamp"
        assert validate_ping(_valid_ping(event_ts=NOW_TS + 301), NOW_TS, SPB_CITY["bbox"]) == "invalid_timestamp"


class TestBuildSslVerify:
    def test_spb_uses_custom_ca_context(self):
        assert isinstance(build_ssl_verify(SPB_CITY), ssl.SSLContext)

    def test_tampere_uses_default_verify(self):
        assert build_ssl_verify(TAMPERE_CITY) is True
