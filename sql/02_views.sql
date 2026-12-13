-- Материализованные представления для геометрии маршрутов и позиций остановок.
-- Обновлять после загрузки нового GTFS Static:
--   REFRESH MATERIALIZED VIEW route_tracks;
--   REFRESH MATERIALIZED VIEW route_stops;
--   REFRESH MATERIALIZED VIEW route_headways_plan;

-- 1. Линии маршрутов (геометрия и длина в метрах для каждого направления и города)
DROP MATERIALIZED VIEW IF EXISTS route_tracks;
CREATE MATERIALIZED VIEW IF NOT EXISTS route_tracks AS
WITH raw_tracks AS (
    SELECT
        t.city_id,
        t.route_id,
        t.direction_id,
        t.shape_id,
        ST_MakeLine(
            ST_SetSRID(ST_MakePoint(s.shape_pt_lon, s.shape_pt_lat), 4326)
            ORDER BY s.shape_pt_sequence
        ) AS geom
    FROM (
        SELECT DISTINCT city_id, route_id, direction_id, shape_id
        FROM trips
        WHERE shape_id IS NOT NULL
    ) t
    JOIN shapes s
        ON s.city_id = t.city_id
       AND s.shape_id = t.shape_id
    GROUP BY t.city_id, t.route_id, t.direction_id, t.shape_id
)
SELECT
    city_id,
    route_id,
    direction_id,
    shape_id,
    geom,
    ST_Length(geom::geography) AS length_m
FROM raw_tracks;

CREATE INDEX IF NOT EXISTS idx_route_tracks_route_dir
    ON route_tracks (city_id, route_id, direction_id);

CREATE INDEX IF NOT EXISTS idx_route_tracks_geom
    ON route_tracks USING GIST (geom);

-- 2. Остановки на линейке маршрута (stop_pos от 0.0 до 1.0)
DROP MATERIALIZED VIEW route_stops;
CREATE MATERIALIZED VIEW IF NOT EXISTS route_stops AS
WITH stop_to_route AS (
    SELECT DISTINCT
        t.city_id,
        t.route_id,
        t.direction_id,
        t.shape_id,
        st.stop_id,
        ST_SetSRID(ST_MakePoint(s.stop_lon, s.stop_lat), 4326) AS stop_point
    FROM trips t
    JOIN (
        SELECT DISTINCT city_id, trip_id, stop_id
        FROM stop_times
    ) st
        ON st.city_id = t.city_id
       AND st.trip_id = t.trip_id
    JOIN stops s
        ON s.city_id = st.city_id
       AND s.stop_id = st.stop_id
)
SELECT
    rt.city_id,
    rt.route_id,
    rt.direction_id,
    rt.shape_id,
    sr.stop_id,
    ST_LineLocatePoint(rt.geom, sr.stop_point) AS stop_pos
FROM route_tracks rt
JOIN stop_to_route sr
    ON sr.city_id = rt.city_id
   AND sr.route_id = rt.route_id
   AND sr.direction_id = rt.direction_id
   AND sr.shape_id = rt.shape_id
ORDER BY rt.city_id, rt.route_id, rt.direction_id, rt.shape_id, stop_pos;

CREATE INDEX IF NOT EXISTS idx_route_stops_route_dir
    ON route_stops (city_id, route_id, direction_id, stop_pos);

-- 3. Плановые интервалы по времени суток и режиму расписания (из GTFS frequencies)
DROP MATERIALIZED VIEW route_headways_plan;
CREATE MATERIALIZED VIEW IF NOT EXISTS route_headways_plan AS
SELECT
    t.city_id,
    t.route_id,
    t.direction_id,
    t.service_id,
    f.start_time,
    f.end_time,
    ROUND(AVG(f.headway_secs))::INTEGER AS scheduled_headway_sec
FROM frequencies f
JOIN trips t
    ON t.city_id = f.city_id
   AND t.trip_id = f.trip_id
WHERE f.headway_secs > 0
GROUP BY t.city_id, t.route_id, t.direction_id, t.service_id, f.start_time, f.end_time;

CREATE INDEX IF NOT EXISTS idx_route_headways_plan_route_dir
    ON route_headways_plan (city_id, route_id, direction_id, service_id, start_time, end_time);
