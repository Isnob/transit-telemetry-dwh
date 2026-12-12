-- Одноразовая миграция существующей БД на multi-city схему (city_id).
-- Сохраняет все текущие данные СПб (DEFAULT 'spb').

BEGIN;

DROP VIEW IF EXISTS mart_headways, mart_bottleneck_segments;
DROP MATERIALIZED VIEW IF EXISTS route_headways_plan, route_stops, route_tracks;

CREATE TABLE IF NOT EXISTS cities (
    city_id VARCHAR PRIMARY KEY,
    timezone VARCHAR NOT NULL
);

INSERT INTO cities (city_id, timezone)
VALUES
    ('spb', 'Europe/Moscow'),
    ('tampere', 'Europe/Helsinki')
ON CONFLICT (city_id) DO NOTHING;

ALTER TABLE agencies ADD COLUMN IF NOT EXISTS city_id VARCHAR NOT NULL DEFAULT 'spb';
ALTER TABLE calendar ADD COLUMN IF NOT EXISTS city_id VARCHAR NOT NULL DEFAULT 'spb';
ALTER TABLE calendar_dates ADD COLUMN IF NOT EXISTS city_id VARCHAR NOT NULL DEFAULT 'spb';
ALTER TABLE routes ADD COLUMN IF NOT EXISTS city_id VARCHAR NOT NULL DEFAULT 'spb';
ALTER TABLE stops ADD COLUMN IF NOT EXISTS city_id VARCHAR NOT NULL DEFAULT 'spb';
ALTER TABLE trips ADD COLUMN IF NOT EXISTS city_id VARCHAR NOT NULL DEFAULT 'spb';
ALTER TABLE stop_times ADD COLUMN IF NOT EXISTS city_id VARCHAR NOT NULL DEFAULT 'spb';
ALTER TABLE frequencies ADD COLUMN IF NOT EXISTS city_id VARCHAR NOT NULL DEFAULT 'spb';
ALTER TABLE shapes ADD COLUMN IF NOT EXISTS city_id VARCHAR NOT NULL DEFAULT 'spb';
ALTER TABLE vehicle_positions ADD COLUMN IF NOT EXISTS city_id VARCHAR NOT NULL DEFAULT 'spb';
ALTER TABLE fct_trips ADD COLUMN IF NOT EXISTS city_id VARCHAR NOT NULL DEFAULT 'spb';
ALTER TABLE fct_stop_arrivals ADD COLUMN IF NOT EXISTS city_id VARCHAR NOT NULL DEFAULT 'spb';

ALTER TABLE agencies DROP CONSTRAINT IF EXISTS agencies_pkey;
ALTER TABLE agencies ADD PRIMARY KEY (city_id, agency_id);

ALTER TABLE calendar DROP CONSTRAINT IF EXISTS calendar_pkey;
ALTER TABLE calendar ADD PRIMARY KEY (city_id, service_id);

ALTER TABLE calendar_dates DROP CONSTRAINT IF EXISTS calendar_dates_pkey;
ALTER TABLE calendar_dates ADD PRIMARY KEY (city_id, service_id, date);

ALTER TABLE routes DROP CONSTRAINT IF EXISTS routes_pkey;
ALTER TABLE routes ADD PRIMARY KEY (city_id, route_id);

ALTER TABLE stops DROP CONSTRAINT IF EXISTS stops_pkey;
ALTER TABLE stops ADD PRIMARY KEY (city_id, stop_id);

ALTER TABLE trips DROP CONSTRAINT IF EXISTS trips_pkey;
ALTER TABLE trips ADD PRIMARY KEY (city_id, trip_id);

ALTER TABLE fct_trips DROP CONSTRAINT IF EXISTS fct_trips_route_id_vehicle_id_direction_id_start_ts_key;
ALTER TABLE fct_trips
    ADD CONSTRAINT fct_trips_city_route_veh_dir_start_key
    UNIQUE (city_id, route_id, vehicle_id, direction_id, start_ts);

DROP INDEX IF EXISTS idx_fct_trips_route_dir_start;
CREATE INDEX idx_fct_trips_route_dir_start
    ON fct_trips (city_id, route_id, direction_id, start_ts);

DROP INDEX IF EXISTS idx_fct_stop_arrivals_route_dir_stop_ts;
CREATE INDEX idx_fct_stop_arrivals_route_dir_stop_ts
    ON fct_stop_arrivals (city_id, route_id, direction_id, stop_id, arrival_ts);

DROP INDEX IF EXISTS idx_vehicle_positions_route_ts;
CREATE INDEX idx_vehicle_positions_route_ts
    ON vehicle_positions (city_id, route_id, event_ts);

DROP INDEX IF EXISTS idx_vehicle_positions_route_veh_ts;
CREATE INDEX idx_vehicle_positions_route_veh_ts
    ON vehicle_positions (city_id, route_id, vehicle_id, event_ts);

COMMIT;
