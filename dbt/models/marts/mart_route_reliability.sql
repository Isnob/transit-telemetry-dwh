-- Паспорт надёжности маршрутов (стратифицированные AWT/SWT/EWT по time_band, Headway CV, Regularity, Commercial Speed, Reliability Score 0–100)
WITH headway_by_band AS (
    -- Стратификация по time_band исключает искусственное завышение AWT/SWT при смешивании пиковых и ночных интервалов
    SELECT
        city_id,
        route_id,
        direction_id,
        time_band,
        COUNT(*) AS band_cnt,
        COUNT_IF(scheduled_headway_sec IS NOT NULL) AS band_matched_cnt,
        SUM(POWER(CAST(actual_headway_sec AS DOUBLE), 2))
            / NULLIF(2.0 * SUM(CAST(actual_headway_sec AS DOUBLE)), 0.0) AS band_awt_sec,
        SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN POWER(CAST(actual_headway_sec AS DOUBLE), 2) END)
            / NULLIF(2.0 * SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN CAST(actual_headway_sec AS DOUBLE) END), 0.0) AS band_awt_matched_sec,
        SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN POWER(CAST(scheduled_headway_sec AS DOUBLE), 2) END)
            / NULLIF(2.0 * SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN CAST(scheduled_headway_sec AS DOUBLE) END), 0.0) AS band_swt_sec
    FROM {{ ref('mart_headways') }}
    WHERE NOT is_service_break
    GROUP BY city_id, route_id, direction_id, time_band
),
wait_agg AS (
    SELECT
        city_id,
        route_id,
        direction_id,
        SUM(band_awt_sec * band_cnt) / NULLIF(SUM(band_cnt), 0) AS awt_sec,
        SUM(CASE WHEN band_matched_cnt > 0 THEN band_awt_matched_sec * band_matched_cnt END)
            / NULLIF(SUM(band_matched_cnt), 0) AS awt_matched_sec,
        SUM(CASE WHEN band_matched_cnt > 0 THEN band_swt_sec * band_matched_cnt END)
            / NULLIF(SUM(band_matched_cnt), 0) AS swt_sec
    FROM headway_by_band
    GROUP BY city_id, route_id, direction_id
),
headway_agg AS (
    SELECT
        city_id,
        route_id,
        direction_id,
        COUNT(*) AS valid_headways_cnt,
        COUNT(DISTINCT vehicle_id) AS headway_vehicles_cnt,
        COUNT(DISTINCT service_date) AS observed_days_cnt,
        AVG(CAST(actual_headway_sec AS DOUBLE)) AS avg_actual_headway_sec,
        approx_percentile(CAST(actual_headway_sec AS DOUBLE), 0.5) AS median_actual_headway_sec,
        approx_percentile(CAST(actual_headway_sec AS DOUBLE), 0.9) AS p90_actual_headway_sec,
        STDDEV_POP(CAST(actual_headway_sec AS DOUBLE)) AS std_actual_headway_sec,
        AVG(CAST(scheduled_headway_sec AS DOUBLE)) AS avg_scheduled_headway_sec,
        100e0 * AVG(CASE WHEN is_bunched THEN 1e0 ELSE 0e0 END) AS bunching_rate_pct,
        100e0 * AVG(CASE WHEN is_gap THEN 1e0 ELSE 0e0 END) AS gap_rate_pct,
        100e0 * AVG(CASE WHEN is_adherent IS NOT NULL THEN CASE WHEN is_adherent THEN 1e0 ELSE 0e0 END END) AS headway_adherence_pct,
        100e0 * AVG(CASE WHEN scheduled_headway_sec IS NOT NULL THEN 1e0 ELSE 0e0 END) AS schedule_match_pct
    FROM {{ ref('mart_headways') }}
    WHERE NOT is_service_break
    GROUP BY city_id, route_id, direction_id
),
trip_agg AS (
    SELECT
        city_id,
        route_id,
        direction_id,
        COUNT(*) AS completed_trips_cnt,
        COUNT(DISTINCT vehicle_id) AS active_vehicles_cnt,
        approx_percentile(CAST(duration_sec AS DOUBLE), 0.5) AS median_trip_duration_sec,
        approx_percentile(CAST(duration_sec AS DOUBLE), 0.9) AS p90_trip_duration_sec,
        STDDEV_POP(CAST(duration_sec AS DOUBLE)) / NULLIF(AVG(CAST(duration_sec AS DOUBLE)), 0.0) AS trip_duration_cv
    FROM {{ source('transit_facts', 'fct_trips') }}
    GROUP BY city_id, route_id, direction_id
),
base AS (
    SELECT
        rc.city_id,
        rc.route_id,
        rc.direction_id,
        rc.route_short_name,
        rc.route_long_name,
        rc.transport_mode,
        rc.operator_name,
        rc.is_circular,
        rc.is_night,
        rc.route_color,
        rc.track_length_m,
        rc.track_length_km,
        rc.stops_cnt,
        COALESCE(ta.completed_trips_cnt, 0) AS completed_trips_cnt,
        COALESCE(ta.active_vehicles_cnt, ha.headway_vehicles_cnt, 0) AS active_vehicles_cnt,
        COALESCE(ha.valid_headways_cnt, 0) AS valid_headways_cnt,
        COALESCE(ha.observed_days_cnt, 0) AS observed_days_cnt,
        ROUND(ha.avg_actual_headway_sec / 60.0, 1) AS avg_actual_headway_min,
        ROUND(ha.median_actual_headway_sec / 60.0, 1) AS median_actual_headway_min,
        ROUND(ha.p90_actual_headway_sec / 60.0, 1) AS p90_actual_headway_min,
        ROUND(ha.avg_scheduled_headway_sec / 60.0, 1) AS avg_scheduled_headway_min,
        ROUND(ha.std_actual_headway_sec / NULLIF(ha.avg_actual_headway_sec, 0.0), 3) AS headway_cv,
        ROUND(wa.awt_sec / 60.0, 2) AS awt_min,
        ROUND(wa.swt_sec / 60.0, 2) AS swt_min,
        ROUND((wa.awt_matched_sec - wa.swt_sec) / 60.0, 2) AS ewt_min,
        ROUND(ha.headway_adherence_pct, 1) AS headway_adherence_pct,
        ROUND(ha.bunching_rate_pct, 1) AS bunching_rate_pct,
        ROUND(ha.gap_rate_pct, 1) AS gap_rate_pct,
        ROUND(ha.schedule_match_pct, 1) AS schedule_match_pct,
        ROUND(ta.median_trip_duration_sec / 60.0, 1) AS median_trip_duration_min,
        ROUND(ta.p90_trip_duration_sec / 60.0, 1) AS p90_trip_duration_min,
        ROUND(ta.trip_duration_cv, 3) AS trip_duration_cv,
        ROUND(
            (CAST(rc.track_length_m AS DOUBLE) / NULLIF(ta.median_trip_duration_sec, 0.0)) * 3.6,
            1
        ) AS commercial_speed_kmh
    FROM {{ ref('route_catalog') }} rc
    JOIN headway_agg ha
        ON ha.city_id = rc.city_id
       AND ha.route_id = rc.route_id
       AND ha.direction_id = rc.direction_id
    LEFT JOIN wait_agg wa
        ON wa.city_id = rc.city_id
       AND wa.route_id = rc.route_id
       AND wa.direction_id = rc.direction_id
    LEFT JOIN trip_agg ta
        ON ta.city_id = rc.city_id
       AND ta.route_id = rc.route_id
       AND ta.direction_id = rc.direction_id
),
scored AS (
    SELECT
        b.*,
        ROUND(
            COALESCE(
                b.headway_adherence_pct,
                GREATEST(0.0, LEAST(100.0, 100.0 * (1.0 - COALESCE(b.headway_cv, 0.5))))
            ),
            1
        ) AS score_adherence_component,
        ROUND(GREATEST(0.0, LEAST(100.0, 100.0 * (1.0 - COALESCE(b.bunching_rate_pct, 0.0) / 30.0))), 1) AS score_bunching_component,
        ROUND(GREATEST(0.0, LEAST(100.0, 100.0 * (1.0 - COALESCE(b.gap_rate_pct, 0.0) / 25.0))), 1) AS score_gap_component,
        ROUND(
            GREATEST(
                0.0,
                LEAST(
                    100.0,
                    100.0 * (1.0 - GREATEST(0.0, COALESCE(b.ewt_min, 0.0)) / GREATEST(3.0, COALESCE(b.swt_min, 5.0)))
                )
            ),
            1
        ) AS score_ewt_component
    FROM base b
)
SELECT
    s.*,
    ROUND(
        0.40 * s.score_adherence_component
        + 0.25 * s.score_bunching_component
        + 0.20 * s.score_gap_component
        + 0.15 * s.score_ewt_component,
        1
    ) AS reliability_score,
    CASE
        WHEN (
            0.40 * s.score_adherence_component
            + 0.25 * s.score_bunching_component
            + 0.20 * s.score_gap_component
            + 0.15 * s.score_ewt_component
        ) >= 85.0 THEN 'A'
        WHEN (
            0.40 * s.score_adherence_component
            + 0.25 * s.score_bunching_component
            + 0.20 * s.score_gap_component
            + 0.15 * s.score_ewt_component
        ) >= 72.0 THEN 'B'
        WHEN (
            0.40 * s.score_adherence_component
            + 0.25 * s.score_bunching_component
            + 0.20 * s.score_gap_component
            + 0.15 * s.score_ewt_component
        ) >= 58.0 THEN 'C'
        WHEN (
            0.40 * s.score_adherence_component
            + 0.25 * s.score_bunching_component
            + 0.20 * s.score_gap_component
            + 0.15 * s.score_ewt_component
        ) >= 42.0 THEN 'D'
        ELSE 'F'
    END AS reliability_grade,
    CASE
        WHEN s.valid_headways_cnt >= 50 THEN 'high'
        WHEN s.valid_headways_cnt >= 15 THEN 'medium'
        ELSE 'low'
    END AS confidence_level
FROM scored s
