import pytest

from src.config import (
    BASE_DIR,
    get_db_params,
    get_kafka_config,
    get_lakehouse_config,
    get_trino_config,
    load_cities,
)


class TestLoadCities:
    def test_loads_spb_and_tampere(self):
        cities = load_cities()
        assert {"spb", "tampere"}.issubset(cities.keys())

    def test_spb_config_values(self):
        spb = load_cities()["spb"]
        assert spb.city_id == "spb"
        assert spb.gtfs_rt_params == {
            "bbox": "29.5,59.6,31.0,60.3",
            "transports": "bus,trolley,tram",
        }
        assert spb.ca_file == BASE_DIR / "certs/Russian_Trusted_CA.pem"
        assert spb.gtfs_static_url == "https://transport.orgp.spb.ru/Portal/transport/internalapi/gtfs/feed.zip"

    def test_tampere_optional_defaults(self):
        tampere = load_cities()["tampere"]
        assert tampere.city_id == "tampere"
        assert tampere.gtfs_rt_params == {}
        assert tampere.ca_file is None
        assert tampere.gtfs_static_url == "http://data.itsfactory.fi/journeys/files/gtfs/latest/gtfs_tampere.zip"


class TestEnvConfigLoaders:
    def test_get_db_params_reads_env_and_fails_when_missing(self, monkeypatch):
        monkeypatch.setenv("POSTGRES_HOST", "db-host")
        monkeypatch.setenv("POSTGRES_PORT", "5433")
        monkeypatch.setenv("POSTGRES_USER", "u1")
        monkeypatch.setenv("POSTGRES_PASSWORD", "p1")
        monkeypatch.setenv("POSTGRES_DB", "d1")

        assert get_db_params() == {
            "host": "db-host",
            "port": 5433,
            "user": "u1",
            "password": "p1",
            "dbname": "d1",
        }

        monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
        with pytest.raises(RuntimeError, match="POSTGRES_PASSWORD"):
            get_db_params()

    def test_get_kafka_config_optional_vs_required_dlq(self, monkeypatch):
        monkeypatch.setenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:29092")
        monkeypatch.setenv("KAFKA_TOPIC_POSITIONS", "pos")
        monkeypatch.delenv("KAFKA_TOPIC_DLQ", raising=False)

        cfg = get_kafka_config()
        assert cfg.bootstrap_servers == "kafka:29092"
        assert cfg.topic_positions == "pos"
        assert cfg.topic_dlq is None

        with pytest.raises(RuntimeError, match="KAFKA_TOPIC_DLQ"):
            get_kafka_config(require_dlq=True)

        monkeypatch.setenv("KAFKA_TOPIC_DLQ", "dlq")
        cfg_with_dlq = get_kafka_config(require_dlq=True)
        assert cfg_with_dlq.topic_dlq == "dlq"

    def test_get_lakehouse_config_reads_env_and_fails_when_missing(self, monkeypatch):
        monkeypatch.setenv("MINIO_ENDPOINT", "http://minio:9000")
        monkeypatch.setenv("MINIO_ROOT_USER", "user")
        monkeypatch.setenv("MINIO_ROOT_PASSWORD", "pass")
        monkeypatch.setenv("MINIO_BUCKET", "wh")
        monkeypatch.setenv("ICEBERG_REST_URI", "http://iceberg-rest:8181")
        monkeypatch.setenv("ICEBERG_CATALOG", "iceberg")

        cfg = get_lakehouse_config()
        assert cfg.minio_endpoint == "http://minio:9000"
        assert cfg.iceberg_warehouse == "s3://wh/"
        assert cfg.iceberg_catalog == "iceberg"

        monkeypatch.delenv("ICEBERG_CATALOG", raising=False)
        with pytest.raises(RuntimeError, match="ICEBERG_CATALOG"):
            get_lakehouse_config()

    def test_get_trino_config_reads_env_and_fails_when_missing(self, monkeypatch):
        monkeypatch.setenv("TRINO_HOST", "trino")
        monkeypatch.setenv("TRINO_PORT", "8080")
        monkeypatch.setenv("TRINO_USER", "transit")
        monkeypatch.setenv("TRINO_CATALOG", "iceberg")
        monkeypatch.setenv("TRINO_SCHEMA", "dwh")

        cfg = get_trino_config()
        assert cfg.host == "trino"
        assert cfg.port == 8080
        assert cfg.catalog == "iceberg"
        assert cfg.schema == "dwh"

        monkeypatch.delenv("TRINO_SCHEMA", raising=False)
        with pytest.raises(RuntimeError, match="TRINO_SCHEMA"):
            get_trino_config()
