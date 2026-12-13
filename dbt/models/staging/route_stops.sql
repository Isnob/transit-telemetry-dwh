{{
    config(
        materialized='table',
        indexes=[
            {'columns': ['city_id', 'route_id', 'direction_id', 'stop_pos'], 'type': 'btree'},
        ]
    )
}}

-- Остановки, спроецированные на 1D-линейку маршрута (stop_pos от 0.0 до 1.0)
WITH stop_to_route AS (
    SELECT DISTINCT
        t.city_id,
        t.route_id,
        t.direction_id,
        t.shape_id,
        st.stop_id,
        ST_SetSRID(ST_MakePoint(s.stop_lon, s.stop_lat), 4326) AS stop_point
    FROM {{ source('gtfs_static', 'trips') }} t
    JOIN (
        SELECT DISTINCT city_id, trip_id, stop_id
        FROM {{ source('gtfs_static', 'stop_times') }}
    ) st
        ON st.city_id = t.city_id
       AND st.trip_id = t.trip_id
    JOIN {{ source('gtfs_static', 'stops') }} s
        ON s.city_id = st.city_id
       AND s.stop_id = st.stop_id
)
SELECT
    rt.city_id,
    rt.route_id,
    rt.direction_id,
    rt.shape_id,
    sr.stop_id,
    ST_LineLocatePoint(rt.geom, sr.stop_point) AS stop_pos
FROM {{ ref('route_tracks') }} rt
JOIN stop_to_route sr
    ON sr.city_id = rt.city_id
   AND sr.route_id = rt.route_id
   AND sr.direction_id = rt.direction_id
   AND sr.shape_id = rt.shape_id
ORDER BY rt.city_id, rt.route_id, rt.direction_id, rt.shape_id, stop_pos
