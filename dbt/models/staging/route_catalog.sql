-- Унифицированный справочник маршрутов (режим транспорта, перевозчик, геометрия, конечные остановки)
WITH main_tracks AS (
    SELECT
        city_id,
        route_id,
        direction_id,
        shape_id,
        wkt,
        length_m,
        is_circular
    FROM {{ ref('route_tracks') }}
    WHERE is_primary
),
track_stats AS (
    SELECT
        mt.city_id,
        mt.route_id,
        mt.direction_id,
        mt.shape_id,
        mt.length_m,
        mt.is_circular,
        COUNT(DISTINCT rs.stop_id) AS stops_cnt,
        min_by(s.stop_name, ROW(rs.stop_pos, rs.stop_id)) AS first_stop_name,
        max_by(s.stop_name, ROW(rs.stop_pos, rs.stop_id)) AS last_stop_name
    FROM main_tracks mt
    LEFT JOIN {{ ref('route_stops') }} rs
        ON rs.city_id = mt.city_id
       AND rs.route_id = mt.route_id
       AND rs.direction_id = mt.direction_id
       AND rs.shape_id = mt.shape_id
    LEFT JOIN {{ source('gtfs_static', 'stops') }} s
        ON s.city_id = rs.city_id
       AND s.stop_id = rs.stop_id
    GROUP BY mt.city_id, mt.route_id, mt.direction_id, mt.shape_id, mt.length_m, mt.is_circular
),
route_operators AS (
    SELECT
        orr.city_id,
        orr.route_id,
        ARRAY_JOIN(ARRAY_SORT(ARRAY_AGG(DISTINCT o.operator_name)), ' / ') AS operator_name
    FROM {{ source('gtfs_static', 'operator_routes') }} orr
    JOIN {{ source('gtfs_static', 'operators') }} o
        ON o.city_id = orr.city_id
       AND o.operator_id = orr.operator_id
    WHERE o.operator_name IS NOT NULL
    GROUP BY orr.city_id, orr.route_id
)
SELECT
    r.city_id,
    r.route_id,
    COALESCE(ts.direction_id, 0) AS direction_id,
    COALESCE(NULLIF(TRIM(r.route_short_name), ''), r.route_id) AS route_short_name,
    COALESCE(NULLIF(TRIM(r.route_long_name), ''), COALESCE(r.route_short_name, r.route_id)) AS route_long_name,
    CASE
        WHEN LOWER(COALESCE(r.transport_type, '')) IN ('bus', 'tram', 'trolley', 'metro', 'rail', 'ferry')
            THEN LOWER(r.transport_type)
        WHEN r.route_type = 0 OR TRIM(COALESCE(r.transport_type, '')) = '0' THEN 'tram'
        WHEN r.route_type = 1 OR TRIM(COALESCE(r.transport_type, '')) = '1' THEN 'metro'
        WHEN r.route_type = 2 OR TRIM(COALESCE(r.transport_type, '')) = '2' THEN 'rail'
        WHEN r.route_type = 3 OR TRIM(COALESCE(r.transport_type, '')) = '3' THEN 'bus'
        WHEN r.route_type = 4 OR TRIM(COALESCE(r.transport_type, '')) = '4' THEN 'ferry'
        WHEN r.route_type = 11 OR TRIM(COALESCE(r.transport_type, '')) = '11' THEN 'trolley'
        ELSE 'other'
    END AS transport_mode,
    COALESCE(ro.operator_name, NULLIF(TRIM(ag.agency_name), ''), 'Municipal Transit') AS operator_name,
    (COALESCE(r.circular, 0) = 1 OR COALESCE(ts.is_circular, FALSE)) AS is_circular,
    COALESCE(r.night, 0) = 1 AS is_night,
    r.route_color,
    ts.shape_id AS main_shape_id,
    ts.length_m AS track_length_m,
    ROUND(CAST(ts.length_m AS DOUBLE) / 1000.0, 2) AS track_length_km,
    COALESCE(ts.stops_cnt, 0) AS stops_cnt,
    ts.first_stop_name AS origin_stop_name,
    CASE
        WHEN (COALESCE(r.circular, 0) = 1 OR COALESCE(ts.is_circular, FALSE))
            THEN COALESCE(ts.first_stop_name, ts.last_stop_name)
        ELSE ts.last_stop_name
    END AS destination_stop_name
FROM {{ source('gtfs_static', 'routes') }} r
LEFT JOIN track_stats ts
    ON ts.city_id = r.city_id
   AND ts.route_id = r.route_id
LEFT JOIN route_operators ro
    ON ro.city_id = r.city_id
   AND ro.route_id = r.route_id
LEFT JOIN {{ source('gtfs_static', 'agencies') }} ag
    ON ag.city_id = r.city_id
   AND ag.agency_id = r.agency_id
