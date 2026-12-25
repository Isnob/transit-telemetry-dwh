-- Почасовой профиль надёжности маршрутов (для 24-часовых пульсов, пиков и тепловых карт)
SELECT
    city_id,
    route_id,
    route_short_name,
    transport_mode,
    direction_id,
    day_type,
    local_hour,
    time_band,
    COUNT(*) AS valid_headways_cnt,
    COUNT_IF(scheduled_headway_sec IS NOT NULL) AS matched_headways_cnt,
    COUNT(DISTINCT vehicle_id) AS active_vehicles_cnt,
    ROUND(AVG(CAST(actual_headway_sec AS DOUBLE)) / 60.0, 1) AS avg_actual_headway_min,
    ROUND(AVG(CAST(scheduled_headway_sec AS DOUBLE)) / 60.0, 1) AS avg_scheduled_headway_min,
    ROUND(
        (
            SUM(POWER(CAST(actual_headway_sec AS DOUBLE), 2))
            / NULLIF(2.0 * SUM(CAST(actual_headway_sec AS DOUBLE)), 0.0)
        ) / 60.0,
        2
    ) AS awt_min,
    ROUND(
        (
            SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN POWER(CAST(scheduled_headway_sec AS DOUBLE), 2) END)
            / NULLIF(2.0 * SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN CAST(scheduled_headway_sec AS DOUBLE) END), 0.0)
        ) / 60.0,
        2
    ) AS swt_min,
    ROUND(
        (
            (
                SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN POWER(CAST(actual_headway_sec AS DOUBLE), 2) END)
                / NULLIF(2.0 * SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN CAST(actual_headway_sec AS DOUBLE) END), 0.0)
            )
            - (
                SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN POWER(CAST(scheduled_headway_sec AS DOUBLE), 2) END)
                / NULLIF(2.0 * SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN CAST(scheduled_headway_sec AS DOUBLE) END), 0.0)
            )
        ) / 60.0,
        2
    ) AS ewt_min,
    ROUND(100e0 * AVG(CASE WHEN is_adherent IS NOT NULL THEN CASE WHEN is_adherent THEN 1e0 ELSE 0e0 END END), 1) AS headway_adherence_pct,
    ROUND(100e0 * AVG(CASE WHEN is_bunched THEN 1e0 ELSE 0e0 END), 1) AS bunching_rate_pct,
    ROUND(100e0 * AVG(CASE WHEN is_gap THEN 1e0 ELSE 0e0 END), 1) AS gap_rate_pct
FROM {{ ref('mart_headways') }}
WHERE NOT is_service_break
GROUP BY
    city_id,
    route_id,
    route_short_name,
    transport_mode,
    direction_id,
    day_type,
    local_hour,
    time_band
