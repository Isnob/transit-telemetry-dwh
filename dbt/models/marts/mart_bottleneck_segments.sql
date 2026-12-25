-- Узкие перегоны: свободный поток (P15), медиана (P50), хвост заторов (P90), TTI, BTI, пик/внепик и геометрия (Trino SQL)
WITH main_tracks AS (
    SELECT
        city_id,
        route_id,
        direction_id,
        shape_id,
        length_m
    FROM {{ ref('route_tracks') }}
    WHERE is_primary
),
ordered_route_stops AS (
    SELECT
        rs.city_id,
        rs.route_id,
        rs.direction_id,
        rs.shape_id,
        rs.stop_id,
        rs.stop_pos,
        ROW_NUMBER() OVER (
            PARTITION BY rs.city_id, rs.route_id, rs.direction_id, rs.shape_id
            ORDER BY rs.stop_pos ASC, rs.stop_id ASC
        ) AS stop_rank
    FROM {{ ref('route_stops') }} rs
    JOIN main_tracks mt
        ON mt.city_id = rs.city_id
       AND mt.route_id = rs.route_id
       AND mt.direction_id = rs.direction_id
       AND mt.shape_id = rs.shape_id
),
trip_stops AS (
    SELECT
        a.city_id,
        a.trip_id,
        a.route_id,
        a.direction_id,
        a.stop_id,
        a.arrival_ts,
        hour(at_timezone(from_unixtime(a.arrival_ts), COALESCE(ci.timezone, 'UTC'))) AS local_hour,
        ors.stop_pos,
        ors.stop_rank,
        mt.length_m
    FROM {{ source('transit_facts', 'fct_stop_arrivals') }} a
    JOIN main_tracks mt
        ON mt.city_id = a.city_id
       AND mt.route_id = a.route_id
       AND mt.direction_id = a.direction_id
    JOIN ordered_route_stops ors
        ON ors.city_id = a.city_id
       AND ors.route_id = a.route_id
       AND ors.direction_id = a.direction_id
       AND ors.shape_id = mt.shape_id
       AND ors.stop_id = a.stop_id
    LEFT JOIN {{ source('gtfs_static', 'cities') }} ci
        ON ci.city_id = a.city_id
),
segments AS (
    SELECT
        city_id,
        route_id,
        direction_id,
        local_hour,
        LAG(stop_id) OVER (PARTITION BY city_id, trip_id ORDER BY stop_rank) AS from_stop_id,
        stop_id AS to_stop_id,
        LAG(stop_pos) OVER (PARTITION BY city_id, trip_id ORDER BY stop_rank) AS from_stop_pos,
        stop_pos AS to_stop_pos,
        stop_rank - LAG(stop_rank) OVER (PARTITION BY city_id, trip_id ORDER BY stop_rank) AS stop_rank_diff,
        (stop_pos - LAG(stop_pos) OVER (PARTITION BY city_id, trip_id ORDER BY stop_rank)) * length_m AS dist_m,
        arrival_ts - LAG(arrival_ts) OVER (PARTITION BY city_id, trip_id ORDER BY stop_rank) AS travel_sec
    FROM trip_stops
),
valid_segments AS (
    SELECT
        *,
        (dist_m / CAST(travel_sec AS DOUBLE)) * 3.6 AS speed_kmh,
        (local_hour BETWEEN 7 AND 9 OR local_hour BETWEEN 17 AND 19) AS is_peak
    FROM segments
    WHERE stop_rank_diff = 1
      AND dist_m >= 50
      AND travel_sec > 0
      -- Отсекаем физически невозможные выбросы GPS (> 90 км/ч) и зависшие на часах (> 45 мин на перегон)
      AND (dist_m / CAST(travel_sec AS DOUBLE)) * 3.6 BETWEEN 0.5 AND 90.0
      AND travel_sec <= 2700
),
aggregated AS (
    SELECT
        seg.city_id,
        seg.route_id,
        COALESCE(rc.route_short_name, seg.route_id) AS route_short_name,
        COALESCE(rc.transport_mode, 'other') AS transport_mode,
        COALESCE(rc.operator_name, 'Municipal Transit') AS operator_name,
        seg.direction_id,
        seg.from_stop_id,
        s_from.stop_name AS from_stop_name,
        s_from.stop_lat AS from_lat,
        s_from.stop_lon AS from_lon,
        ROUND(AVG(seg.from_stop_pos), 4) AS from_stop_pos,
        seg.to_stop_id,
        s_to.stop_name AS to_stop_name,
        s_to.stop_lat AS to_lat,
        s_to.stop_lon AS to_lon,
        ROUND(AVG(seg.to_stop_pos), 4) AS to_stop_pos,
        COUNT(*) AS trips_cnt,
        ROUND(AVG(seg.dist_m)) AS dist_m,
        ROUND(approx_percentile(CAST(seg.travel_sec AS DOUBLE), 0.15)) AS raw_p15_travel_sec,
        ROUND(approx_percentile(CAST(seg.travel_sec AS DOUBLE), 0.50)) AS raw_p50_travel_sec,
        ROUND(approx_percentile(CAST(seg.travel_sec AS DOUBLE), 0.90)) AS raw_p90_travel_sec,
        ROUND(approx_percentile(seg.speed_kmh, 0.85), 1) AS free_flow_speed_kmh,
        ROUND(approx_percentile(seg.speed_kmh, 0.50), 1) AS median_speed_kmh,
        ROUND(approx_percentile(CASE WHEN seg.is_peak THEN seg.speed_kmh END, 0.50), 1) AS peak_median_speed_kmh,
        ROUND(approx_percentile(CASE WHEN NOT seg.is_peak THEN seg.speed_kmh END, 0.50), 1) AS offpeak_median_speed_kmh
    FROM valid_segments seg
    JOIN {{ source('gtfs_static', 'stops') }} s_from
        ON s_from.city_id = seg.city_id
       AND s_from.stop_id = seg.from_stop_id
    JOIN {{ source('gtfs_static', 'stops') }} s_to
        ON s_to.city_id = seg.city_id
       AND s_to.stop_id = seg.to_stop_id
    LEFT JOIN {{ ref('route_catalog') }} rc
        ON rc.city_id = seg.city_id
       AND rc.route_id = seg.route_id
       AND rc.direction_id = seg.direction_id
    GROUP BY
        seg.city_id,
        seg.route_id,
        COALESCE(rc.route_short_name, seg.route_id),
        COALESCE(rc.transport_mode, 'other'),
        COALESCE(rc.operator_name, 'Municipal Transit'),
        seg.direction_id,
        seg.from_stop_id,
        s_from.stop_name,
        s_from.stop_lat,
        s_from.stop_lon,
        seg.to_stop_id,
        s_to.stop_name,
        s_to.stop_lat,
        s_to.stop_lon
),
monotonic_quantiles AS (
    SELECT
        a.city_id,
        a.route_id,
        a.route_short_name,
        a.transport_mode,
        a.operator_name,
        a.direction_id,
        a.from_stop_id,
        a.from_stop_name,
        a.from_lat,
        a.from_lon,
        a.from_stop_pos,
        a.to_stop_id,
        a.to_stop_name,
        a.to_lat,
        a.to_lon,
        a.to_stop_pos,
        a.trips_cnt,
        a.dist_m,
        a.raw_p15_travel_sec AS free_flow_travel_sec,
        GREATEST(a.raw_p15_travel_sec, a.raw_p50_travel_sec) AS median_travel_sec,
        GREATEST(a.raw_p15_travel_sec, a.raw_p50_travel_sec, a.raw_p90_travel_sec) AS p90_travel_sec,
        a.free_flow_speed_kmh,
        a.median_speed_kmh,
        a.peak_median_speed_kmh,
        a.offpeak_median_speed_kmh
    FROM aggregated a
),
indexed AS (
    SELECT
        m.*,
        GREATEST(0.0, m.median_travel_sec - m.free_flow_travel_sec) AS delay_sec_per_trip,
        GREATEST(1.0, ROUND(m.median_travel_sec / NULLIF(m.free_flow_travel_sec, 0.0), 2)) AS travel_time_index,
        ROUND(
            GREATEST(0.0, m.p90_travel_sec - m.median_travel_sec) / NULLIF(m.median_travel_sec, 0.0),
            2
        ) AS buffer_time_index
    FROM monotonic_quantiles m
)
SELECT
    i.*,
    ROUND(
        LEAST(
            100.0,
            GREATEST(
                0.0,
                -- Комбинация низкой медианной скорости, TTI и вариабельности BTI
                45.0 * GREATEST(0.0, LEAST(1.0, (22.0 - i.median_speed_kmh) / 16.0))
                + 35.0 * GREATEST(0.0, LEAST(1.0, (COALESCE(i.travel_time_index, 1.0) - 1.0) / 1.5))
                + 20.0 * GREATEST(0.0, LEAST(1.0, COALESCE(i.buffer_time_index, 0.0) / 0.8))
            )
        ),
        1
    ) AS severity_score,
    CASE
        WHEN i.median_speed_kmh < 10.0 OR COALESCE(i.travel_time_index, 1.0) >= 1.8 THEN 'chronic_bottleneck'
        WHEN COALESCE(i.buffer_time_index, 0.0) >= 0.45 THEN 'erratic_congestion'
        WHEN i.median_speed_kmh < 15.0 OR COALESCE(i.travel_time_index, 1.0) >= 1.35 THEN 'moderate_slowdown'
        ELSE 'free_flow'
    END AS bottleneck_class,
    i.trips_cnt >= 5 AS is_statistically_reliable
FROM indexed i
