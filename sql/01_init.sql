CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE IF NOT EXISTS cities (
    city_id VARCHAR PRIMARY KEY,
    timezone VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS agencies (
    city_id VARCHAR NOT NULL DEFAULT 'spb',
    agency_id VARCHAR NOT NULL,
    agency_name VARCHAR,
    agency_url TEXT,
    agency_phone VARCHAR,
    agency_timezone VARCHAR,
    PRIMARY KEY (city_id, agency_id)
);

CREATE TABLE IF NOT EXISTS calendar (
    city_id VARCHAR NOT NULL DEFAULT 'spb',
    service_id VARCHAR NOT NULL,
    monday SMALLINT,
    tuesday SMALLINT,
    wednesday SMALLINT,
    thursday SMALLINT,
    friday SMALLINT,
    saturday SMALLINT,
    sunday SMALLINT,
    start_date VARCHAR,
    end_date VARCHAR,
    service_name VARCHAR,
    PRIMARY KEY (city_id, service_id)
);

CREATE TABLE IF NOT EXISTS calendar_dates (
    city_id VARCHAR NOT NULL DEFAULT 'spb',
    service_id VARCHAR NOT NULL,
    date VARCHAR NOT NULL,
    exception_type SMALLINT,
    PRIMARY KEY (city_id, service_id, date)
);

CREATE TABLE IF NOT EXISTS routes (
    city_id VARCHAR NOT NULL DEFAULT 'spb',
    route_id VARCHAR NOT NULL,
    agency_id VARCHAR,
    route_short_name VARCHAR,
    route_long_name VARCHAR,
    route_type SMALLINT,
    transport_type VARCHAR,
    circular SMALLINT,
    urban SMALLINT,
    night SMALLINT,
    PRIMARY KEY (city_id, route_id)
);

CREATE TABLE IF NOT EXISTS stops (
    city_id VARCHAR NOT NULL DEFAULT 'spb',
    stop_id VARCHAR NOT NULL,
    stop_code VARCHAR,
    stop_name VARCHAR,
    stop_lat DOUBLE PRECISION,
    stop_lon DOUBLE PRECISION,
    location_type SMALLINT,
    wheelchair_boarding SMALLINT,
    transport_type VARCHAR,
    geom GEOGRAPHY(POINT, 4326),
    PRIMARY KEY (city_id, stop_id)
);

CREATE TABLE IF NOT EXISTS trips (
    city_id VARCHAR NOT NULL DEFAULT 'spb',
    route_id VARCHAR,
    service_id VARCHAR,
    trip_id VARCHAR NOT NULL,
    direction_id SMALLINT,
    shape_id VARCHAR,
    PRIMARY KEY (city_id, trip_id)
);

CREATE TABLE IF NOT EXISTS stop_times (
    city_id VARCHAR NOT NULL DEFAULT 'spb',
    trip_id VARCHAR,
    arrival_time VARCHAR,
    departure_time VARCHAR,
    stop_id VARCHAR,
    stop_sequence INTEGER,
    shape_id VARCHAR,
    shape_dist_traveled DOUBLE PRECISION
);

CREATE TABLE IF NOT EXISTS frequencies (
    city_id VARCHAR NOT NULL DEFAULT 'spb',
    trip_id VARCHAR,
    start_time VARCHAR,
    end_time VARCHAR,
    headway_secs INTEGER,
    exact_times SMALLINT
);

CREATE TABLE IF NOT EXISTS shapes (
    city_id VARCHAR NOT NULL DEFAULT 'spb',
    shape_id VARCHAR,
    shape_pt_lat DOUBLE PRECISION,
    shape_pt_lon DOUBLE PRECISION,
    shape_pt_sequence INTEGER,
    shape_dist_traveled DOUBLE PRECISION
);

CREATE TABLE IF NOT EXISTS vehicle_positions (
    id BIGSERIAL PRIMARY KEY,
    city_id VARCHAR NOT NULL DEFAULT 'spb',
    vehicle_id VARCHAR,
    route_id VARCHAR,
    trip_id VARCHAR,
    lat DOUBLE PRECISION,
    lon DOUBLE PRECISION,
    speed DOUBLE PRECISION,
    event_ts BIGINT,
    ingested_at TIMESTAMPTZ DEFAULT NOW(),
    geom GEOGRAPHY(POINT, 4326)
);

CREATE TABLE IF NOT EXISTS fct_trips (
    id BIGSERIAL PRIMARY KEY,
    city_id VARCHAR NOT NULL DEFAULT 'spb',
    route_id VARCHAR NOT NULL,
    vehicle_id VARCHAR NOT NULL,
    direction_id SMALLINT NOT NULL,
    start_ts BIGINT NOT NULL,
    end_ts BIGINT NOT NULL,
    duration_sec INTEGER NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (city_id, route_id, vehicle_id, direction_id, start_ts)
);

CREATE INDEX IF NOT EXISTS idx_fct_trips_route_dir_start
    ON fct_trips (city_id, route_id, direction_id, start_ts);

CREATE TABLE IF NOT EXISTS fct_stop_arrivals (
    id BIGSERIAL PRIMARY KEY,
    city_id VARCHAR NOT NULL DEFAULT 'spb',
    trip_id BIGINT NOT NULL REFERENCES fct_trips (id) ON DELETE CASCADE,
    route_id VARCHAR NOT NULL,
    direction_id SMALLINT NOT NULL,
    vehicle_id VARCHAR NOT NULL,
    stop_id VARCHAR NOT NULL,
    arrival_ts BIGINT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (trip_id, stop_id)
);

CREATE INDEX IF NOT EXISTS idx_fct_stop_arrivals_route_dir_stop_ts
    ON fct_stop_arrivals (city_id, route_id, direction_id, stop_id, arrival_ts);

CREATE INDEX IF NOT EXISTS idx_vehicle_positions_route_ts
    ON vehicle_positions (city_id, route_id, event_ts);

CREATE INDEX IF NOT EXISTS idx_vehicle_positions_route_veh_ts
    ON vehicle_positions (city_id, route_id, vehicle_id, event_ts);
