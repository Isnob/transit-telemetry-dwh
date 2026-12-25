-- Ежедневная динамика KPI транспортной сети по городам и видам транспорта (стратифицированные AWT/SWT/EWT без межмаршрутного искажения)
WITH route_band_daily AS (
    SELECT
        city_id,
        service_date,
        day_type,
        transport_mode,
        route_id,
        direction_id,
        time_band,
        COUNT(*) AS strata_cnt,
        COUNT_IF(scheduled_headway_sec IS NOT NULL) AS strata_matched_cnt,
        SUM(POWER(CAST(actual_headway_sec AS DOUBLE), 2))
            / NULLIF(2.0 * SUM(CAST(actual_headway_sec AS DOUBLE)), 0.0) AS strata_awt_sec,
        SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN POWER(CAST(actual_headway_sec AS DOUBLE), 2) END)
            / NULLIF(2.0 * SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN CAST(actual_headway_sec AS DOUBLE) END), 0.0) AS strata_awt_matched_sec,
        SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN POWER(CAST(scheduled_headway_sec AS DOUBLE), 2) END)
            / NULLIF(2.0 * SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN CAST(scheduled_headway_sec AS DOUBLE) END), 0.0) AS strata_swt_sec
    FROM {{ ref('mart_headways') }}
    WHERE NOT is_service_break
    GROUP BY city_id, service_date, day_type, transport_mode, route_id, direction_id, time_band
),
wait_daily AS (
    SELECT
        city_id,
        service_date,
        day_type,
        transport_mode,
        ROUND((SUM(strata_awt_sec * strata_cnt) / NULLIF(SUM(strata_cnt), 0)) / 60.0, 2) AS awt_min,
        ROUND(
            (SUM(CASE WHEN strata_matched_cnt > 0 THEN strata_swt_sec * strata_matched_cnt END) / NULLIF(SUM(strata_matched_cnt), 0)) / 60.0,
            2
        ) AS swt_min,
        ROUND(
            (
                (SUM(CASE WHEN strata_matched_cnt > 0 THEN strata_awt_matched_sec * strata_matched_cnt END) / NULLIF(SUM(strata_matched_cnt), 0))
                - (SUM(CASE WHEN strata_matched_cnt > 0 THEN strata_swt_sec * strata_matched_cnt END) / NULLIF(SUM(strata_matched_cnt), 0))
            ) / 60.0,
            2
        ) AS ewt_min
    FROM route_band_daily
    GROUP BY city_id, service_date, day_type, transport_mode
),
headway_daily AS (
    SELECT
        city_id,
        service_date,
        day_type,
        transport_mode,
        COUNT(*) AS valid_headways_cnt,
        COUNT_IF(scheduled_headway_sec IS NOT NULL) AS matched_headways_cnt,
        COUNT(DISTINCT route_id) AS observed_routes_cnt,
        COUNT(DISTINCT vehicle_id) AS active_vehicles_cnt,
        ROUND(AVG(CAST(actual_headway_sec AS DOUBLE)) / 60.0, 1) AS avg_actual_headway_min,
        ROUND(100e0 * AVG(CASE WHEN is_adherent IS NOT NULL THEN CASE WHEN is_adherent THEN 1e0 ELSE 0e0 END END), 1) AS headway_adherence_pct,
        ROUND(100e0 * AVG(CASE WHEN is_bunched THEN 1e0 ELSE 0e0 END), 1) AS bunching_rate_pct,
        ROUND(100e0 * AVG(CASE WHEN is_gap THEN 1e0 ELSE 0e0 END), 1) AS gap_rate_pct
    FROM {{ ref('mart_headways') }}
    WHERE NOT is_service_break
    GROUP BY city_id, service_date, day_type, transport_mode
),
trips_daily AS (
    SELECT
        t.city_id,
        date_format(at_timezone(from_unixtime(t.start_ts), COALESCE(ci.timezone, 'UTC')), '%Y-%m-%d') AS service_date,
        COALESCE(rc.transport_mode, 'other') AS transport_mode,
        COUNT(*) AS completed_trips_cnt,
        ROUND(
            approx_percentile(
                (CAST(rc.track_length_m AS DOUBLE) / NULLIF(CAST(t.duration_sec AS DOUBLE), 0.0)) * 3.6,
                0.5
            ),
            1
        ) AS commercial_speed_kmh
    FROM {{ source('transit_facts', 'fct_trips') }} t
    LEFT JOIN {{ source('gtfs_static', 'cities') }} ci
        ON ci.city_id = t.city_id
    LEFT JOIN {{ ref('route_catalog') }} rc
        ON rc.city_id = t.city_id
       AND rc.route_id = t.route_id
       AND rc.direction_id = t.direction_id
    GROUP BY
        t.city_id,
        date_format(at_timezone(from_unixtime(t.start_ts), COALESCE(ci.timezone, 'UTC')), '%Y-%m-%d'),
        COALESCE(rc.transport_mode, 'other')
)
SELECT
    hd.city_id,
    hd.service_date,
    hd.day_type,
    hd.transport_mode,
    COALESCE(td.completed_trips_cnt, 0) AS completed_trips_cnt,
    hd.valid_headways_cnt,
    hd.matched_headways_cnt,
    hd.observed_routes_cnt,
    hd.active_vehicles_cnt,
    hd.avg_actual_headway_min,
    wd.awt_min,
    wd.swt_min,
    wd.ewt_min,
    hd.headway_adherence_pct,
    hd.bunching_rate_pct,
    hd.gap_rate_pct,
    td.commercial_speed_kmh,
    ROUND(
        0.40 * COALESCE(hd.headway_adherence_pct, 50.0)
        + 0.25 * GREATEST(0.0, LEAST(100.0, 100.0 * (1.0 - COALESCE(hd.bunching_rate_pct, 0.0) / 30.0)))
        + 0.20 * GREATEST(0.0, LEAST(100.0, 100.0 * (1.0 - COALESCE(hd.gap_rate_pct, 0.0) / 25.0)))
        + 0.15 * GREATEST(
            0.0,
            LEAST(100.0, 100.0 * (1.0 - GREATEST(0.0, COALESCE(wd.ewt_min, 0.0)) / GREATEST(3.0, COALESCE(wd.swt_min, 5.0))))
        ),
        1
    ) AS reliability_score
FROM headway_daily hd
LEFT JOIN wait_daily wd
    ON wd.city_id = hd.city_id
   AND wd.service_date = hd.service_date
   AND wd.day_type = hd.day_type
   AND wd.transport_mode = hd.transport_mode
LEFT JOIN trips_daily td
    ON td.city_id = hd.city_id
   AND td.service_date = hd.service_date
   AND td.transport_mode = hd.transport_mode
