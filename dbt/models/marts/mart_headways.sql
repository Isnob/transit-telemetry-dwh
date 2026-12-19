-- Фактические интервалы между ТС на остановках, сопоставление с планом и классификация аномалий (Trino SQL)
WITH ordered_arrivals AS (
    SELECT
        a.city_id,
        COALESCE(ci.timezone, 'UTC') AS timezone,
        a.trip_id,
        a.route_id,
        a.direction_id,
        a.stop_id,
        s.stop_name,
        s.stop_lat,
        s.stop_lon,
        a.vehicle_id,
        a.arrival_ts,
        LAG(a.arrival_ts) OVER (
            PARTITION BY a.city_id, a.route_id, a.direction_id, a.stop_id
            ORDER BY a.arrival_ts
        ) AS prev_arrival_ts,
        LAG(a.vehicle_id) OVER (
            PARTITION BY a.city_id, a.route_id, a.direction_id, a.stop_id
            ORDER BY a.arrival_ts
        ) AS prev_vehicle_id
    FROM {{ source('transit_facts', 'fct_stop_arrivals') }} a
    JOIN {{ source('gtfs_static', 'stops') }} s
        ON s.city_id = a.city_id
       AND s.stop_id = a.stop_id
    LEFT JOIN {{ source('gtfs_static', 'cities') }} ci
        ON ci.city_id = a.city_id
),
arrivals_prepared AS (
    SELECT
        ROW_NUMBER() OVER (
            ORDER BY oa.city_id, oa.route_id, oa.direction_id, oa.stop_id, oa.arrival_ts, oa.vehicle_id
        ) AS arrival_row_id,
        oa.city_id,
        oa.trip_id,
        oa.route_id,
        COALESCE(rc.route_short_name, oa.route_id) AS route_short_name,
        COALESCE(rc.transport_mode, 'other') AS transport_mode,
        COALESCE(rc.operator_name, 'Municipal Transit') AS operator_name,
        oa.direction_id,
        oa.stop_id,
        oa.stop_name,
        oa.stop_lat,
        oa.stop_lon,
        oa.vehicle_id,
        oa.prev_vehicle_id,
        oa.arrival_ts,
        oa.prev_arrival_ts,
        at_timezone(from_unixtime(oa.arrival_ts), oa.timezone) AS arrival_local,
        date_format(at_timezone(from_unixtime(oa.arrival_ts), oa.timezone), '%Y-%m-%d') AS service_date,
        date_format(at_timezone(from_unixtime(oa.prev_arrival_ts), oa.timezone), '%Y-%m-%d') AS prev_service_date,
        date_format(at_timezone(from_unixtime(oa.arrival_ts), oa.timezone), '%Y%m%d') AS arr_date,
        hour(at_timezone(from_unixtime(oa.arrival_ts), oa.timezone)) AS local_hour,
        hour(at_timezone(from_unixtime(oa.arrival_ts), oa.timezone)) * 3600
            + minute(at_timezone(from_unixtime(oa.arrival_ts), oa.timezone)) * 60
            + second(at_timezone(from_unixtime(oa.arrival_ts), oa.timezone)) AS arr_sec_of_day,
        day_of_week(at_timezone(from_unixtime(oa.arrival_ts), oa.timezone)) AS arr_dow
    FROM ordered_arrivals oa
    LEFT JOIN {{ ref('route_catalog') }} rc
        ON rc.city_id = oa.city_id
       AND rc.route_id = oa.route_id
       AND rc.direction_id = oa.direction_id
    WHERE oa.prev_arrival_ts IS NOT NULL
      -- Отсекаем артефакт дублирующегося рейса одного и того же борта < 3 мин
      AND NOT (oa.vehicle_id = oa.prev_vehicle_id AND (oa.arrival_ts - oa.prev_arrival_ts) < 180)
),
with_plan AS (
    SELECT
        ap.arrival_row_id,
        ap.city_id,
        ap.trip_id,
        ap.route_id,
        ap.route_short_name,
        ap.transport_mode,
        ap.operator_name,
        ap.direction_id,
        ap.stop_id,
        ap.stop_name,
        ap.stop_lat,
        ap.stop_lon,
        ap.vehicle_id,
        ap.prev_vehicle_id,
        ap.arrival_ts,
        ap.arrival_local,
        ap.service_date,
        ap.prev_service_date,
        ap.local_hour,
        CASE WHEN ap.arr_dow IN (6, 7) THEN 'weekend' ELSE 'weekday' END AS day_type,
        CASE
            WHEN ap.local_hour BETWEEN 7 AND 9 THEN 'morning_peak'
            WHEN ap.local_hour BETWEEN 10 AND 16 THEN 'midday'
            WHEN ap.local_hour BETWEEN 17 AND 19 THEN 'evening_peak'
            WHEN ap.local_hour BETWEEN 20 AND 23 THEN 'evening'
            ELSE 'night'
        END AS time_band,
        (ap.arrival_ts - ap.prev_arrival_ts) AS actual_headway_sec,
        ROUND(CAST(ap.arrival_ts - ap.prev_arrival_ts AS DOUBLE) / 60.0, 1) AS actual_headway_min,
        -- Точное совпадение с активным календарём (с учётом calendar_dates и битых end_date в SPb)
        CAST(
            ROUND(
                AVG(
                    CASE
                        WHEN (
                            cd.exception_type = 1
                            OR (
                                cd.exception_type IS DISTINCT FROM 2
                                AND c.service_id IS NOT NULL
                                AND ap.arr_date >= c.start_date
                                AND (c.end_date < c.start_date OR ap.arr_date <= c.end_date)
                                AND CASE ap.arr_dow
                                    WHEN 1 THEN c.monday
                                    WHEN 2 THEN c.tuesday
                                    WHEN 3 THEN c.wednesday
                                    WHEN 4 THEN c.thursday
                                    WHEN 5 THEN c.friday
                                    WHEN 6 THEN c.saturday
                                    WHEN 7 THEN c.sunday
                                END = 1
                            )
                        )
                        THEN CAST(hp.scheduled_headway_sec AS DOUBLE)
                    END
                )
            ) AS INTEGER
        ) AS exact_scheduled_headway_sec,
        -- Fallback по дню недели на случай устаревшего GTFS Static (прозрачно помечается schedule_match_type)
        CAST(
            ROUND(
                AVG(
                    CASE
                        WHEN c.service_id IS NOT NULL
                         AND CASE ap.arr_dow
                             WHEN 1 THEN c.monday
                             WHEN 2 THEN c.tuesday
                             WHEN 3 THEN c.wednesday
                             WHEN 4 THEN c.thursday
                             WHEN 5 THEN c.friday
                             WHEN 6 THEN c.saturday
                             WHEN 7 THEN c.sunday
                         END = 1
                        THEN CAST(hp.scheduled_headway_sec AS DOUBLE)
                    END
                )
            ) AS INTEGER
        ) AS dow_scheduled_headway_sec
    FROM arrivals_prepared ap
    LEFT JOIN {{ ref('route_headways_plan') }} hp
        ON hp.city_id = ap.city_id
       AND hp.route_id = ap.route_id
       AND hp.direction_id = ap.direction_id
       AND ap.arr_sec_of_day >= hp.start_sec
       AND ap.arr_sec_of_day < hp.end_sec
    LEFT JOIN {{ source('gtfs_static', 'calendar') }} c
        ON c.city_id = hp.city_id
       AND c.service_id = hp.service_id
    LEFT JOIN {{ source('gtfs_static', 'calendar_dates') }} cd
        ON cd.city_id = hp.city_id
       AND cd.service_id = hp.service_id
       AND cd.date = ap.arr_date
    GROUP BY
        ap.arrival_row_id,
        ap.city_id,
        ap.trip_id,
        ap.route_id,
        ap.route_short_name,
        ap.transport_mode,
        ap.operator_name,
        ap.direction_id,
        ap.stop_id,
        ap.stop_name,
        ap.stop_lat,
        ap.stop_lon,
        ap.vehicle_id,
        ap.prev_vehicle_id,
        ap.arrival_ts,
        ap.arrival_local,
        ap.service_date,
        ap.prev_service_date,
        ap.local_hour,
        ap.arr_dow,
        ap.prev_arrival_ts
),
resolved AS (
    SELECT
        wp.*,
        COALESCE(wp.exact_scheduled_headway_sec, wp.dow_scheduled_headway_sec) AS scheduled_headway_sec,
        CASE
            WHEN wp.exact_scheduled_headway_sec IS NOT NULL THEN 'exact_calendar'
            WHEN wp.dow_scheduled_headway_sec IS NOT NULL THEN 'dow_fallback'
            ELSE 'unmatched'
        END AS schedule_match_type
    FROM with_plan wp
)
SELECT
    city_id,
    trip_id,
    route_id,
    route_short_name,
    transport_mode,
    operator_name,
    direction_id,
    stop_id,
    stop_name,
    stop_lat,
    stop_lon,
    vehicle_id,
    prev_vehicle_id,
    arrival_ts,
    arrival_local,
    service_date,
    local_hour,
    day_type,
    time_band,
    actual_headway_sec,
    actual_headway_min,
    scheduled_headway_sec,
    ROUND(CAST(scheduled_headway_sec AS DOUBLE) / 60.0, 1) AS scheduled_headway_min,
    schedule_match_type,
    ROUND(CAST(actual_headway_sec AS DOUBLE) / NULLIF(CAST(scheduled_headway_sec AS DOUBLE), 0.0), 3) AS headway_ratio,
    (
        actual_headway_sec > 7200
        OR (service_date <> prev_service_date AND actual_headway_sec > 3600)
        OR (scheduled_headway_sec IS NOT NULL AND actual_headway_sec > GREATEST(5400, 4 * scheduled_headway_sec))
    ) AS is_service_break,
    CASE
        WHEN actual_headway_sec > 7200
          OR (service_date <> prev_service_date AND actual_headway_sec > 3600)
          OR (scheduled_headway_sec IS NOT NULL AND actual_headway_sec > GREATEST(5400, 4 * scheduled_headway_sec))
            THEN FALSE
        WHEN scheduled_headway_sec IS NOT NULL
            THEN actual_headway_sec < 0.5 * scheduled_headway_sec
        ELSE actual_headway_sec <= 180
    END AS is_bunched,
    (
        scheduled_headway_sec IS NOT NULL
        AND actual_headway_sec > 1.5 * scheduled_headway_sec
        AND actual_headway_sec <= LEAST(7200, GREATEST(5400, 4 * scheduled_headway_sec))
        AND NOT (service_date <> prev_service_date AND actual_headway_sec > 3600)
    ) AS is_gap,
    CASE
        WHEN scheduled_headway_sec IS NULL THEN NULL
        WHEN actual_headway_sec > 7200
          OR (service_date <> prev_service_date AND actual_headway_sec > 3600)
          OR actual_headway_sec > GREATEST(5400, 4 * scheduled_headway_sec)
            THEN NULL
        ELSE ABS(actual_headway_sec - scheduled_headway_sec) <= GREATEST(90.0, 0.25 * scheduled_headway_sec)
    END AS is_adherent,
    CASE
        WHEN actual_headway_sec > 7200
          OR (service_date <> prev_service_date AND actual_headway_sec > 3600)
          OR (scheduled_headway_sec IS NOT NULL AND actual_headway_sec > GREATEST(5400, 4 * scheduled_headway_sec))
            THEN 'service_break'
        WHEN (scheduled_headway_sec IS NOT NULL AND actual_headway_sec < 0.5 * scheduled_headway_sec)
          OR (scheduled_headway_sec IS NULL AND actual_headway_sec <= 180)
            THEN 'bunched'
        WHEN scheduled_headway_sec IS NOT NULL AND actual_headway_sec > 1.5 * scheduled_headway_sec
            THEN 'gap'
        WHEN scheduled_headway_sec IS NOT NULL
         AND ABS(actual_headway_sec - scheduled_headway_sec) <= GREATEST(90.0, 0.25 * scheduled_headway_sec)
            THEN 'on_target'
        ELSE 'off_target'
    END AS headway_status
FROM resolved
