import pytest

from src.config import BASE_DIR, env, load_cities


class TestLoadCities:
    def test_loads_spb_and_tampere(self):
        cities = load_cities()
        assert {"spb", "tampere"}.issubset(cities.keys())

    def test_spb_config_values(self):
        spb = load_cities()["spb"]
        assert spb["city_id"] == "spb"
        assert spb["gtfs_rt_params"] == {
            "bbox": "29.5,59.6,31.0,60.3",
            "transports": "bus,trolley,tram",
        }
        assert spb["ca_file"] == BASE_DIR / "certs/Russian_Trusted_CA.pem"
        assert spb["gtfs_static_url"] == "https://transport.orgp.spb.ru/Portal/transport/internalapi/gtfs/feed.zip"

    def test_tampere_optional_defaults(self):
        tampere = load_cities()["tampere"]
        assert tampere["city_id"] == "tampere"
        assert tampere["gtfs_rt_params"] == {}
        assert tampere["ca_file"] is None
        assert tampere["gtfs_static_url"] == "http://data.itsfactory.fi/journeys/files/gtfs/latest/gtfs_tampere.zip"


class TestEnvHelper:
    def test_returns_env_value(self, monkeypatch):
        monkeypatch.setenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:29092")
        assert env("KAFKA_BOOTSTRAP_SERVERS") == "kafka:29092"

    def test_missing_env_raises_key_error(self, monkeypatch):
        monkeypatch.delenv("ICEBERG_CATALOG", raising=False)
        with pytest.raises(KeyError, match="ICEBERG_CATALOG"):
            env("ICEBERG_CATALOG")
