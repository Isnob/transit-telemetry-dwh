-- Рейтинг надёжности маршрута и его компоненты обязаны лежать в [0, 100]
SELECT
    city_id,
    route_id,
    direction_id,
    reliability_score
FROM {{ ref('mart_route_reliability') }}
WHERE reliability_score < 0.0
   OR reliability_score > 100.0
   OR score_adherence_component < 0.0
   OR score_adherence_component > 100.0
   OR score_bunching_component < 0.0
   OR score_bunching_component > 100.0
   OR score_gap_component < 0.0
   OR score_gap_component > 100.0
   OR score_ewt_component < 0.0
   OR score_ewt_component > 100.0
