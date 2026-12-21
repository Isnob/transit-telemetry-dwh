import { useEffect, useRef } from "react";
import L from "leaflet";
import type { BottleneckSegment, RouteStopProfilePoint } from "../types/api";
import { speedToColor } from "../lib/format";

const TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const TILE_ATTR = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>';

function esc(s: string): string {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

interface RouteMapProps {
  trackCoords: [number, number][];
  stops: RouteStopProfilePoint[];
  segments: BottleneckSegment[];
  highlightedStopId?: string | null;
  onSelectStop?: (stopId: string) => void;
}

export function RouteMap({
  trackCoords,
  stops,
  segments,
  highlightedStopId,
  onSelectStop,
}: RouteMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const layerRef = useRef<L.LayerGroup | null>(null);

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    const map = L.map(containerRef.current, {
      zoomControl: true,
      scrollWheelZoom: true,
    });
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

    // 1. Base route track line (subtle slate backdrop)
    if (trackCoords.length >= 2) {
      L.polyline(trackCoords, {
        color: "#94A3B8",
        weight: 4,
        opacity: 0.45,
      }).addTo(layer);
    }

    // 2. Color-coded speed segments between adjacent stops
    for (const seg of segments) {
      const color = speedToColor(seg.median_speed_kmh);
      const line = L.polyline(
        [
          [seg.from_lat, seg.from_lon],
          [seg.to_lat, seg.to_lon],
        ],
        {
          color,
          weight: 5,
          opacity: 0.88,
          lineCap: "round",
        },
      );
      line.bindTooltip(
        `<div style="min-width:170px">
          <div style="font-weight:600;margin-bottom:2px">${esc(seg.from_stop_name)} → ${esc(seg.to_stop_name)}</div>
          <div style="color:#475569">Медиана: <b>${seg.median_speed_kmh.toFixed(1)} км/ч</b> · Пик: ${seg.peak_median_speed_kmh?.toFixed(1) ?? "—"} км/ч</div>
          <div style="color:#64748B">TTI ${seg.travel_time_index.toFixed(2)}× · BTI ${seg.buffer_time_index.toFixed(2)} · ${seg.dist_m} м</div>
        </div>`,
        { sticky: true },
      );
      line.addTo(layer);
    }

    // 3. Stops along 1D linearization axis
    for (let i = 0; i < stops.length; i++) {
      const s = stops[i];
      const isTerminal = i === 0 || i === stops.length - 1;
      const isHighlighted = s.stop_id === highlightedStopId;
      const marker = L.circleMarker([s.stop_lat, s.stop_lon], {
        radius: isHighlighted ? 7 : isTerminal ? 6 : 4,
        fillColor: isHighlighted ? "#1D4ED8" : isTerminal ? "#0F172A" : "#FFFFFF",
        color: isHighlighted ? "#FFFFFF" : "#0F172A",
        weight: isHighlighted ? 2.5 : 1.5,
        fillOpacity: 1,
      });
      marker.bindTooltip(
        `<div style="min-width:160px">
          <div style="font-weight:600">#${s.stop_order} · ${esc(s.stop_name)}</div>
          <div style="color:#475569">1D-позиция: ${(s.stop_pos * 100).toFixed(0)}% · EWT: ${s.ewt_min !== null ? `+${s.ewt_min.toFixed(2)} мин` : "—"}</div>
          <div style="color:#64748B">Пачки: ${s.bunching_rate_pct?.toFixed(1) ?? "—"}% · Интервал: ${s.avg_actual_headway_min?.toFixed(1) ?? "—"} мин</div>
        </div>`,
      );
      if (onSelectStop) {
        marker.on("click", () => onSelectStop(s.stop_id));
      }
      marker.addTo(layer);
    }

    // Fit map cleanly to the route track
    const pts: [number, number][] =
      trackCoords.length >= 2
        ? trackCoords
        : stops.map((s) => [s.stop_lat, s.stop_lon]);
    if (pts.length >= 2) {
      map.fitBounds(L.latLngBounds(pts), { padding: [26, 26], maxZoom: 14 });
    }
  }, [trackCoords, stops, segments, highlightedStopId, onSelectStop]);

  return (
    <div className="isolate relative z-0 h-[330px] w-full overflow-hidden rounded-[22px] border border-[#0D1626]/8">
      <div ref={containerRef} className="h-full w-full" />
      <div className="pointer-events-none absolute right-3 bottom-3 z-[400] flex flex-wrap items-center gap-2 rounded-full border border-[#0D1626]/8 bg-white/95 px-3 py-1.5 text-[11px] text-[#384760] shadow-xs backdrop-blur-md">
        <span className="font-medium text-slate-500">Скорость:</span>
        <span className="inline-flex items-center gap-1">
          <span className="h-2 w-2 rounded-full bg-[#DC2626]" /> &lt;8.5
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-2 w-2 rounded-full bg-[#EA580C]" /> 8.5–12
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-2 w-2 rounded-full bg-[#D97706]" /> 12–16
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-2 w-2 rounded-full bg-[#0284C7]" /> 16–20
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-2 w-2 rounded-full bg-[#059669]" /> &gt;20 км/ч
        </span>
      </div>
    </div>
  );
}
