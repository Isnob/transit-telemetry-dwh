-- Остановки, спроецированные на 1D-линейку маршрута (0.0..1.0) в слое Iceberg Silver
SELECT
    city_id,
    route_id,
    direction_id,
    shape_id,
    stop_id,
    stop_pos
FROM {{ source('silver_data', 'route_stops') }}
