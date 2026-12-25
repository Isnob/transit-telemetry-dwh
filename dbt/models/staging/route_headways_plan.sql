{{ config(materialized='table') }}

-- Плановые интервалы движения (гибрид: GTFS frequencies + fallback из stop_times для городов без frequencies, напр. Тампере)
-- Поддерживает ночные рейсы >= 24:00:00 через нормализацию окон в [0, 86400) сек.
WITH freq_raw AS (
    SELECT
        t.city_id,
        t.route_id,
        COALESCE(t.direction_id, 0) AS direction_id,
        t.service_id,
        TRY_CAST(split_part(TRIM(f.start_time), ':', 1) AS INTEGER) * 3600
            + TRY_CAST(split_part(TRIM(f.start_time), ':', 2) AS INTEGER) * 60
            + TRY_CAST(split_part(TRIM(f.start_time), ':', 3) AS INTEGER) AS start_sec,
        TRY_CAST(split_part(TRIM(f.end_time), ':', 1) AS INTEGER) * 3600
            + TRY_CAST(split_part(TRIM(f.end_time), ':', 2) AS INTEGER) * 60
            + TRY_CAST(split_part(TRIM(f.end_time), ':', 3) AS INTEGER) AS end_sec,
        CAST(f.headway_secs AS DOUBLE) AS headway_sec
    FROM {{ source('gtfs_static', 'frequencies') }} f
    JOIN {{ source('gtfs_static', 'trips') }} t
        ON t.city_id = f.city_id
       AND t.trip_id = f.trip_id
    WHERE f.headway_secs > 0
      AND f.start_time IS NOT NULL
      AND f.end_time IS NOT NULL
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
    WHERE start_sec IS NOT NULL
      AND end_sec IS NOT NULL
      AND end_sec > start_sec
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
-- Берём только начальную остановку рейса (stop_sequence 0 в СПб / 1 в Тампере): снижает объём с ~5.7M до ~316K строк
trip_first_departure AS (
    SELECT
        city_id,
        trip_id,
        MIN(
            TRY_CAST(split_part(dep_raw, ':', 1) AS INTEGER) * 3600
            + TRY_CAST(split_part(dep_raw, ':', 2) AS INTEGER) * 60
            + TRY_CAST(split_part(dep_raw, ':', 3) AS INTEGER)
        ) AS dep_sec
    FROM (
        SELECT
            city_id,
            trip_id,
            COALESCE(NULLIF(TRIM(departure_time), ''), NULLIF(TRIM(arrival_time), '')) AS dep_raw
        FROM {{ source('gtfs_static', 'stop_times') }}
        WHERE stop_sequence IN (0, 1)
    ) t_dep
    WHERE dep_raw IS NOT NULL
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
        ) AS prev_dep_sec,
        LEAD(fd.dep_sec) OVER (
            PARTITION BY t.city_id, t.route_id, COALESCE(t.direction_id, 0), t.service_id
            ORDER BY fd.dep_sec
        ) AS next_dep_sec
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
stop_times_intervals AS (
    SELECT
        city_id,
        route_id,
        direction_id,
        service_id,
        COALESCE(prev_dep_sec, dep_sec) AS span_start_sec,
        dep_sec AS span_end_sec,
        COALESCE(dep_sec - prev_dep_sec, next_dep_sec - dep_sec) AS gap_sec
    FROM stop_times_departures
),
stop_times_expanded AS (
    SELECT
        si.city_id,
        si.route_id,
        si.direction_id,
        si.service_id,
        hr.hour_idx * 3600 AS start_sec,
        (hr.hour_idx + 1) * 3600 AS end_sec,
        si.gap_sec
    FROM stop_times_intervals si
    CROSS JOIN UNNEST(
        SEQUENCE(
            CAST(FLOOR(CAST(si.span_start_sec AS DOUBLE) / 3600.0) AS INTEGER),
            CAST(FLOOR(CAST(GREATEST(si.span_start_sec, si.span_end_sec - 1) AS DOUBLE) / 3600.0) AS INTEGER)
        )
    ) AS hr(hour_idx)
    WHERE si.gap_sec IS NOT NULL
      AND si.gap_sec BETWEEN 60 AND 10800
),
stop_times_plan AS (
    SELECT
        city_id,
        route_id,
        direction_id,
        service_id,
        start_sec,
        end_sec,
        CAST(ROUND(AVG(CAST(gap_sec AS DOUBLE))) AS INTEGER) AS scheduled_headway_sec,
        'stop_times' AS plan_source
    FROM stop_times_expanded
    GROUP BY city_id, route_id, direction_id, service_id, start_sec, end_sec
),
combined_raw AS (
    SELECT * FROM freq_plan
    UNION ALL
    SELECT * FROM stop_times_plan
),
-- Нормализация окон через полночь (> 86400 сек) в сутки [0, 86400) в один проход через UNNEST (без двойного скана CTE)
normalized_windows AS (
    SELECT
        cr.city_id,
        cr.route_id,
        cr.direction_id,
        cr.service_id,
        w.w_start AS start_sec,
        w.w_end AS end_sec,
        cr.scheduled_headway_sec,
        cr.plan_source
    FROM combined_raw cr
    CROSS JOIN UNNEST(
        CASE
            WHEN cr.start_sec >= 86400 THEN
                ARRAY[
                    CAST(
                        ROW(MOD(cr.start_sec, 86400), LEAST(86400, MOD(cr.start_sec, 86400) + (cr.end_sec - cr.start_sec)))
                        AS ROW(w_start INTEGER, w_end INTEGER)
                    )
                ]
            WHEN cr.end_sec > 86400 THEN
                ARRAY[
                    CAST(ROW(cr.start_sec, 86400) AS ROW(w_start INTEGER, w_end INTEGER)),
                    CAST(ROW(0, LEAST(86400, cr.end_sec - 86400)) AS ROW(w_start INTEGER, w_end INTEGER))
                ]
            ELSE
                ARRAY[CAST(ROW(cr.start_sec, cr.end_sec) AS ROW(w_start INTEGER, w_end INTEGER))]
        END
    ) AS w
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
