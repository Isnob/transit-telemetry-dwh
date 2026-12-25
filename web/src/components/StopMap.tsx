import { useEffect, useRef } from "react";
import L from "leaflet";
import type { NearbyPlatformInfo, StopSummary } from "../types/api";
import { escapeHtml, TILE_ATTR, TILE_URL } from "../lib/format";

interface StopMapProps {
  stop: StopSummary;
  nearbyPlatforms: NearbyPlatformInfo[];
  onSelectStop: (stopId: string) => void;
}

export function StopMap({ stop, nearbyPlatforms, onSelectStop }: StopMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const layerRef = useRef<L.LayerGroup | null>(null);
  const onSelectRef = useRef(onSelectStop);
  onSelectRef.current = onSelectStop;

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    const map = L.map(containerRef.current, {
      zoomControl: true,
      scrollWheelZoom: true,
    }).setView([stop.stop_lat, stop.stop_lon], 16);
    L.tileLayer(TILE_URL, { attribution: TILE_ATTR, maxZoom: 19 }).addTo(map);
    layerRef.current = L.layerGroup().addTo(map);
    mapRef.current = map;

    const timer = window.setTimeout(() => map.invalidateSize(), 120);
    return () => {
      window.clearTimeout(timer);
      map.remove();
      mapRef.current = null;
      layerRef.current = null;
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    const layer = layerRef.current;
    if (!map || !layer) return;

    layer.clearLayers();

    // 220m pedestrian transfer hub ring
    L.circle([stop.stop_lat, stop.stop_lon], {
      radius: 220,
      color: "#0C8599",
      weight: 1.5,
      fillColor: "#0C8599",
      fillOpacity: 0.06,
      dashArray: "5 5",
    }).addTo(layer);

    for (const p of nearbyPlatforms) {
      L.polyline(
        [
          [stop.stop_lat, stop.stop_lon],
          [p.stop_lat, p.stop_lon],
        ],
        {
          color: p.is_same_name ? "#0C8599" : "#94A3B8",
          weight: 1.5,
          opacity: 0.5,
          dashArray: "3 4",
        },
      ).addTo(layer);

      const marker = L.circleMarker([p.stop_lat, p.stop_lon], {
        radius: p.is_same_name ? 7.5 : 6,
        fillColor: p.is_same_name ? "#0B875B" : "#475569",
        color: "#FFFFFF",
        weight: 2,
        fillOpacity: 0.94,
      });
      const kind = p.is_same_name ? "Другая платформа этой остановки" : "Соседняя остановка узла";
      marker.bindTooltip(
        `<div style="min-width:175px">
          <div style="font-weight:700">${escapeHtml(p.stop_name)}</div>
          <div style="color:#0C8599;font-weight:600">${kind} · ${p.distance_m} м</div>
          <div style="color:#475569">Поток в пик: <b>${p.actual_departures_per_hour_peak.toFixed(1)} ТС/ч</b></div>
          ${p.routes.length > 0 ? `<div style="color:#64748B">Маршруты: ${escapeHtml(p.routes.slice(0, 8).join(", "))}</div>` : ""}
        </div>`,
      );
      marker.on("click", () => onSelectRef.current(p.stop_id));
      marker.addTo(layer);
    }

    const mainMarker = L.circleMarker([stop.stop_lat, stop.stop_lon], {
      radius: 10,
      fillColor: "#0C8599",
      color: "#FFFFFF",
      weight: 3,
      fillOpacity: 1,
    });
    mainMarker
      .bindTooltip(
        `<div style="min-width:175px">
          <div style="font-weight:700">${escapeHtml(stop.stop_name)}</div>
          <div style="color:#334155">Текущая платформа · ID ${escapeHtml(stop.stop_id)}</div>
          <div style="color:#475569">В час пик: <b>${stop.actual_departures_per_hour_peak.toFixed(1)} ТС/ч</b> (${stop.directions_cnt} напр.)</div>
        </div>`,
      )
      .addTo(layer);

    map.flyTo([stop.stop_lat, stop.stop_lon], 16, { duration: 0.35 });
  }, [stop, nearbyPlatforms]);

  return (
    <div className="isolate relative z-0 h-[285px] w-full overflow-hidden rounded-[22px] border border-[#0D1626]/8">
      <div ref={containerRef} className="h-full w-full" />
      <div className="pointer-events-none absolute right-3 bottom-3 z-[400] flex flex-wrap items-center gap-2.5 rounded-full border border-[#0D1626]/8 bg-white/95 px-3 py-1.5 text-[11px] text-[#384760] shadow-xs backdrop-blur-md">
        <span className="inline-flex items-center gap-1">
          <span className="h-2.5 w-2.5 rounded-full bg-[#0C8599]" /> Выбранная
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-2.5 w-2.5 rounded-full bg-[#0B875B]" /> Та же остановка (напротив)
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-2.5 w-2.5 rounded-full bg-[#475569]" /> Пересадка ≤220 м
        </span>
      </div>
    </div>
  );
}
