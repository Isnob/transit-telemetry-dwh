-- Аудит перевозчиков по модели брутто-контрактов (стратифицированный EWT, SLA регулярности, срывы и риск штрафов)
WITH route_band_op AS (
    SELECT
        city_id,
        operator_name,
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
    GROUP BY city_id, operator_name, transport_mode, route_id, direction_id, time_band
),
wait_by_op AS (
    SELECT
        city_id,
        operator_name,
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
    FROM route_band_op
    GROUP BY city_id, operator_name, transport_mode
),
headway_by_op AS (
    SELECT
        city_id,
        operator_name,
        transport_mode,
        COUNT(*) AS valid_headways_cnt,
        COUNT(DISTINCT vehicle_id) AS active_vehicles_cnt,
        ROUND(100e0 * AVG(CASE WHEN is_adherent IS NOT NULL THEN CASE WHEN is_adherent THEN 1e0 ELSE 0e0 END END), 1) AS regularity_pct,
        ROUND(100e0 * AVG(CASE WHEN NOT is_bunched AND NOT is_gap THEN 1e0 ELSE 0e0 END), 1) AS no_anomaly_rate_pct,
        ROUND(100e0 * AVG(CASE WHEN is_bunched THEN 1e0 ELSE 0e0 END), 1) AS bunching_rate_pct,
        ROUND(100e0 * AVG(CASE WHEN is_gap THEN 1e0 ELSE 0e0 END), 1) AS gap_rate_pct
    FROM {{ ref('mart_headways') }}
    WHERE NOT is_service_break
    GROUP BY city_id, operator_name, transport_mode
),
route_by_op AS (
    SELECT
        city_id,
        operator_name,
        transport_mode,
        COUNT(DISTINCT route_id) AS routes_cnt,
        SUM(completed_trips_cnt) AS completed_trips_cnt,
        ROUND(AVG(commercial_speed_kmh), 1) AS avg_commercial_speed_kmh,
        ROUND(AVG(reliability_score), 1) AS avg_reliability_score,
        COUNT(DISTINCT CASE WHEN headway_adherence_pct IS NOT NULL AND headway_adherence_pct < 85.0 THEN route_id END) AS routes_below_85_sla_cnt
    FROM {{ ref('mart_route_reliability') }}
    GROUP BY city_id, operator_name, transport_mode
)
SELECT
    h.city_id,
    h.operator_name,
    h.transport_mode,
    COALESCE(r.routes_cnt, 0) AS routes_cnt,
    COALESCE(r.completed_trips_cnt, 0) AS completed_trips_cnt,
    h.active_vehicles_cnt,
    h.valid_headways_cnt,
    h.regularity_pct,
    h.no_anomaly_rate_pct,
    h.bunching_rate_pct,
    h.gap_rate_pct,
    w.awt_min,
    w.swt_min,
    w.ewt_min,
    r.avg_commercial_speed_kmh,
    r.avg_reliability_score,
    COALESCE(r.routes_below_85_sla_cnt, 0) AS routes_below_85_sla_cnt,
    ROUND(COALESCE(h.regularity_pct, h.no_anomaly_rate_pct, 0.0) - 85.0, 1) AS sla_gap_vs_85_pp,
    CASE
        WHEN COALESCE(h.regularity_pct, h.no_anomaly_rate_pct, 0.0) >= 85.0 THEN 'low'
        WHEN COALESCE(h.regularity_pct, h.no_anomaly_rate_pct, 0.0) >= 75.0 THEN 'medium'
        WHEN COALESCE(h.regularity_pct, h.no_anomaly_rate_pct, 0.0) >= 65.0 THEN 'high'
        ELSE 'critical'
    END AS penalty_risk_tier
FROM headway_by_op h
LEFT JOIN wait_by_op w
    ON w.city_id = h.city_id
   AND w.operator_name = h.operator_name
   AND w.transport_mode = h.transport_mode
LEFT JOIN route_by_op r
    ON r.city_id = h.city_id
   AND r.operator_name = h.operator_name
   AND r.transport_mode = h.transport_mode
