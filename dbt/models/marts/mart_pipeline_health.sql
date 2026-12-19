-- Диагностика качества данных и свежести Lakehouse-пайплайна по каждому городу (Trino SQL)
WITH ping_health AS (
    SELECT
        city_id,
        MAX(ingested_ts) AS last_ingested_ts,
        MAX(event_ts) AS last_event_ts,
        COUNT(*) AS total_pings_cnt,
        COUNT_IF(ingested_ts >= current_timestamp - INTERVAL '24' HOUR) AS pings_24h,
        COUNT(DISTINCT CASE WHEN ingested_ts >= current_timestamp - INTERVAL '1' HOUR THEN vehicle_id END) AS active_vehicles_1h,
        COUNT(DISTINCT route_id) AS routes_observed_total,
        COUNT(DISTINCT CASE WHEN ingested_ts >= current_timestamp - INTERVAL '24' HOUR THEN route_id END) AS routes_with_pings_24h
    FROM {{ source('silver_data', 'vehicle_positions') }}
    GROUP BY city_id
),
gtfs_counts AS (
    SELECT
        city_id,
        COUNT(DISTINCT route_id) AS gtfs_routes_cnt
    FROM {{ source('gtfs_static', 'routes') }}
    GROUP BY city_id
),
stops_counts AS (
    SELECT
        city_id,
        COUNT(DISTINCT stop_id) AS gtfs_stops_cnt
    FROM {{ source('gtfs_static', 'stops') }}
    GROUP BY city_id
),
trip_health AS (
    SELECT
        city_id,
        COUNT(*) AS total_trips_cnt,
        COUNT_IF(start_ts >= CAST(to_unixtime(current_timestamp - INTERVAL '24' HOUR) AS BIGINT)) AS trips_24h
    FROM {{ source('transit_facts', 'fct_trips') }}
    GROUP BY city_id
),
arrival_health AS (
    SELECT
        city_id,
        COUNT(*) AS total_arrivals_cnt,
        COUNT_IF(arrival_ts >= CAST(to_unixtime(current_timestamp - INTERVAL '24' HOUR) AS BIGINT)) AS arrivals_24h
    FROM {{ source('transit_facts', 'fct_stop_arrivals') }}
    GROUP BY city_id
),
schedule_health AS (
    SELECT
        city_id,
        COUNT(*) AS valid_headways_cnt,
        ROUND(100e0 * AVG(CASE WHEN schedule_match_type <> 'unmatched' THEN 1e0 ELSE 0e0 END), 1) AS schedule_match_rate_pct,
        ROUND(100e0 * AVG(CASE WHEN schedule_match_type = 'exact_calendar' THEN 1e0 ELSE 0e0 END), 1) AS exact_calendar_match_pct
    FROM {{ ref('mart_headways') }}
    WHERE NOT is_service_break
    GROUP BY city_id
)
SELECT
    c.city_id,
    c.timezone,
    ph.last_ingested_ts,
    ROUND(CAST(date_diff('second', ph.last_ingested_ts, current_timestamp) AS DOUBLE) / 60.0, 1) AS feed_lag_minutes,
    COALESCE(ph.total_pings_cnt, 0) AS total_pings_cnt,
    COALESCE(ph.pings_24h, 0) AS pings_24h,
    COALESCE(ph.active_vehicles_1h, 0) AS active_vehicles_1h,
    COALESCE(ph.routes_observed_total, 0) AS routes_observed_total,
    COALESCE(ph.routes_with_pings_24h, 0) AS routes_with_pings_24h,
    COALESCE(gc.gtfs_routes_cnt, 0) AS gtfs_routes_cnt,
    COALESCE(sc.gtfs_stops_cnt, 0) AS gtfs_stops_cnt,
    ROUND(
        100.0 * CAST(COALESCE(ph.routes_observed_total, 0) AS DOUBLE) / NULLIF(CAST(gc.gtfs_routes_cnt AS DOUBLE), 0.0),
        1
    ) AS route_coverage_pct,
    COALESCE(th.total_trips_cnt, 0) AS total_trips_cnt,
    COALESCE(th.trips_24h, 0) AS trips_24h,
    COALESCE(ah.total_arrivals_cnt, 0) AS total_arrivals_cnt,
    COALESCE(ah.arrivals_24h, 0) AS arrivals_24h,
    COALESCE(sh.valid_headways_cnt, 0) AS valid_headways_cnt,
    COALESCE(sh.schedule_match_rate_pct, 0.0) AS schedule_match_rate_pct,
    COALESCE(sh.exact_calendar_match_pct, 0.0) AS exact_calendar_match_pct
FROM {{ source('gtfs_static', 'cities') }} c
LEFT JOIN ping_health ph ON ph.city_id = c.city_id
LEFT JOIN gtfs_counts gc ON gc.city_id = c.city_id
LEFT JOIN stops_counts sc ON sc.city_id = c.city_id
LEFT JOIN trip_health th ON th.city_id = c.city_id
LEFT JOIN arrival_health ah ON ah.city_id = c.city_id
LEFT JOIN schedule_health sh ON sh.city_id = c.city_id
