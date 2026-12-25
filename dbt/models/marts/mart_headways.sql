{{
    config(
        materialized='incremental',
        incremental_strategy='partition_overwrite',
        unique_key=['city_id', 'service_date'],
        on_schema_change='sync_all_columns',
        properties={
            'partitioning': "ARRAY['city_id', 'service_date']",
        },
    )
}}

{%- set lookback_days = get_mart_headways_lookback_days() -%}
{%- set city_watermarks = get_mart_headways_watermarks(this, lookback_days) if is_incremental() else [] -%}

-- Фактические интервалы между ТС на остановках, сопоставление с планом и классификация аномалий (Trino SQL)
WITH valid_stops AS (
    SELECT DISTINCT
        city_id,
        stop_id
    FROM {{ source('gtfs_static', 'stops') }}
),
ordered_arrivals AS (
    SELECT
        a.city_id,
        COALESCE(ci.timezone, 'UTC') AS timezone,
        a.trip_id,
        a.route_id,
        a.direction_id,
        a.stop_id,
        a.vehicle_id,
        a.arrival_ts,
        LAG(a.arrival_ts) OVER (
            PARTITION BY a.city_id, a.route_id, a.direction_id, a.stop_id
            ORDER BY a.arrival_ts, a.vehicle_id, a.trip_id
        ) AS prev_arrival_ts,
        LAG(a.vehicle_id) OVER (
            PARTITION BY a.city_id, a.route_id, a.direction_id, a.stop_id
            ORDER BY a.arrival_ts, a.vehicle_id, a.trip_id
        ) AS prev_vehicle_id,
        ROW_NUMBER() OVER (
            PARTITION BY a.city_id, a.route_id, a.direction_id, a.stop_id
            ORDER BY a.arrival_ts, a.vehicle_id, a.trip_id
        ) AS stop_arrival_seq
    FROM {{ source('transit_facts', 'fct_stop_arrivals') }} a
    JOIN valid_stops vs
        ON vs.city_id = a.city_id
       AND vs.stop_id = a.stop_id
    LEFT JOIN {{ source('gtfs_static', 'cities') }} ci
        ON ci.city_id = a.city_id
    {% if is_incremental() and city_watermarks %}
    -- Статический предикат по partition-колонкам (city_id, dt) для Iceberg partition pruning + 1 буферный UTC-день для LAG()
    WHERE (
        {% for wm in city_watermarks %}
        (a.city_id = '{{ wm.city_id }}' AND a.dt >= '{{ wm.read_from_utc_dt }}')
        OR
        {% endfor %}
        a.city_id NOT IN ({% for wm in city_watermarks %}'{{ wm.city_id }}'{% if not loop.last %}, {% endif %}{% endfor %})
    )
    {% endif %}
),
arrivals_prepared AS (
    SELECT
        oa.city_id,
        oa.timezone,
        oa.trip_id,
        oa.route_id,
        oa.direction_id,
        oa.stop_id,
        oa.stop_arrival_seq,
        oa.vehicle_id,
        oa.prev_vehicle_id,
        oa.arrival_ts,
        oa.prev_arrival_ts,
        date_format(at_timezone(from_unixtime(oa.arrival_ts), oa.timezone), '%Y%m%d') AS arr_date,
        hour(at_timezone(from_unixtime(oa.arrival_ts), oa.timezone)) * 3600
            + minute(at_timezone(from_unixtime(oa.arrival_ts), oa.timezone)) * 60
            + second(at_timezone(from_unixtime(oa.arrival_ts), oa.timezone)) AS arr_sec_of_day,
        day_of_week(at_timezone(from_unixtime(oa.arrival_ts), oa.timezone)) AS arr_dow
    FROM ordered_arrivals oa
    WHERE oa.prev_arrival_ts IS NOT NULL
      -- Отсекаем артефакт дублирующегося рейса одного и того же борта < 3 мин
      AND NOT (oa.vehicle_id = oa.prev_vehicle_id AND (oa.arrival_ts - oa.prev_arrival_ts) < 180)
      {% if is_incremental() and city_watermarks %}
      -- Отбрасываем буферный день после расчёта LAG(), пересчитываем только окно [recompute_from_service_date..) и новые города
      AND (
          {% for wm in city_watermarks %}
          (oa.city_id = '{{ wm.city_id }}' AND date_format(at_timezone(from_unixtime(oa.arrival_ts), oa.timezone), '%Y-%m-%d') >= '{{ wm.recompute_from_service_date }}')
          OR
          {% endfor %}
          oa.city_id NOT IN ({% for wm in city_watermarks %}'{{ wm.city_id }}'{% if not loop.last %}, {% endif %}{% endfor %})
      )
      {% endif %}
),
-- Схлопываем расписание и календарь по уникальным датам напрямую из fct_stop_arrivals (без повторного вычисления Window-функций ordered_arrivals)
observed_dates AS (
    SELECT DISTINCT
        a.city_id,
        date_format(at_timezone(from_unixtime(a.arrival_ts), COALESCE(ci.timezone, 'UTC')), '%Y%m%d') AS arr_date,
        day_of_week(at_timezone(from_unixtime(a.arrival_ts), COALESCE(ci.timezone, 'UTC'))) AS arr_dow
    FROM {{ source('transit_facts', 'fct_stop_arrivals') }} a
    LEFT JOIN {{ source('gtfs_static', 'cities') }} ci
        ON ci.city_id = a.city_id
    {% if is_incremental() and city_watermarks %}
    WHERE (
        {% for wm in city_watermarks %}
        (
            a.city_id = '{{ wm.city_id }}'
            AND a.dt >= '{{ wm.read_from_utc_dt }}'
            AND date_format(at_timezone(from_unixtime(a.arrival_ts), COALESCE(ci.timezone, 'UTC')), '%Y-%m-%d') >= '{{ wm.recompute_from_service_date }}'
        )
        OR
        {% endfor %}
        a.city_id NOT IN ({% for wm in city_watermarks %}'{{ wm.city_id }}'{% if not loop.last %}, {% endif %}{% endfor %})
    )
    {% endif %}
),
plan_calendar_eval AS (
    SELECT
        od.city_id,
        od.arr_date,
        hp.route_id,
        hp.direction_id,
        hp.start_sec,
        hp.end_sec,
        CAST(hp.scheduled_headway_sec AS DOUBLE) AS scheduled_headway_sec,
        -- Fallback по дню недели на случай устаревшего GTFS Static (прозрачно помечается schedule_match_type)
        (
            c.service_id IS NOT NULL
            AND CASE od.arr_dow
                WHEN 1 THEN c.monday
                WHEN 2 THEN c.tuesday
                WHEN 3 THEN c.wednesday
                WHEN 4 THEN c.thursday
                WHEN 5 THEN c.friday
                WHEN 6 THEN c.saturday
                WHEN 7 THEN c.sunday
            END = 1
        ) AS is_dow_match,
        -- Точное совпадение с активным календарём (с учётом calendar_dates и битых end_date в SPb)
        (
            COALESCE(cd.exception_type = 1, FALSE)
            OR (
                cd.exception_type IS DISTINCT FROM 2
                AND c.service_id IS NOT NULL
                AND od.arr_date >= c.start_date
                AND (c.end_date < c.start_date OR od.arr_date <= c.end_date)
                AND CASE od.arr_dow
                    WHEN 1 THEN c.monday
                    WHEN 2 THEN c.tuesday
                    WHEN 3 THEN c.wednesday
                    WHEN 4 THEN c.thursday
                    WHEN 5 THEN c.friday
                    WHEN 6 THEN c.saturday
                    WHEN 7 THEN c.sunday
                END = 1
            )
        ) AS is_exact_match
    FROM observed_dates od
    JOIN {{ ref('route_headways_plan') }} hp
        ON hp.city_id = od.city_id
    LEFT JOIN {{ source('gtfs_static', 'calendar') }} c
        ON c.city_id = hp.city_id
       AND c.service_id = hp.service_id
    LEFT JOIN {{ source('gtfs_static', 'calendar_dates') }} cd
        ON cd.city_id = hp.city_id
       AND cd.service_id = hp.service_id
       AND cd.date = od.arr_date
),
plan_by_date_band AS (
    SELECT
        city_id,
        arr_date,
        route_id,
        direction_id,
        start_sec,
        end_sec,
        SUM(CASE WHEN is_exact_match THEN scheduled_headway_sec END) AS exact_sum,
        COUNT_IF(is_exact_match) AS exact_cnt,
        SUM(CASE WHEN is_dow_match THEN scheduled_headway_sec END) AS dow_sum,
        COUNT_IF(is_dow_match) AS dow_cnt
    FROM plan_calendar_eval
    WHERE is_exact_match OR is_dow_match
    GROUP BY
        city_id,
        arr_date,
        route_id,
        direction_id,
        start_sec,
        end_sec
),
with_plan AS (
    SELECT
        ap.city_id,
        ap.timezone,
        ap.trip_id,
        ap.route_id,
        ap.direction_id,
        ap.stop_id,
        ap.vehicle_id,
        ap.prev_vehicle_id,
        ap.arrival_ts,
        ap.prev_arrival_ts,
        ap.arr_dow,
        CAST(
            ROUND(SUM(pb.exact_sum) / NULLIF(SUM(pb.exact_cnt), 0))
            AS INTEGER
        ) AS exact_scheduled_headway_sec,
        CAST(
            ROUND(SUM(pb.dow_sum) / NULLIF(SUM(pb.dow_cnt), 0))
            AS INTEGER
        ) AS dow_scheduled_headway_sec
    FROM arrivals_prepared ap
    LEFT JOIN plan_by_date_band pb
        ON pb.city_id = ap.city_id
       AND pb.arr_date = ap.arr_date
       AND pb.route_id = ap.route_id
       AND pb.direction_id = ap.direction_id
       AND ap.arr_sec_of_day >= pb.start_sec
       AND ap.arr_sec_of_day < pb.end_sec
    GROUP BY
        ap.city_id,
        ap.timezone,
        ap.trip_id,
        ap.route_id,
        ap.direction_id,
        ap.stop_id,
        ap.stop_arrival_seq,
        ap.vehicle_id,
        ap.prev_vehicle_id,
        ap.arrival_ts,
        ap.prev_arrival_ts,
        ap.arr_dow
),
resolved AS (
    SELECT
        wp.city_id,
        wp.trip_id,
        wp.route_id,
        wp.direction_id,
        wp.stop_id,
        wp.vehicle_id,
        wp.prev_vehicle_id,
        wp.arrival_ts,
        at_timezone(from_unixtime(wp.arrival_ts), wp.timezone) AS arrival_local,
        date_format(at_timezone(from_unixtime(wp.arrival_ts), wp.timezone), '%Y-%m-%d') AS service_date,
        date_format(at_timezone(from_unixtime(wp.prev_arrival_ts), wp.timezone), '%Y-%m-%d') AS prev_service_date,
        hour(at_timezone(from_unixtime(wp.arrival_ts), wp.timezone)) AS local_hour,
        CASE WHEN wp.arr_dow IN (6, 7) THEN 'weekend' ELSE 'weekday' END AS day_type,
        (wp.arrival_ts - wp.prev_arrival_ts) AS actual_headway_sec,
        ROUND(CAST(wp.arrival_ts - wp.prev_arrival_ts AS DOUBLE) / 60.0, 1) AS actual_headway_min,
        COALESCE(wp.exact_scheduled_headway_sec, wp.dow_scheduled_headway_sec) AS scheduled_headway_sec,
        CASE
            WHEN wp.exact_scheduled_headway_sec IS NOT NULL THEN 'exact_calendar'
            WHEN wp.dow_scheduled_headway_sec IS NOT NULL THEN 'dow_fallback'
            ELSE 'unmatched'
        END AS schedule_match_type
    FROM with_plan wp
)
SELECT
    r.city_id,
    r.trip_id,
    r.route_id,
    COALESCE(rc.route_short_name, r.route_id) AS route_short_name,
    COALESCE(rc.transport_mode, 'other') AS transport_mode,
    COALESCE(rc.operator_name, 'Municipal Transit') AS operator_name,
    r.direction_id,
    r.stop_id,
    s.stop_name,
    s.stop_lat,
    s.stop_lon,
    r.vehicle_id,
    r.prev_vehicle_id,
    r.arrival_ts,
    r.arrival_local,
    r.service_date,
    r.local_hour,
    r.day_type,
    CASE
        WHEN r.local_hour BETWEEN 7 AND 9 THEN 'morning_peak'
        WHEN r.local_hour BETWEEN 10 AND 16 THEN 'midday'
        WHEN r.local_hour BETWEEN 17 AND 19 THEN 'evening_peak'
        WHEN r.local_hour BETWEEN 20 AND 23 THEN 'evening'
        ELSE 'night'
    END AS time_band,
    r.actual_headway_sec,
    r.actual_headway_min,
    r.scheduled_headway_sec,
    ROUND(CAST(r.scheduled_headway_sec AS DOUBLE) / 60.0, 1) AS scheduled_headway_min,
    r.schedule_match_type,
    ROUND(CAST(r.actual_headway_sec AS DOUBLE) / NULLIF(CAST(r.scheduled_headway_sec AS DOUBLE), 0.0), 3) AS headway_ratio,
    (
        r.actual_headway_sec > 7200
        OR (r.service_date <> r.prev_service_date AND r.actual_headway_sec > 3600)
        OR (r.scheduled_headway_sec IS NOT NULL AND r.actual_headway_sec > GREATEST(5400, 4 * r.scheduled_headway_sec))
    ) AS is_service_break,
    CASE
        WHEN r.actual_headway_sec > 7200
          OR (r.service_date <> r.prev_service_date AND r.actual_headway_sec > 3600)
          OR (r.scheduled_headway_sec IS NOT NULL AND r.actual_headway_sec > GREATEST(5400, 4 * r.scheduled_headway_sec))
            THEN FALSE
        WHEN r.scheduled_headway_sec IS NOT NULL
            THEN r.actual_headway_sec < 0.5 * r.scheduled_headway_sec
        ELSE r.actual_headway_sec <= 180
    END AS is_bunched,
    (
        r.scheduled_headway_sec IS NOT NULL
        AND r.actual_headway_sec > 1.5 * r.scheduled_headway_sec
        AND r.actual_headway_sec <= LEAST(7200, GREATEST(5400, 4 * r.scheduled_headway_sec))
        AND NOT (r.service_date <> r.prev_service_date AND r.actual_headway_sec > 3600)
    ) AS is_gap,
    CASE
        WHEN r.scheduled_headway_sec IS NULL THEN NULL
        WHEN r.actual_headway_sec > 7200
          OR (r.service_date <> r.prev_service_date AND r.actual_headway_sec > 3600)
          OR r.actual_headway_sec > GREATEST(5400, 4 * r.scheduled_headway_sec)
            THEN NULL
        ELSE ABS(r.actual_headway_sec - r.scheduled_headway_sec) <= GREATEST(90.0, 0.25 * r.scheduled_headway_sec)
    END AS is_adherent,
    CASE
        WHEN r.actual_headway_sec > 7200
          OR (r.service_date <> r.prev_service_date AND r.actual_headway_sec > 3600)
          OR (r.scheduled_headway_sec IS NOT NULL AND r.actual_headway_sec > GREATEST(5400, 4 * r.scheduled_headway_sec))
            THEN 'service_break'
        WHEN (r.scheduled_headway_sec IS NOT NULL AND r.actual_headway_sec < 0.5 * r.scheduled_headway_sec)
          OR (r.scheduled_headway_sec IS NULL AND r.actual_headway_sec <= 180)
            THEN 'bunched'
        WHEN r.scheduled_headway_sec IS NOT NULL AND r.actual_headway_sec > 1.5 * r.scheduled_headway_sec
            THEN 'gap'
        WHEN r.scheduled_headway_sec IS NOT NULL
         AND ABS(r.actual_headway_sec - r.scheduled_headway_sec) <= GREATEST(90.0, 0.25 * r.scheduled_headway_sec)
            THEN 'on_target'
        ELSE 'off_target'
    END AS headway_status
FROM resolved r
JOIN {{ source('gtfs_static', 'stops') }} s
    ON s.city_id = r.city_id
   AND s.stop_id = r.stop_id
LEFT JOIN {{ ref('route_catalog') }} rc
    ON rc.city_id = r.city_id
   AND rc.route_id = r.route_id
   AND rc.direction_id = r.direction_id
