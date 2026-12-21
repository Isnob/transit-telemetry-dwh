-- 1D-профиль надёжности вдоль маршрута (от 0.0 до 1.0): рост EWT и «паровозиков» от старта к финишу (Trino SQL)
WITH ranked_tracks AS (
    SELECT
        city_id,
        route_id,
        direction_id,
        shape_id,
        ROW_NUMBER() OVER (
            PARTITION BY city_id, route_id, direction_id
            ORDER BY length_m DESC, shape_id ASC
        ) AS rn
    FROM {{ ref('route_tracks') }}
),
main_tracks AS (
    SELECT city_id, route_id, direction_id, shape_id
    FROM ranked_tracks
    WHERE rn = 1
),
stop_band AS (
    SELECT
        h.city_id,
        h.route_id,
        h.direction_id,
        h.stop_id,
        h.time_band,
        COUNT(*) AS band_cnt,
        COUNT_IF(h.scheduled_headway_sec IS NOT NULL) AS band_matched_cnt,
        SUM(CASE WHEN h.scheduled_headway_sec IS NOT NULL THEN POWER(CAST(h.actual_headway_sec AS DOUBLE), 2) END)
            / NULLIF(2.0 * SUM(CASE WHEN h.scheduled_headway_sec IS NOT NULL THEN CAST(h.actual_headway_sec AS DOUBLE) END), 0.0) AS band_awt_matched_sec,
        SUM(CASE WHEN h.scheduled_headway_sec IS NOT NULL THEN POWER(CAST(h.scheduled_headway_sec AS DOUBLE), 2) END)
            / NULLIF(2.0 * SUM(CASE WHEN h.scheduled_headway_sec IS NOT NULL THEN CAST(h.scheduled_headway_sec AS DOUBLE) END), 0.0) AS band_swt_sec
    FROM {{ ref('mart_headways') }} h
    WHERE NOT h.is_service_break
    GROUP BY h.city_id, h.route_id, h.direction_id, h.stop_id, h.time_band
),
stop_ewt AS (
    SELECT
        city_id,
        route_id,
        direction_id,
        stop_id,
        ROUND(
            (
                (SUM(CASE WHEN band_matched_cnt > 0 THEN band_awt_matched_sec * band_matched_cnt END) / NULLIF(SUM(band_matched_cnt), 0))
                - (SUM(CASE WHEN band_matched_cnt > 0 THEN band_swt_sec * band_matched_cnt END) / NULLIF(SUM(band_matched_cnt), 0))
            ) / 60.0,
            2
        ) AS ewt_min
    FROM stop_band
    GROUP BY city_id, route_id, direction_id, stop_id
),
stop_agg AS (
    SELECT
        city_id,
        route_id,
        direction_id,
        stop_id,
        MAX(stop_name) AS stop_name,
        AVG(stop_lat) AS stop_lat,
        AVG(stop_lon) AS stop_lon,
        COUNT(*) AS valid_headways_cnt,
        ROUND(AVG(CAST(actual_headway_sec AS DOUBLE)) / 60.0, 1) AS avg_actual_headway_min,
        ROUND(AVG(CAST(scheduled_headway_sec AS DOUBLE)) / 60.0, 1) AS avg_scheduled_headway_min,
        ROUND(100e0 * AVG(CASE WHEN is_bunched THEN 1e0 ELSE 0e0 END), 1) AS bunching_rate_pct,
        ROUND(100e0 * AVG(CASE WHEN is_gap THEN 1e0 ELSE 0e0 END), 1) AS gap_rate_pct,
        ROUND(100e0 * AVG(CASE WHEN is_adherent IS NOT NULL THEN CASE WHEN is_adherent THEN 1e0 ELSE 0e0 END END), 1) AS headway_adherence_pct
    FROM {{ ref('mart_headways') }}
    WHERE NOT is_service_break
    GROUP BY city_id, route_id, direction_id, stop_id
)
SELECT
    rs.city_id,
    rs.route_id,
    rs.direction_id,
    rs.stop_id,
    ROW_NUMBER() OVER (
        PARTITION BY rs.city_id, rs.route_id, rs.direction_id
        ORDER BY rs.stop_pos ASC, rs.stop_id ASC
    ) AS stop_order,
    ROUND(rs.stop_pos, 4) AS stop_pos,
    COALESCE(sa.stop_name, s.stop_name) AS stop_name,
    COALESCE(sa.stop_lat, s.stop_lat) AS stop_lat,
    COALESCE(sa.stop_lon, s.stop_lon) AS stop_lon,
    COALESCE(sa.valid_headways_cnt, 0) AS valid_headways_cnt,
    sa.avg_actual_headway_min,
    sa.avg_scheduled_headway_min,
    se.ewt_min,
    sa.bunching_rate_pct,
    sa.gap_rate_pct,
    sa.headway_adherence_pct
FROM {{ ref('route_stops') }} rs
JOIN main_tracks mt
    ON mt.city_id = rs.city_id
   AND mt.route_id = rs.route_id
   AND mt.direction_id = rs.direction_id
   AND mt.shape_id = rs.shape_id
JOIN {{ source('gtfs_static', 'stops') }} s
    ON s.city_id = rs.city_id
   AND s.stop_id = rs.stop_id
LEFT JOIN stop_agg sa
    ON sa.city_id = rs.city_id
   AND sa.route_id = rs.route_id
   AND sa.direction_id = rs.direction_id
   AND sa.stop_id = rs.stop_id
LEFT JOIN stop_ewt se
    ON se.city_id = rs.city_id
   AND se.route_id = rs.route_id
   AND se.direction_id = rs.direction_id
   AND se.stop_id = rs.stop_id
