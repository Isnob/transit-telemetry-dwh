-- Узкие перегоны: медианное время и скорость между соседними остановками (Trino SQL)
WITH ranked_tracks AS (
    SELECT
        city_id,
        route_id,
        direction_id,
        shape_id,
        length_m,
        ROW_NUMBER() OVER (
            PARTITION BY city_id, route_id, direction_id
            ORDER BY length_m DESC
        ) AS rn
    FROM {{ ref('route_tracks') }}
),
main_tracks AS (
    SELECT
        city_id,
        route_id,
        direction_id,
        shape_id,
        length_m
    FROM ranked_tracks
    WHERE rn = 1
),
trip_stops AS (
    SELECT
        a.city_id,
        a.trip_id,
        a.route_id,
        a.direction_id,
        a.stop_id,
        a.arrival_ts,
        rs.stop_pos,
        mt.length_m
    FROM {{ source('transit_facts', 'fct_stop_arrivals') }} a
    JOIN main_tracks mt
        ON mt.city_id = a.city_id
       AND mt.route_id = a.route_id
       AND mt.direction_id = a.direction_id
    JOIN {{ ref('route_stops') }} rs
        ON rs.city_id = a.city_id
       AND rs.route_id = a.route_id
       AND rs.direction_id = a.direction_id
       AND rs.shape_id = mt.shape_id
       AND rs.stop_id = a.stop_id
),
segments AS (
    SELECT
        city_id,
        route_id,
        direction_id,
        LAG(stop_id) OVER (PARTITION BY city_id, trip_id ORDER BY stop_pos) AS from_stop_id,
        stop_id AS to_stop_id,
        (stop_pos - LAG(stop_pos) OVER (PARTITION BY city_id, trip_id ORDER BY stop_pos)) * length_m AS dist_m,
        arrival_ts - LAG(arrival_ts) OVER (PARTITION BY city_id, trip_id ORDER BY stop_pos) AS travel_sec
    FROM trip_stops
)
SELECT
    seg.city_id,
    seg.route_id,
    r.route_short_name,
    seg.direction_id,
    seg.from_stop_id,
    s_from.stop_name AS from_stop_name,
    seg.to_stop_id,
    s_to.stop_name AS to_stop_name,
    COUNT(*) AS trips_cnt,
    ROUND(AVG(CAST(seg.dist_m AS DOUBLE))) AS dist_m,
    ROUND(approx_percentile(CAST(seg.travel_sec AS DOUBLE), 0.5)) AS median_travel_sec,
    ROUND(approx_percentile((CAST(seg.dist_m AS DOUBLE) / seg.travel_sec) * 3.6, 0.5), 1) AS median_speed_kmh
FROM segments seg
JOIN {{ source('gtfs_static', 'stops') }} s_from
    ON s_from.city_id = seg.city_id
   AND s_from.stop_id = seg.from_stop_id
JOIN {{ source('gtfs_static', 'stops') }} s_to
    ON s_to.city_id = seg.city_id
   AND s_to.stop_id = seg.to_stop_id
LEFT JOIN {{ source('gtfs_static', 'routes') }} r
    ON r.city_id = seg.city_id
   AND r.route_id = seg.route_id
WHERE seg.dist_m >= 50
  AND seg.travel_sec > 0
GROUP BY
    seg.city_id,
    seg.route_id,
    r.route_short_name,
    seg.direction_id,
    seg.from_stop_id,
    s_from.stop_name,
    seg.to_stop_id,
    s_to.stop_name
