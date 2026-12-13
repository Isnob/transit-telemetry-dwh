-- Фактические интервалы между ТС на каждой остановке и сравнение с планом
WITH ordered_arrivals AS (
    SELECT
        a.city_id,
        COALESCE(ci.timezone, 'Europe/Moscow') AS timezone,
        a.route_id,
        r.route_short_name,
        a.direction_id,
        a.stop_id,
        s.stop_name,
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
    LEFT JOIN {{ source('gtfs_static', 'routes') }} r
        ON r.city_id = a.city_id
       AND r.route_id = a.route_id
    LEFT JOIN {{ source('gtfs_static', 'cities') }} ci
        ON ci.city_id = a.city_id
),
arrivals_prepared AS (
    SELECT
        oa.*,
        to_timestamp(oa.arrival_ts) AT TIME ZONE oa.timezone AS arrival_local,
        to_char(to_timestamp(oa.arrival_ts) AT TIME ZONE oa.timezone, 'YYYYMMDD') AS arr_date,
        to_char(to_timestamp(oa.arrival_ts) AT TIME ZONE oa.timezone, 'HH24:MI:SS') AS arr_time,
        EXTRACT(ISODOW FROM (to_timestamp(oa.arrival_ts) AT TIME ZONE oa.timezone))::INTEGER AS arr_dow
    FROM ordered_arrivals oa
    WHERE oa.prev_arrival_ts IS NOT NULL
),
with_plan AS (
    SELECT
        ap.city_id,
        ap.route_id,
        ap.route_short_name,
        ap.direction_id,
        ap.stop_id,
        ap.stop_name,
        ap.vehicle_id,
        ap.prev_vehicle_id,
        ap.arrival_ts,
        ap.arrival_local,
        (ap.arrival_ts - ap.prev_arrival_ts) AS actual_headway_sec,
        ROUND((ap.arrival_ts - ap.prev_arrival_ts) / 60.0, 1) AS actual_headway_min,
        p.scheduled_headway_sec
    FROM arrivals_prepared ap
    LEFT JOIN LATERAL (
        SELECT ROUND(AVG(hp.scheduled_headway_sec))::INTEGER AS scheduled_headway_sec
        FROM {{ ref('route_headways_plan') }} hp
        LEFT JOIN {{ source('gtfs_static', 'calendar') }} c
               ON c.city_id = hp.city_id
              AND c.service_id = hp.service_id
        LEFT JOIN {{ source('gtfs_static', 'calendar_dates') }} cd
               ON cd.city_id = hp.city_id
              AND cd.service_id = hp.service_id
              AND cd.date = ap.arr_date
        WHERE hp.city_id = ap.city_id
          AND hp.route_id = ap.route_id
          AND hp.direction_id = ap.direction_id
          AND ap.arr_time >= hp.start_time
          AND ap.arr_time < hp.end_time
          AND (
              cd.exception_type = 1
              OR (
                  cd.exception_type IS DISTINCT FROM 2
                  AND c.service_id IS NOT NULL
                  AND ap.arr_date >= c.start_date
                  -- В gtfs_spb end_date часто меньше start_date, проверяем верхнюю границу только если она валидна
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
    ) p ON TRUE
)
SELECT
    city_id,
    route_id,
    route_short_name,
    direction_id,
    stop_id,
    stop_name,
    vehicle_id,
    prev_vehicle_id,
    arrival_ts,
    arrival_local,
    actual_headway_sec,
    actual_headway_min,
    scheduled_headway_sec,
    ROUND(scheduled_headway_sec / 60.0, 1) AS scheduled_headway_min,
    CASE
        WHEN scheduled_headway_sec IS NOT NULL
            THEN actual_headway_sec < 0.5 * scheduled_headway_sec
        ELSE actual_headway_sec <= 180
    END AS is_bunched,
    (
        scheduled_headway_sec IS NOT NULL
        AND actual_headway_sec > 1.5 * scheduled_headway_sec
        AND actual_headway_sec <= 5400
    ) AS is_gap
FROM with_plan
