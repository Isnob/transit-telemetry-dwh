{{ config(materialized='table') }}

-- Плановые интервалы по времени суток и режиму расписания (из GTFS frequencies)
SELECT
    t.city_id,
    t.route_id,
    COALESCE(t.direction_id, 0) AS direction_id,
    t.service_id,
    f.start_time,
    f.end_time,
    CAST(ROUND(AVG(CAST(f.headway_secs AS DOUBLE))) AS INTEGER) AS scheduled_headway_sec
FROM {{ source('gtfs_static', 'frequencies') }} f
JOIN {{ source('gtfs_static', 'trips') }} t
    ON t.city_id = f.city_id
   AND t.trip_id = f.trip_id
WHERE f.headway_secs > 0
GROUP BY t.city_id, t.route_id, COALESCE(t.direction_id, 0), t.service_id, f.start_time, f.end_time
