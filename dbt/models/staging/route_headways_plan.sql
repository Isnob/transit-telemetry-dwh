{{
    config(
        materialized='table',
        indexes=[
            {'columns': ['city_id', 'route_id', 'direction_id', 'service_id', 'start_time', 'end_time'], 'type': 'btree'},
        ]
    )
}}

-- Плановые интервалы по времени суток и режиму расписания (из GTFS frequencies)
SELECT
    t.city_id,
    t.route_id,
    t.direction_id,
    t.service_id,
    f.start_time,
    f.end_time,
    ROUND(AVG(f.headway_secs))::INTEGER AS scheduled_headway_sec
FROM {{ source('gtfs_static', 'frequencies') }} f
JOIN {{ source('gtfs_static', 'trips') }} t
    ON t.city_id = f.city_id
   AND t.trip_id = f.trip_id
WHERE f.headway_secs > 0
GROUP BY t.city_id, t.route_id, t.direction_id, t.service_id, f.start_time, f.end_time
