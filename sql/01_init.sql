CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE IF NOT EXISTS agencies (
    agency_id VARCHAR PRIMARY KEY,
    agency_name VARCHAR,
    agency_url TEXT,
    agency_phone VARCHAR,
    agency_timezone VARCHAR
);

CREATE TABLE IF NOT EXISTS calendar (
    service_id VARCHAR PRIMARY KEY,
    monday SMALLINT,
    tuesday SMALLINT,
    wednesday SMALLINT,
    thursday SMALLINT,
    friday SMALLINT,
    saturday SMALLINT,
    sunday SMALLINT,
    start_date VARCHAR,
    end_date VARCHAR,
    service_name VARCHAR
);

CREATE TABLE IF NOT EXISTS calendar_dates (
    service_id VARCHAR,
    date VARCHAR,
    exception_type SMALLINT,
    PRIMARY KEY (service_id, date)
);

CREATE TABLE IF NOT EXISTS routes (
    route_id VARCHAR PRIMARY KEY,
    agency_id VARCHAR,
    route_short_name VARCHAR,
    route_long_name VARCHAR,
    route_type SMALLINT,
    transport_type VARCHAR,
    circular SMALLINT,
    urban SMALLINT,
    night SMALLINT
);

CREATE TABLE IF NOT EXISTS stops (
    stop_id VARCHAR PRIMARY KEY,
    stop_code VARCHAR,
    stop_name VARCHAR,
    stop_lat DOUBLE PRECISION,
    stop_lon DOUBLE PRECISION,
    location_type SMALLINT,
    wheelchair_boarding SMALLINT,
    transport_type VARCHAR,
    geom GEOGRAPHY(POINT, 4326)
);

CREATE TABLE IF NOT EXISTS trips (
    route_id VARCHAR,
    service_id VARCHAR,
    trip_id VARCHAR PRIMARY KEY,
    direction_id SMALLINT,
    shape_id VARCHAR
);

CREATE TABLE IF NOT EXISTS stop_times (
    trip_id VARCHAR,
    arrival_time VARCHAR,
    departure_time VARCHAR,
    stop_id VARCHAR,
    stop_sequence INTEGER,
    shape_id VARCHAR,
    shape_dist_traveled DOUBLE PRECISION
);

CREATE TABLE IF NOT EXISTS frequencies (
    trip_id VARCHAR,
    start_time VARCHAR,
    end_time VARCHAR,
    headway_secs INTEGER,
    exact_times SMALLINT
);

CREATE TABLE IF NOT EXISTS shapes (
    shape_id VARCHAR,
    shape_pt_lat DOUBLE PRECISION,
    shape_pt_lon DOUBLE PRECISION,
    shape_pt_sequence INTEGER,
    shape_dist_traveled DOUBLE PRECISION
);

CREATE TABLE IF NOT EXISTS vehicle_positions (
    id BIGSERIAL PRIMARY KEY,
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
    route_id VARCHAR NOT NULL,
    vehicle_id VARCHAR NOT NULL,
    direction_id SMALLINT NOT NULL,
    start_ts BIGINT NOT NULL,
    end_ts BIGINT NOT NULL,
    duration_sec INTEGER NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (route_id, vehicle_id, direction_id, start_ts)
);

CREATE INDEX IF NOT EXISTS idx_fct_trips_route_dir_start
    ON fct_trips (route_id, direction_id, start_ts);

CREATE TABLE IF NOT EXISTS fct_stop_arrivals (
    id BIGSERIAL PRIMARY KEY,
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
    ON fct_stop_arrivals (route_id, direction_id, stop_id, arrival_ts);

CREATE INDEX IF NOT EXISTS idx_vehicle_positions_route_ts
    ON vehicle_positions (route_id, event_ts);

CREATE INDEX IF NOT EXISTS idx_vehicle_positions_route_veh_ts
    ON vehicle_positions (route_id, vehicle_id, event_ts);
