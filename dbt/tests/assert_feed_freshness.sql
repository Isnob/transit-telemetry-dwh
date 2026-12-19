-- Проверяет свежесть GPS-потока отдельно по каждому городу в дневное окно (06:00–22:59 по локальному времени города).
-- Работает в режиме warn (при локальной разработке); на сервере 24/7 можно задать DBT_FRESHNESS_SEVERITY=error.
{{ config(severity = env_var('DBT_FRESHNESS_SEVERITY', 'warn')) }}

WITH latest_pings AS (
    SELECT
        city_id,
        MAX(ingested_ts) AS last_ingested_at
    FROM {{ source('silver_data', 'vehicle_positions') }}
    GROUP BY city_id
),
city_status AS (
    SELECT
        c.city_id,
        c.timezone,
        hour(at_timezone(current_timestamp, c.timezone)) AS local_hour,
        lp.last_ingested_at,
        ROUND(CAST(date_diff('second', lp.last_ingested_at, current_timestamp) AS DOUBLE) / 60.0, 1) AS lag_minutes
    FROM {{ source('gtfs_static', 'cities') }} AS c
    LEFT JOIN latest_pings AS lp
        ON lp.city_id = c.city_id
)
SELECT
    city_id,
    timezone,
    local_hour,
    last_ingested_at,
    lag_minutes
FROM city_status
WHERE local_hour BETWEEN 6 AND 22
  AND (
      last_ingested_at IS NULL
      OR last_ingested_at < current_timestamp - INTERVAL '30' MINUTE
  )
