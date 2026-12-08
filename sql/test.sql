WITH stoppos_to_route AS (
    WITH route_id_to_shape_id AS
    (SELECT DISTINCT route_id, direction_id, shape_id FROM trips 
    ORDER BY route_id),

    route_shape as 
        (SELECT shape_id, ST_MakeLine(
            ST_SetSRID(
                ST_MakePoint(shape_pt_lon,shape_pt_lat),4326)
            ORDER BY shape_pt_sequence) as shape
        FROM shapes
        GROUP BY shape_id),

    route_to_shape AS 
        (SELECT s.route_id, s.direction_id, s.shape_id, r.shape
        FROM route_id_to_shape_id s
        JOIN route_shape r ON r.shape_id = s.shape_id),

    stop_to_route AS (
        SELECT DISTINCT t.route_id, t.direction_id, t.shape_id, st.stop_id,
            ST_SetSRID(ST_MakePoint(s.stop_lon, s.stop_lat), 4326) as stop_point
        FROM trips t 
        JOIN    (SELECT DISTINCT trip_id, stop_id
                FROM stop_times) st 
        ON t.trip_id = st.trip_id
        JOIN stops s ON s.stop_id = st.stop_id
    )

    SELECT route_to_shape.route_id, route_to_shape.direction_id, route_to_shape.shape_id, stop_to_route.stop_id,
    ST_LineLocatePoint(route_to_shape.shape, stop_to_route.stop_point) AS stop_pos_to_route
    FROM route_to_shape
    JOIN stop_to_route ON route_to_shape.shape_id = stop_to_route.shape_id
    ORDER BY route_to_shape.route_id, route_to_shape.direction_id, route_to_shape.shape_id, stop_pos_to_route
),

-- === Определение направления движения (на примере маршрута '1699') ===

clean_pings AS (
    -- 1. Убираем дубли трекера для одного момента времени
    SELECT DISTINCT ON (vehicle_id, event_ts)
        vehicle_id,
        route_id,
        event_ts,
        geom
    FROM vehicle_positions
    WHERE route_id = '1699'
    ORDER BY vehicle_id, event_ts, ingested_at
),

tracks_1699 AS (
    -- 2. Линии туда/обратно для маршрута '1699'
    SELECT
        t.route_id,
        t.direction_id,
        t.shape_id,
        ST_MakeLine(
            ST_SetSRID(ST_MakePoint(s.shape_pt_lon, s.shape_pt_lat), 4326)
            ORDER BY s.shape_pt_sequence
        ) AS shape_geom
    FROM (SELECT DISTINCT route_id, direction_id, shape_id FROM trips WHERE route_id = '1699') t
    JOIN shapes s ON s.shape_id = t.shape_id
    GROUP BY t.route_id, t.direction_id, t.shape_id
),

ping_on_tracks AS (
    -- 3. Считаем позицию на обоих треках (отбрасываем выбросы > 80 м от дороги)
    SELECT
        p.vehicle_id,
        p.event_ts,
        tr.direction_id,
        tr.shape_id,
        ST_LineLocatePoint(tr.shape_geom, p.geom::geometry) AS pos_now
    FROM clean_pings p
    JOIN tracks_1699 tr
      ON ST_DWithin(tr.shape_geom::geography, p.geom, 80)
),

step_deltas AS (
    -- 4. Сравниваем с предыдущей точкой и ставим "голос" (+1 вперёд, -1 назад, 0 стоим/телепорт)
    SELECT
        vehicle_id,
        event_ts,
        direction_id,
        shape_id,
        pos_now,
        pos_now - LAG(pos_now) OVER (PARTITION BY vehicle_id, shape_id ORDER BY event_ts) AS delta_pos,
        event_ts - LAG(event_ts) OVER (PARTITION BY vehicle_id, shape_id ORDER BY event_ts) AS delta_sec
    FROM ping_on_tracks
),

step_votes AS (
    SELECT
        vehicle_id,
        event_ts,
        direction_id,
        shape_id,
        pos_now,
        CASE
            WHEN delta_sec IS NULL OR delta_sec > 300 THEN 0
            WHEN ABS(delta_pos) > 0.10 THEN 0       -- телепорт (>10% маршрута за раз) игнорируем
            WHEN delta_pos > 0.001 THEN 1           -- сдвинулся вперёд
            WHEN delta_pos < -0.001 THEN -1         -- сдвинулся назад
            ELSE 0                                  -- стоит на светофоре / дрожит GPS
        END AS vote
    FROM step_deltas
),

vehicle_direction AS (
    -- 5. Суммируем голоса за последние 9 точек (~3 минуты) — единичный сбой не собьёт направление
    SELECT
        vehicle_id,
        event_ts,
        direction_id,
        shape_id,
        pos_now,
        SUM(vote) OVER (
            PARTITION BY vehicle_id, shape_id
            ORDER BY event_ts
            ROWS BETWEEN 8 PRECEDING AND CURRENT ROW
        ) AS window_score
    FROM step_votes
)

SELECT
    vehicle_id,
    to_timestamp(event_ts) AT TIME ZONE 'Europe/Moscow' AS ts_msk,
    direction_id,
    ROUND(pos_now::numeric, 4) AS pos_now,
    window_score
FROM vehicle_direction
WHERE window_score >= 2
ORDER BY vehicle_id, event_ts
LIMIT 40;


-- =====================================================================
-- Запрос из detect_trips.py (для самостоятельного запуска и разбора).
-- Требует предварительно созданного MATERIALIZED VIEW route_tracks
-- из файла sql/views.sql.
-- =====================================================================
WITH tracks AS (
    -- Берём по одному треку (0 = туда, 1 = обратно) для маршрута '1699'
    SELECT DISTINCT ON (direction_id)
        direction_id,
        geom
    FROM route_tracks
    WHERE route_id = '1699'
    ORDER BY direction_id, length_m DESC
),
clean_pings AS (
    -- Убираем дубли пингов (когда коллектор опросил фид дважды до обновления event_ts)
    SELECT DISTINCT ON (vehicle_id, event_ts)
        vehicle_id,
        event_ts,
        geom
    FROM vehicle_positions
    WHERE route_id = '1699'
    ORDER BY vehicle_id, event_ts, ingested_at
)
SELECT
    c.vehicle_id,
    c.event_ts,
    to_timestamp(c.event_ts) AT TIME ZONE 'Europe/Moscow' AS ts_msk,
    -- Позиция точки на линии маршрута (0.0 = начало, 1.0 = конец)
    ROUND(ST_LineLocatePoint(t0.geom, c.geom::geometry)::numeric, 4) AS pos0,
    ROUND(ST_LineLocatePoint(t1.geom, c.geom::geometry)::numeric, 4) AS pos1,
    -- Расстояние в метрах от точки до трека туда (d0_m) и обратно (d1_m)
    ROUND(ST_Distance(c.geom, t0.geom::geography)::numeric, 1) AS d0_m,
    ROUND(ST_Distance(c.geom, t1.geom::geography)::numeric, 1) AS d1_m
FROM clean_pings c
-- Приклеиваем к каждому пингу оба трека (туда и обратно), чтобы сравнить с обоими сразу
CROSS JOIN (SELECT geom FROM tracks WHERE direction_id = 0) t0
CROSS JOIN (SELECT geom FROM tracks WHERE direction_id = 1) t1
-- Отбрасываем глушилки: точка должна быть не дальше 80 м хотя бы от одного из треков
WHERE LEAST(
    ST_Distance(c.geom, t0.geom::geography),
    ST_Distance(c.geom, t1.geom::geography)
) <= 80
ORDER BY c.vehicle_id, c.event_ts
LIMIT 50;




SELECT * FROM mart_headways;