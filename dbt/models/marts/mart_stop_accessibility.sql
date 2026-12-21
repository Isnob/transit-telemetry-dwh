-- Фактическая и плановая частота подвоза по остановкам (стратифицированный по time_band EWT + источник для /api/v1/location-score)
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
        SUM(CASE WHEN time_band IN ('morning_peak', 'evening_peak') THEN CAST(actual_headway_sec AS DOUBLE) END) AS peak_actual_sum,
        COUNT_IF(time_band IN ('morning_peak', 'evening_peak')) AS peak_actual_cnt,
        SUM(CASE WHEN time_band IN ('morning_peak', 'evening_peak') AND scheduled_headway_sec IS NOT NULL THEN CAST(scheduled_headway_sec AS DOUBLE) END) AS peak_sched_sum,
        COUNT_IF(time_band IN ('morning_peak', 'evening_peak') AND scheduled_headway_sec IS NOT NULL) AS peak_sched_cnt,
        SUM(CASE WHEN local_hour BETWEEN 7 AND 21 THEN CAST(actual_headway_sec AS DOUBLE) END) AS day_actual_sum,
        COUNT_IF(local_hour BETWEEN 7 AND 21) AS day_actual_cnt,
        SUM(CASE WHEN local_hour BETWEEN 7 AND 21 AND scheduled_headway_sec IS NOT NULL THEN CAST(scheduled_headway_sec AS DOUBLE) END) AS day_sched_sum,
        COUNT_IF(local_hour BETWEEN 7 AND 21 AND scheduled_headway_sec IS NOT NULL) AS day_sched_cnt,
        (
            SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN POWER(CAST(actual_headway_sec AS DOUBLE), 2) END)
            / NULLIF(2.0 * SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN CAST(actual_headway_sec AS DOUBLE) END), 0.0)
        ) - (
            SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN POWER(CAST(scheduled_headway_sec AS DOUBLE), 2) END)
            / NULLIF(2.0 * SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN CAST(scheduled_headway_sec AS DOUBLE) END), 0.0)
        ) AS band_ewt_sec,
        COUNT_IF(is_bunched) AS bunched_cnt,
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
        SUM(peak_actual_sum) / NULLIF(SUM(peak_actual_cnt), 0) AS peak_actual_hw_sec,
        SUM(peak_sched_sum) / NULLIF(SUM(peak_sched_cnt), 0) AS peak_sched_hw_sec,
        SUM(day_actual_sum) / NULLIF(SUM(day_actual_cnt), 0) AS day_actual_hw_sec,
        SUM(day_sched_sum) / NULLIF(SUM(day_sched_cnt), 0) AS day_sched_hw_sec,
        SUM(CASE WHEN band_matched_cnt > 0 THEN band_ewt_sec * band_matched_cnt END) / NULLIF(SUM(band_matched_cnt), 0) AS route_stop_ewt_sec,
        CAST(SUM(bunched_cnt) AS DOUBLE) / NULLIF(SUM(band_valid_cnt), 0) AS bunching_rate,
        CAST(SUM(adherent_cnt) AS DOUBLE) / NULLIF(SUM(adherent_total_cnt), 0) AS adherence_rate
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
)
SELECT
    city_id,
    stop_id,
    stop_name,
    stop_lat,
    stop_lon,
    COUNT(DISTINCT route_id) AS routes_cnt,
    ARRAY_JOIN(ARRAY_SORT(ARRAY_AGG(DISTINCT transport_mode)), ',') AS modes_csv,
    ARRAY_JOIN(ARRAY_SORT(ARRAY_AGG(DISTINCT route_short_name)), ',') AS routes_csv,
    SUM(valid_headways_cnt) AS valid_headways_cnt,
    -- Ограничение снизу 180с на 1 направление (<= 20 ТС/час на ветку) защищает от выбросов при единичных пачках
    ROUND(
        SUM(
            CASE
                WHEN peak_actual_hw_sec IS NOT NULL THEN 3600.0 / GREATEST(180.0, peak_actual_hw_sec)
                WHEN day_actual_hw_sec IS NOT NULL THEN 3600.0 / GREATEST(180.0, day_actual_hw_sec)
                ELSE 0.0
            END
        ),
        2
    ) AS actual_departures_per_hour_peak,
    ROUND(
        SUM(
            CASE
                WHEN peak_sched_hw_sec IS NOT NULL THEN 3600.0 / GREATEST(180.0, peak_sched_hw_sec)
                WHEN day_sched_hw_sec IS NOT NULL THEN 3600.0 / GREATEST(180.0, day_sched_hw_sec)
                ELSE 0.0
            END
        ),
        2
    ) AS scheduled_departures_per_hour_peak,
    ROUND(
        SUM(
            CASE
                WHEN day_actual_hw_sec IS NOT NULL THEN 3600.0 / GREATEST(180.0, day_actual_hw_sec)
                ELSE 0.0
            END
        ),
        2
    ) AS actual_departures_per_hour_day,
    -- Взвешенный по наблюдениям EWT маршрутов на остановке (без межмаршрутного смешивания дисперсий)
    ROUND(
        (SUM(CASE WHEN matched_cnt > 0 THEN route_stop_ewt_sec * matched_cnt END) / NULLIF(SUM(matched_cnt), 0)) / 60.0,
        2
    ) AS stop_ewt_min,
    ROUND(100.0 * SUM(bunching_rate * valid_headways_cnt) / NULLIF(SUM(valid_headways_cnt), 0), 1) AS stop_bunching_rate_pct,
    ROUND(100.0 * SUM(COALESCE(adherence_rate, 0.0) * matched_cnt) / NULLIF(SUM(matched_cnt), 0), 1) AS stop_adherence_pct
FROM stop_route_rates
GROUP BY city_id, stop_id, stop_name, stop_lat, stop_lon
