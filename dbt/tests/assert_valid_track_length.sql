-- Длина трека маршрута обязана быть строго положительной
SELECT
    city_id,
    route_id,
    direction_id,
    shape_id,
    length_m
FROM {{ ref('route_tracks') }}
WHERE length_m <= 0
