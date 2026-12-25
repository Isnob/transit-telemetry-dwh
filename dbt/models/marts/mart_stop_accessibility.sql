-- Фактическая и плановая частота подвоза по остановкам (стратифицированный по time_band EWT + источник для /stops и /location-score)
WITH stop_route_band AS (
    SELECT
        city_id,
        stop_id,
        stop_name,
        stop_lat,
        stop_lon,
        route_id,
        route_short_name,
        transport_mode,
        direction_id,
        time_band,
        COUNT(*) AS band_valid_cnt,
        COUNT_IF(scheduled_headway_sec IS NOT NULL) AS band_matched_cnt,
        SUM(CAST(actual_headway_sec AS DOUBLE)) AS all_actual_sum,
        SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN CAST(scheduled_headway_sec AS DOUBLE) END) AS all_sched_sum,
        SUM(CASE WHEN time_band IN ('morning_peak', 'evening_peak') THEN CAST(actual_headway_sec AS DOUBLE) END) AS peak_actual_sum,
        COUNT_IF(time_band IN ('morning_peak', 'evening_peak')) AS peak_actual_cnt,
        SUM(CASE WHEN time_band IN ('morning_peak', 'evening_peak') AND scheduled_headway_sec IS NOT NULL THEN CAST(scheduled_headway_sec AS DOUBLE) END) AS peak_sched_sum,
        COUNT_IF(time_band IN ('morning_peak', 'evening_peak') AND scheduled_headway_sec IS NOT NULL) AS peak_sched_cnt,
        SUM(CASE WHEN local_hour BETWEEN 7 AND 21 THEN CAST(actual_headway_sec AS DOUBLE) END) AS day_actual_sum,
        COUNT_IF(local_hour BETWEEN 7 AND 21) AS day_actual_cnt,
        SUM(CASE WHEN local_hour BETWEEN 7 AND 21 AND scheduled_headway_sec IS NOT NULL THEN CAST(scheduled_headway_sec AS DOUBLE) END) AS day_sched_sum,
        COUNT_IF(local_hour BETWEEN 7 AND 21 AND scheduled_headway_sec IS NOT NULL) AS day_sched_cnt,
        (
            SUM(POWER(CAST(actual_headway_sec AS DOUBLE), 2))
            / NULLIF(2.0 * SUM(CAST(actual_headway_sec AS DOUBLE)), 0.0)
        ) AS band_awt_sec,
        (
            SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN POWER(CAST(scheduled_headway_sec AS DOUBLE), 2) END)
            / NULLIF(2.0 * SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN CAST(scheduled_headway_sec AS DOUBLE) END), 0.0)
        ) AS band_swt_sec,
        (
            SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN POWER(CAST(actual_headway_sec AS DOUBLE), 2) END)
            / NULLIF(2.0 * SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN CAST(actual_headway_sec AS DOUBLE) END), 0.0)
        ) - (
            SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN POWER(CAST(scheduled_headway_sec AS DOUBLE), 2) END)
            / NULLIF(2.0 * SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN CAST(scheduled_headway_sec AS DOUBLE) END), 0.0)
        ) AS band_ewt_sec,
        COUNT_IF(is_bunched) AS bunched_cnt,
        COUNT_IF(is_gap) AS gap_cnt,
        COUNT_IF(is_adherent) AS adherent_cnt,
        COUNT_IF(is_adherent IS NOT NULL) AS adherent_total_cnt
    FROM {{ ref('mart_headways') }}
    WHERE NOT is_service_break
    GROUP BY
        city_id,
        stop_id,
        stop_name,
        stop_lat,
        stop_lon,
        route_id,
        route_short_name,
        transport_mode,
        direction_id,
        time_band
),
stop_route_rates AS (
    SELECT
        city_id,
        stop_id,
        stop_name,
        stop_lat,
        stop_lon,
        route_id,
        route_short_name,
        transport_mode,
        direction_id,
        SUM(band_valid_cnt) AS valid_headways_cnt,
        SUM(band_matched_cnt) AS matched_cnt,
        SUM(all_actual_sum) / NULLIF(SUM(band_valid_cnt), 0) AS all_actual_hw_sec,
        SUM(all_sched_sum) / NULLIF(SUM(band_matched_cnt), 0) AS all_sched_hw_sec,
        SUM(peak_actual_sum) / NULLIF(SUM(peak_actual_cnt), 0) AS peak_actual_hw_sec,
        SUM(peak_sched_sum) / NULLIF(SUM(peak_sched_cnt), 0) AS peak_sched_hw_sec,
        SUM(day_actual_sum) / NULLIF(SUM(day_actual_cnt), 0) AS day_actual_hw_sec,
        SUM(day_sched_sum) / NULLIF(SUM(day_sched_cnt), 0) AS day_sched_hw_sec,
        SUM(band_awt_sec * band_valid_cnt) / NULLIF(SUM(band_valid_cnt), 0) AS route_stop_awt_sec,
        SUM(CASE WHEN band_matched_cnt > 0 THEN band_swt_sec * band_matched_cnt END) / NULLIF(SUM(band_matched_cnt), 0) AS route_stop_swt_sec,
        SUM(CASE WHEN band_matched_cnt > 0 THEN band_ewt_sec * band_matched_cnt END) / NULLIF(SUM(band_matched_cnt), 0) AS route_stop_ewt_sec,
        SUM(bunched_cnt) AS bunched_cnt,
        SUM(gap_cnt) AS gap_cnt,
        SUM(adherent_cnt) AS adherent_cnt,
        SUM(adherent_total_cnt) AS adherent_total_cnt
    FROM stop_route_band
    GROUP BY
        city_id,
        stop_id,
        stop_name,
        stop_lat,
        stop_lon,
        route_id,
        route_short_name,
        transport_mode,
        direction_id
    HAVING SUM(band_valid_cnt) >= 2
),
stop_route_resolved AS (
    SELECT
        *,
        CASE
            WHEN COALESCE(peak_actual_hw_sec, day_actual_hw_sec, all_actual_hw_sec) IS NOT NULL
                THEN 3600.0 / GREATEST(CASE WHEN valid_headways_cnt >= 5 THEN 120.0 ELSE 180.0 END, COALESCE(peak_actual_hw_sec, day_actual_hw_sec, all_actual_hw_sec))
            ELSE 0.0
        END AS act_peak_rate,
        CASE
            WHEN COALESCE(peak_sched_hw_sec, day_sched_hw_sec, all_sched_hw_sec) IS NOT NULL
                THEN 3600.0 / GREATEST(120.0, COALESCE(peak_sched_hw_sec, day_sched_hw_sec, all_sched_hw_sec))
            ELSE 0.0
        END AS sched_peak_rate,
        CASE
            WHEN COALESCE(day_actual_hw_sec, all_actual_hw_sec) IS NOT NULL
                THEN 3600.0 / GREATEST(CASE WHEN valid_headways_cnt >= 5 THEN 120.0 ELSE 180.0 END, COALESCE(day_actual_hw_sec, all_actual_hw_sec))
            ELSE 0.0
        END AS act_day_rate,
        CASE
            WHEN COALESCE(day_sched_hw_sec, all_sched_hw_sec) IS NOT NULL
                THEN 3600.0 / GREATEST(120.0, COALESCE(day_sched_hw_sec, all_sched_hw_sec))
            ELSE 0.0
        END AS sched_day_rate,
        CASE
            WHEN all_actual_hw_sec IS NOT NULL
                THEN 3600.0 / GREATEST(CASE WHEN valid_headways_cnt >= 5 THEN 120.0 ELSE 180.0 END, all_actual_hw_sec)
            ELSE 0.0
        END AS act_avg_rate,
        CASE
            WHEN all_sched_hw_sec IS NOT NULL THEN 3600.0 / GREATEST(120.0, all_sched_hw_sec)
            ELSE 0.0
        END AS sched_avg_rate
    FROM stop_route_rates
)
SELECT
    city_id,
    stop_id,
    stop_name,
    stop_lat,
    stop_lon,
    COUNT(DISTINCT route_id) AS routes_cnt,
    COUNT(*) AS directions_cnt,
    ARRAY_JOIN(ARRAY_SORT(ARRAY_AGG(DISTINCT transport_mode)), ',') AS modes_csv,
    ARRAY_JOIN(ARRAY_SORT(ARRAY_AGG(DISTINCT route_short_name)), ',') AS routes_csv,
    ARRAY_JOIN(
        ARRAY_SORT(
            ARRAY_AGG(
                transport_mode
                || '|' || route_id
                || '|' || route_short_name
                || '|' || CAST(direction_id AS VARCHAR)
                || '|' || CAST(ROUND(act_peak_rate, 3) AS VARCHAR)
                || '|' || CAST(ROUND(sched_peak_rate, 3) AS VARCHAR)
            )
        ),
        ';'
    ) AS route_supply_encoded,
    SUM(valid_headways_cnt) AS valid_headways_cnt,
    ROUND(SUM(act_peak_rate), 2) AS actual_departures_per_hour_peak,
    ROUND(SUM(sched_peak_rate), 2) AS scheduled_departures_per_hour_peak,
    ROUND(SUM(act_day_rate), 2) AS actual_departures_per_hour_day,
    ROUND(SUM(sched_day_rate), 2) AS scheduled_departures_per_hour_day,
    ROUND(SUM(act_avg_rate), 2) AS actual_departures_per_hour_avg,
    ROUND(SUM(sched_avg_rate), 2) AS scheduled_departures_per_hour_avg,
    ROUND(
        (SUM(route_stop_awt_sec * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0)) / 60.0,
        2
    ) AS stop_awt_min,
    ROUND(
        (SUM(CASE WHEN matched_cnt > 0 THEN route_stop_swt_sec * matched_cnt END) / NULLIF(SUM(matched_cnt), 0)) / 60.0,
        2
    ) AS stop_swt_min,
    -- Взвешенный по наблюдениям EWT маршрутов на остановке (без межмаршрутного смешивания дисперсий)
    ROUND(
        (SUM(CASE WHEN matched_cnt > 0 THEN route_stop_ewt_sec * matched_cnt END) / NULLIF(SUM(matched_cnt), 0)) / 60.0,
        2
    ) AS stop_ewt_min,
    ROUND(100.0 * CAST(SUM(bunched_cnt) AS DOUBLE) / NULLIF(SUM(valid_headways_cnt), 0), 1) AS stop_bunching_rate_pct,
    ROUND(100.0 * CAST(SUM(gap_cnt) AS DOUBLE) / NULLIF(SUM(valid_headways_cnt), 0), 1) AS stop_gap_rate_pct,
    ROUND(100.0 * CAST(SUM(adherent_cnt) AS DOUBLE) / NULLIF(SUM(adherent_total_cnt), 0), 1) AS stop_adherence_pct
FROM stop_route_resolved
GROUP BY city_id, stop_id, stop_name, stop_lat, stop_lon
