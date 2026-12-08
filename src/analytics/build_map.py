import json

import psycopg

from src.config import BASE_DIR, DB_PARAMS

OUTPUT_HTML = BASE_DIR / "output" / "transit_map.html"

PINGS_SQL = """
SELECT
    ROUND(lat::numeric, 5)::float AS lat,
    ROUND(lon::numeric, 5)::float AS lon,
    route_id,
    vehicle_id,
    ROUND(COALESCE(speed, 0)::numeric * 3.6, 1)::float AS speed_kmh
FROM vehicle_positions
WHERE lon BETWEEN 29.5 AND 31.0
  AND lat BETWEEN 59.6 AND 60.3
ORDER BY event_ts DESC
LIMIT 6000
"""

SEGMENTS_SQL = """
WITH seg_agg AS (
    SELECT
        from_stop_id,
        to_stop_id,
        MIN(from_stop_name) AS from_name,
        MIN(to_stop_name) AS to_name,
        SUM(trips_cnt)::INTEGER AS total_trips,
        COUNT(DISTINCT route_id)::INTEGER AS routes_cnt,
        ROUND((SUM(median_speed_kmh * trips_cnt) / NULLIF(SUM(trips_cnt), 0))::numeric, 1)::float AS avg_speed_kmh,
        (ARRAY_AGG(route_id ORDER BY trips_cnt DESC))[1] AS sample_route_id,
        (ARRAY_AGG(direction_id ORDER BY trips_cnt DESC))[1] AS sample_dir_id
    FROM mart_bottleneck_segments
    GROUP BY from_stop_id, to_stop_id
    HAVING SUM(trips_cnt) >= 2
),
main_tracks AS (
    SELECT DISTINCT ON (route_id, direction_id)
        route_id,
        direction_id,
        shape_id,
        geom
    FROM route_tracks
    ORDER BY route_id, direction_id, length_m DESC
)
SELECT
    sa.from_name,
    sa.to_name,
    sa.total_trips,
    sa.routes_cnt,
    sa.avg_speed_kmh,
    ST_AsGeoJSON(
        ST_Simplify(
            ST_LineSubstring(
                mt.geom,
                LEAST(rs_from.stop_pos, rs_to.stop_pos),
                GREATEST(rs_from.stop_pos, rs_to.stop_pos)
            ),
            0.00008
        )
    ) AS geojson
FROM seg_agg sa
JOIN main_tracks mt
    ON mt.route_id = sa.sample_route_id
   AND mt.direction_id = sa.sample_dir_id
JOIN route_stops rs_from
    ON rs_from.route_id = mt.route_id
   AND rs_from.direction_id = mt.direction_id
   AND rs_from.shape_id = mt.shape_id
   AND rs_from.stop_id = sa.from_stop_id
JOIN route_stops rs_to
    ON rs_to.route_id = mt.route_id
   AND rs_to.direction_id = mt.direction_id
   AND rs_to.shape_id = mt.shape_id
   AND rs_to.stop_id = sa.to_stop_id
WHERE rs_from.stop_pos < rs_to.stop_pos
ORDER BY sa.total_trips ASC
"""

BUNCHING_SQL = """
SELECT
    s.stop_lat::float AS lat,
    s.stop_lon::float AS lon,
    mh.stop_name,
    COUNT(*)::INTEGER AS total_pairs,
    COUNT(*) FILTER (WHERE mh.is_bunched)::INTEGER AS bunched_cnt,
    ROUND(100.0 * COUNT(*) FILTER (WHERE mh.is_bunched) / NULLIF(COUNT(*), 0), 1)::float AS bunched_pct,
    ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY mh.actual_headway_min)::numeric, 1)::float AS median_hw_min
FROM mart_headways mh
JOIN stops s ON s.stop_id = mh.stop_id
WHERE s.stop_lat IS NOT NULL AND s.stop_lon IS NOT NULL
GROUP BY mh.stop_id, mh.stop_name, s.stop_lat, s.stop_lon
HAVING COUNT(*) FILTER (WHERE mh.is_bunched) >= 1
ORDER BY bunched_cnt ASC
"""

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>TransitPulse SPb — Аналитическая карта</title>
  <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ background: #0f1117; color: #e6edf3; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }}
    #map {{ width: 100vw; height: 100vh; }}
    .panel {{
      position: absolute; z-index: 1000;
      background: rgba(18, 22, 31, 0.92);
      border: 1px solid rgba(255, 255, 255, 0.14);
      border-radius: 10px;
      padding: 12px 14px;
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.45);
      backdrop-filter: blur(8px);
    }}
    .controls {{ top: 14px; right: 14px; width: 280px; }}
    .controls h3 {{ font-size: 13px; text-transform: uppercase; letter-spacing: 0.05em; color: #8b949e; margin-bottom: 10px; }}
    .layer-opt {{
      display: flex; align-items: center; gap: 8px;
      padding: 7px 8px; border-radius: 6px; cursor: pointer; font-size: 13px;
      transition: background 0.15s;
    }}
    .layer-opt:hover {{ background: rgba(255, 255, 255, 0.07); }}
    .layer-opt input {{ accent-color: #58a6ff; cursor: pointer; }}
    .legend {{ bottom: 24px; right: 14px; min-width: 220px; font-size: 12px; }}
    .legend h4 {{ font-size: 12px; margin-bottom: 8px; color: #c9d1d9; }}
    .legend-row {{ display: flex; align-items: center; gap: 8px; margin-bottom: 4px; }}
    .swatch {{ width: 14px; height: 10px; border-radius: 2px; display: inline-block; }}
    .leaflet-popup-content-wrapper, .leaflet-popup-tip {{
      background: #161b22; color: #e6edf3; border: 1px solid rgba(255,255,255,0.15);
    }}
    .leaflet-popup-content {{ font-size: 12px; line-height: 1.5; }}
  </style>
</head>
<body>
  <div id="map"></div>

  <div class="panel controls">
    <h3>Слои карты (СПб)</h3>
    <label class="layer-opt"><input type="radio" name="layer" value="pings" /> 1. Пинги автобусов ({pings_cnt})</label>
    <label class="layer-opt"><input type="radio" name="layer" value="heat" checked /> 2. Интенсивность движения ({segs_cnt})</label>
    <label class="layer-opt"><input type="radio" name="layer" value="speed" /> 3. Средняя скорость ({segs_cnt})</label>
    <label class="layer-opt"><input type="radio" name="layer" value="bunching" /> 4. Паровозики ({bunch_cnt})</label>
  </div>

  <div class="panel legend" id="legend"></div>

  <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
  <script>
    const PINGS = {pings_json};
    const SEGMENTS = {segments_json};
    const BUNCHING = {bunching_json};

    const map = L.map("map", {{ preferCanvas: true }}).setView([59.9386, 30.3141], 12);
    L.tileLayer("https://{{s}}.basemaps.cartocdn.com/dark_all/{{z}}/{{x}}/{{y}}{{r}}.png", {{
      attribution: "&copy; OpenStreetMap &copy; CARTO",
      maxZoom: 19
    }}).addTo(map);

    const canvasRenderer = L.canvas({{ padding: 0.5 }});

    function heatColor(trips) {{
      if (trips >= 40) return "#ff2e2e";
      if (trips >= 20) return "#ff7b00";
      if (trips >= 10) return "#ffd000";
      if (trips >= 5)  return "#38bdf8";
      return "#1d4ed8";
    }}

    function heatWeight(trips) {{
      if (trips >= 40) return 5.5;
      if (trips >= 20) return 4.2;
      if (trips >= 10) return 3.2;
      return 2.0;
    }}

    function speedColor(kmh) {{
      if (kmh < 10) return "#ff2e2e";
      if (kmh < 16) return "#ff7b00";
      if (kmh < 22) return "#ffd000";
      return "#22c55e";
    }}

    function bunchColor(pct) {{
      if (pct >= 20) return "#ff2e2e";
      if (pct >= 10) return "#ff7b00";
      return "#ffd000";
    }}

    const pingsLayer = L.layerGroup();
    for (const p of PINGS) {{
      L.circleMarker([p[0], p[1]], {{
        renderer: canvasRenderer,
        radius: 3.2,
        color: "#38bdf8",
        fillColor: "#38bdf8",
        fillOpacity: 0.7,
        weight: 0
      }}).bindPopup(
        `<b>Маршрут:</b> ${{p[2]}}<br><b>Борт:</b> ${{p[3]}}<br><b>Скорость:</b> ${{p[4]}} км/ч`
      ).addTo(pingsLayer);
    }}

    const heatLayer = L.layerGroup();
    const speedLayer = L.layerGroup();
    for (const s of SEGMENTS) {{
      const coords = s[5].coordinates.map(c => [c[1], c[0]]);
      const popup = `<b>${{s[0]}} → ${{s[1]}}</b><br>Рейсов: <b>${{s[2]}}</b> (маршрутов: ${{s[3]}})<br>Средняя скорость: <b>${{s[4]}} км/ч</b>`;

      L.polyline(coords, {{
        renderer: canvasRenderer,
        color: heatColor(s[2]),
        weight: heatWeight(s[2]),
        opacity: 0.8
      }}).bindPopup(popup).addTo(heatLayer);

      L.polyline(coords, {{
        renderer: canvasRenderer,
        color: speedColor(s[4]),
        weight: 3.2,
        opacity: 0.85
      }}).bindPopup(popup).addTo(speedLayer);
    }}

    const bunchingLayer = L.layerGroup();
    for (const b of BUNCHING) {{
      const radius = Math.min(13, 3.5 + Math.sqrt(b[4]) * 1.4);
      L.circleMarker([b[0], b[1]], {{
        renderer: canvasRenderer,
        radius: radius,
        color: bunchColor(b[5]),
        fillColor: bunchColor(b[5]),
        fillOpacity: 0.78,
        weight: 1
      }}).bindPopup(
        `<b>${{b[2]}}</b><br>Паровозиков: <b>${{b[4]}}</b> из ${{b[3]}} (${{b[5]}}%)<br>Медианный интервал: <b>${{b[6]}} мин</b>`
      ).addTo(bunchingLayer);
    }}

    const layers = {{
      pings: pingsLayer,
      heat: heatLayer,
      speed: speedLayer,
      bunching: bunchingLayer
    }};

    const legends = {{
      pings: `<h4>Пинги автобусов</h4><div class="legend-row"><span class="swatch" style="background:#38bdf8"></span> Позиция ТС (последние 6 000)</div>`,
      heat: `<h4>Интенсивность (рейсов)</h4>
        <div class="legend-row"><span class="swatch" style="background:#ff2e2e"></span> 40+ рейсов</div>
        <div class="legend-row"><span class="swatch" style="background:#ff7b00"></span> 20–39 рейсов</div>
        <div class="legend-row"><span class="swatch" style="background:#ffd000"></span> 10–19 рейсов</div>
        <div class="legend-row"><span class="swatch" style="background:#38bdf8"></span> 5–9 рейсов</div>
        <div class="legend-row"><span class="swatch" style="background:#1d4ed8"></span> 2–4 рейса</div>`,
      speed: `<h4>Средняя скорость</h4>
        <div class="legend-row"><span class="swatch" style="background:#ff2e2e"></span> &lt; 10 км/ч (пробка)</div>
        <div class="legend-row"><span class="swatch" style="background:#ff7b00"></span> 10–16 км/ч</div>
        <div class="legend-row"><span class="swatch" style="background:#ffd000"></span> 16–22 км/ч</div>
        <div class="legend-row"><span class="swatch" style="background:#22c55e"></span> &gt; 22 км/ч</div>`,
      bunching: `<h4>Паровозики на остановках</h4>
        <div class="legend-row"><span class="swatch" style="background:#ff2e2e"></span> &ge; 20% паровозиков</div>
        <div class="legend-row"><span class="swatch" style="background:#ff7b00"></span> 10–19% паровозиков</div>
        <div class="legend-row"><span class="swatch" style="background:#ffd000"></span> &lt; 10% паровозиков</div>`
    }};

    let activeKey = "heat";
    layers[activeKey].addTo(map);
    document.getElementById("legend").innerHTML = legends[activeKey];

    document.querySelectorAll('input[name="layer"]').forEach(radio => {{
      radio.addEventListener("change", (e) => {{
        map.removeLayer(layers[activeKey]);
        activeKey = e.target.value;
        layers[activeKey].addTo(map);
        document.getElementById("legend").innerHTML = legends[activeKey];
      }});
    }});
  </script>
</body>
</html>
"""


def main() -> None:
    """Выгружает данные из витрин и генерирует интерактивную HTML-карту."""
    with psycopg.connect(**DB_PARAMS) as conn, conn.cursor() as cur:
        cur.execute(PINGS_SQL)
        pings = [[lat, lon, r_id, v_id, spd] for lat, lon, r_id, v_id, spd in cur.fetchall()]

        cur.execute(SEGMENTS_SQL)
        segments = [
            [fn, tn, trips, routes, spd, json.loads(gj)]
            for fn, tn, trips, routes, spd, gj in cur.fetchall()
            if gj
        ]

        cur.execute(BUNCHING_SQL)
        bunching = [
            [lat, lon, name, total, bunched, pct, hw]
            for lat, lon, name, total, bunched, pct, hw in cur.fetchall()
        ]

    html = HTML_TEMPLATE.format(
        pings_cnt=len(pings),
        segs_cnt=len(segments),
        bunch_cnt=len(bunching),
        pings_json=json.dumps(pings, ensure_ascii=False),
        segments_json=json.dumps(segments, ensure_ascii=False),
        bunching_json=json.dumps(bunching, ensure_ascii=False),
    )
    OUTPUT_HTML.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_HTML.write_text(html, encoding="utf-8")
    size_mb = OUTPUT_HTML.stat().st_size / (1024 * 1024)
    print(f"Generated {OUTPUT_HTML.name} ({size_mb:.2f} MB):")
    print(f"  1. Pings: {len(pings)}")
    print(f"  2/3. Road segments: {len(segments)}")
    print(f"  4. Bunching stops: {len(bunching)}")


if __name__ == "__main__":
    main()
