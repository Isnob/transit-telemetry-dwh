-- Интервал между последовательными прибытиями не может быть отрицательным
SELECT
    city_id,
    route_id,
    stop_id,
    arrival_ts,
    actual_headway_sec
FROM {{ ref('mart_headways') }}
WHERE actual_headway_sec < 0
