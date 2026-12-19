{{ config(materialized='table') }}

-- Плановые интервалы движения (гибрид: GTFS frequencies + fallback из stop_times для городов без frequencies, напр. Тампере)
-- Поддерживает ночные рейсы >= 24:00:00 через нормализацию окон в [0, 86400) сек.
WITH freq_raw AS (
    SELECT
        t.city_id,
        t.route_id,
        COALESCE(t.direction_id, 0) AS direction_id,
        t.service_id,
        CAST(split_part(TRIM(f.start_time), ':', 1) AS INTEGER) * 3600
            + CAST(split_part(TRIM(f.start_time), ':', 2) AS INTEGER) * 60
            + CAST(split_part(TRIM(f.start_time), ':', 3) AS INTEGER) AS start_sec,
        CAST(split_part(TRIM(f.end_time), ':', 1) AS INTEGER) * 3600
            + CAST(split_part(TRIM(f.end_time), ':', 2) AS INTEGER) * 60
            + CAST(split_part(TRIM(f.end_time), ':', 3) AS INTEGER) AS end_sec,
        CAST(f.headway_secs AS DOUBLE) AS headway_sec
    FROM {{ source('gtfs_static', 'frequencies') }} f
    JOIN {{ source('gtfs_static', 'trips') }} t
        ON t.city_id = f.city_id
       AND t.trip_id = f.trip_id
    WHERE f.headway_secs > 0
      AND REGEXP_LIKE(TRIM(f.start_time), '^[0-9]{1,2}:[0-9]{2}:[0-9]{2}$')
      AND REGEXP_LIKE(TRIM(f.end_time), '^[0-9]{1,2}:[0-9]{2}:[0-9]{2}$')
),
freq_plan AS (
    SELECT
        city_id,
        route_id,
        direction_id,
        service_id,
        start_sec,
        end_sec,
        CAST(ROUND(AVG(headway_sec)) AS INTEGER) AS scheduled_headway_sec,
        'frequencies' AS plan_source
    FROM freq_raw
    WHERE end_sec > start_sec
    GROUP BY city_id, route_id, direction_id, service_id, start_sec, end_sec
),
freq_covered_keys AS (
    SELECT DISTINCT
        city_id,
        route_id,
        direction_id,
        service_id
    FROM freq_plan
),
-- Один проход по stop_times: минимальное время отправления на рейс снижает 6M строк до ~200K рейсов
trip_first_departure AS (
    SELECT
        city_id,
        trip_id,
        MIN(
            CAST(split_part(TRIM(departure_time), ':', 1) AS INTEGER) * 3600
            + CAST(split_part(TRIM(departure_time), ':', 2) AS INTEGER) * 60
            + CAST(split_part(TRIM(departure_time), ':', 3) AS INTEGER)
        ) AS dep_sec
    FROM {{ source('gtfs_static', 'stop_times') }}
    WHERE departure_time IS NOT NULL
      AND REGEXP_LIKE(TRIM(departure_time), '^[0-9]{1,2}:[0-9]{2}:[0-9]{2}$')
    GROUP BY city_id, trip_id
),
stop_times_departures AS (
    SELECT
        t.city_id,
        t.route_id,
        COALESCE(t.direction_id, 0) AS direction_id,
        t.service_id,
        fd.dep_sec,
        LAG(fd.dep_sec) OVER (
            PARTITION BY t.city_id, t.route_id, COALESCE(t.direction_id, 0), t.service_id
            ORDER BY fd.dep_sec
        ) AS prev_dep_sec
    FROM {{ source('gtfs_static', 'trips') }} t
    JOIN trip_first_departure fd
        ON fd.city_id = t.city_id
       AND fd.trip_id = t.trip_id
    LEFT JOIN freq_covered_keys fk
        ON fk.city_id = t.city_id
       AND fk.route_id = t.route_id
       AND fk.direction_id = COALESCE(t.direction_id, 0)
       AND fk.service_id = t.service_id
    WHERE fk.route_id IS NULL
),
stop_times_plan AS (
    SELECT
        city_id,
        route_id,
        direction_id,
        service_id,
        CAST(FLOOR(CAST(dep_sec AS DOUBLE) / 3600.0) AS INTEGER) * 3600 AS start_sec,
        (CAST(FLOOR(CAST(dep_sec AS DOUBLE) / 3600.0) AS INTEGER) + 1) * 3600 AS end_sec,
        CAST(ROUND(approx_percentile(CAST(dep_sec - prev_dep_sec AS DOUBLE), 0.5)) AS INTEGER) AS scheduled_headway_sec,
        'stop_times' AS plan_source
    FROM stop_times_departures
    WHERE prev_dep_sec IS NOT NULL
      AND (dep_sec - prev_dep_sec) BETWEEN 60 AND 7200
    GROUP BY
        city_id,
        route_id,
        direction_id,
        service_id,
        CAST(FLOOR(CAST(dep_sec AS DOUBLE) / 3600.0) AS INTEGER)
),
combined_raw AS (
    SELECT * FROM freq_plan
    UNION ALL
    SELECT * FROM stop_times_plan
),
-- Нормализация окон через полночь (> 86400 сек) в сутки [0, 86400)
normalized_windows AS (
    SELECT
        city_id,
        route_id,
        direction_id,
        service_id,
        CASE WHEN start_sec >= 86400 THEN MOD(start_sec, 86400) ELSE start_sec END AS start_sec,
        CASE
            WHEN start_sec >= 86400 THEN LEAST(86400, MOD(start_sec, 86400) + (end_sec - start_sec))
            WHEN end_sec > 86400 THEN 86400
            ELSE end_sec
        END AS end_sec,
        scheduled_headway_sec,
        plan_source
    FROM combined_raw

    UNION ALL

    SELECT
        city_id,
        route_id,
        direction_id,
        service_id,
        0 AS start_sec,
        LEAST(86400, end_sec - 86400) AS end_sec,
        scheduled_headway_sec,
        plan_source
    FROM combined_raw
    WHERE start_sec < 86400
      AND end_sec > 86400
)
SELECT
    city_id,
    route_id,
    direction_id,
    service_id,
    LPAD(CAST(CAST(FLOOR(start_sec / 3600) AS INTEGER) AS VARCHAR), 2, '0')
        || ':' || LPAD(CAST(CAST(FLOOR(MOD(start_sec, 3600) / 60) AS INTEGER) AS VARCHAR), 2, '0')
        || ':' || LPAD(CAST(MOD(start_sec, 60) AS VARCHAR), 2, '0') AS start_time,
    LPAD(CAST(CAST(FLOOR(end_sec / 3600) AS INTEGER) AS VARCHAR), 2, '0')
        || ':' || LPAD(CAST(CAST(FLOOR(MOD(end_sec, 3600) / 60) AS INTEGER) AS VARCHAR), 2, '0')
        || ':' || LPAD(CAST(MOD(end_sec, 60) AS VARCHAR), 2, '0') AS end_time,
    start_sec,
    end_sec,
    CAST(ROUND(AVG(CAST(scheduled_headway_sec AS DOUBLE))) AS INTEGER) AS scheduled_headway_sec,
    MIN(plan_source) AS plan_source
FROM normalized_windows
WHERE end_sec > start_sec
  AND scheduled_headway_sec > 0
GROUP BY city_id, route_id, direction_id, service_id, start_sec, end_sec
