-- Фактическая и плановая частота подвоза по остановкам (стратифицированный EWT + источник для /api/v1/location-score)
WITH stop_route_rates AS (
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
        COUNT(*) AS valid_headways_cnt,
        COUNT_IF(scheduled_headway_sec IS NOT NULL) AS matched_cnt,
        AVG(CASE WHEN time_band IN ('morning_peak', 'evening_peak') THEN CAST(actual_headway_sec AS DOUBLE) END) AS peak_actual_hw_sec,
        AVG(CASE WHEN time_band IN ('morning_peak', 'evening_peak') THEN CAST(scheduled_headway_sec AS DOUBLE) END) AS peak_sched_hw_sec,
        AVG(CASE WHEN local_hour BETWEEN 7 AND 21 THEN CAST(actual_headway_sec AS DOUBLE) END) AS day_actual_hw_sec,
        AVG(CASE WHEN local_hour BETWEEN 7 AND 21 THEN CAST(scheduled_headway_sec AS DOUBLE) END) AS day_sched_hw_sec,
        (
            SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN POWER(CAST(actual_headway_sec AS DOUBLE), 2) END)
            / NULLIF(2.0 * SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN CAST(actual_headway_sec AS DOUBLE) END), 0.0)
        ) - (
            SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN POWER(CAST(scheduled_headway_sec AS DOUBLE), 2) END)
            / NULLIF(2.0 * SUM(CASE WHEN scheduled_headway_sec IS NOT NULL THEN CAST(scheduled_headway_sec AS DOUBLE) END), 0.0)
        ) AS route_stop_ewt_sec,
        AVG(CASE WHEN is_bunched THEN 1.0 ELSE 0.0 END) AS bunching_rate,
        AVG(CASE WHEN is_adherent IS NOT NULL THEN CASE WHEN is_adherent THEN 1.0 ELSE 0.0 END END) AS adherence_rate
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
        direction_id
    HAVING COUNT(*) >= 2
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
