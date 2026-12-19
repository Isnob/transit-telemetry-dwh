-- Индексы заторов на перегонах: P90 >= P50 >= P15, TTI >= 1.0, BTI >= 0.0, severity в [0, 100]
SELECT
    city_id,
    route_id,
    direction_id,
    from_stop_id,
    to_stop_id,
    free_flow_travel_sec,
    median_travel_sec,
    p90_travel_sec,
    travel_time_index,
    buffer_time_index,
    severity_score
FROM {{ ref('mart_bottleneck_segments') }}
WHERE p90_travel_sec < median_travel_sec
   OR median_travel_sec < free_flow_travel_sec
   OR travel_time_index < 1.0
   OR buffer_time_index < 0.0
   OR severity_score < 0.0
   OR severity_score > 100.0
