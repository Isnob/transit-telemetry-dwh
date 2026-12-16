-- Линии маршрутов: WKT-геометрия и длина в метрах из слоя Iceberg Silver
SELECT
    city_id,
    route_id,
    direction_id,
    shape_id,
    wkt,
    length_m
FROM {{ source('silver_data', 'route_tracks') }}
