{{
    config(
        materialized='table',
        indexes=[
            {'columns': ['city_id', 'route_id', 'direction_id'], 'type': 'btree'},
            {'columns': ['geom'], 'type': 'gist'},
        ]
    )
}}

-- Линии маршрутов: геометрия LINESTRING и длина в метрах для каждого (city_id, route_id, direction_id, shape_id)
WITH raw_tracks AS (
    SELECT
        t.city_id,
        t.route_id,
        t.direction_id,
        t.shape_id,
        ST_MakeLine(
            ST_SetSRID(ST_MakePoint(s.shape_pt_lon, s.shape_pt_lat), 4326)
            ORDER BY s.shape_pt_sequence
        ) AS geom
    FROM (
        SELECT DISTINCT city_id, route_id, direction_id, shape_id
        FROM {{ source('gtfs_static', 'trips') }}
        WHERE shape_id IS NOT NULL
    ) t
    JOIN {{ source('gtfs_static', 'shapes') }} s
        ON s.city_id = t.city_id
       AND s.shape_id = t.shape_id
    GROUP BY t.city_id, t.route_id, t.direction_id, t.shape_id
)
SELECT
    city_id,
    route_id,
    direction_id,
    shape_id,
    geom,
    ST_Length(geom::geography) AS length_m
FROM raw_tracks
