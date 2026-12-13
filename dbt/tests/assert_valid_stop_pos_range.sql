-- Проекция остановки на линейку маршрута обязана лежать в [0.0, 1.0]
SELECT
    city_id,
    route_id,
    direction_id,
    shape_id,
    stop_id,
    stop_pos
FROM {{ ref('route_stops') }}
WHERE stop_pos < 0.0 OR stop_pos > 1.0
