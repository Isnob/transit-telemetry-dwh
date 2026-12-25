-- Линии маршрутов: WKT-геометрия, длина, число плановых рейсов и флаг основной трассы направления
SELECT
    city_id,
    route_id,
    direction_id,
    shape_id,
    wkt,
    length_m,
    COALESCE(trips_cnt, 0) AS trips_cnt,
    COALESCE(is_circular, FALSE) AS is_circular,
    ROW_NUMBER() OVER (
        PARTITION BY city_id, route_id, direction_id
        ORDER BY COALESCE(trips_cnt, 0) DESC, length_m DESC, shape_id ASC
    ) = 1 AS is_primary
FROM {{ source('silver_data', 'route_tracks') }}
