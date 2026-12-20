import { useEffect, useRef } from "react";
import L from "leaflet";
import type { BottleneckSegment } from "../types/api";
import { btiToColor, fmtDurationSec, getModeMeta, speedToColor, ttiToColor } from "../lib/format";

const TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const TILE_ATTR = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>';

export type BottleneckColorMetric = "speed" | "tti" | "bti";

function esc(s: string): string {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function segmentKey(b: BottleneckSegment): string {
  return `${b.route_id}:${b.direction_id}:${b.from_stop_id}:${b.to_stop_id}`;
}

interface BottlenecksMapProps {
  center: { lat: number; lon: number; zoom: number };
  segments: BottleneckSegment[];
  colorBy: BottleneckColorMetric;
  selectedSegment: BottleneckSegment | null;
  onSelectSegment: (seg: BottleneckSegment) => void;
}

export function BottlenecksMap({
  center,
  segments,
  colorBy,
  selectedSegment,
  onSelectSegment,
}: BottlenecksMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const layerRef = useRef<L.LayerGroup | null>(null);
  const lastCityCenter = useRef<string>("");

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    const map = L.map(containerRef.current, { zoomControl: true, scrollWheelZoom: true }).setView(
      [center.lat, center.lon],
      center.zoom,
    );
    L.tileLayer(TILE_URL, { attribution: TILE_ATTR, maxZoom: 19 }).addTo(map);
    layerRef.current = L.layerGroup().addTo(map);
    mapRef.current = map;
    lastCityCenter.current = `${center.lat}:${center.lon}`;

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
    const key = `${center.lat}:${center.lon}`;
    if (map && lastCityCenter.current !== key) {
      map.setView([center.lat, center.lon], center.zoom);
      lastCityCenter.current = key;
    }
  }, [center.lat, center.lon, center.zoom]);

  useEffect(() => {
    const map = mapRef.current;
    const layer = layerRef.current;
    if (!map || !layer) return;

    layer.clearLayers();
    const selKey = selectedSegment ? segmentKey(selectedSegment) : null;

    // Сначала рисуем менее критичные, чтобы красные узлы и выбранный сегмент всегда были поверх
    const ordered = [...segments].sort((a, b) => a.severity_score - b.severity_score);

    for (const seg of ordered) {
      const isSelected = selKey === segmentKey(seg);
      const color =
        colorBy === "speed"
          ? speedToColor(seg.median_speed_kmh)
          : colorBy === "tti"
            ? ttiToColor(seg.travel_time_index)
            : btiToColor(seg.buffer_time_index);

      const weight = isSelected ? 8 : Math.max(3.5, Math.min(7, 3 + Math.log10(Math.max(10, seg.trips_cnt)) * 1.4));

      if (isSelected) {
        L.polyline(
          [
            [seg.from_lat, seg.from_lon],
            [seg.to_lat, seg.to_lon],
          ],
          { color: "#0F172A", weight: weight + 4, opacity: 0.35, lineCap: "round" },
        ).addTo(layer);
      }

      const poly = L.polyline(
        [
          [seg.from_lat, seg.from_lon],
          [seg.to_lat, seg.to_lon],
        ],
        {
          color,
          weight,
          opacity: isSelected ? 1 : 0.84,
          lineCap: "round",
        },
      );

      const modeLabel = getModeMeta(seg.transport_mode).short;
      poly.bindTooltip(
        `<div style="min-width:205px">
          <div style="font-weight:700;margin-bottom:2px">${esc(modeLabel)} №${esc(seg.route_short_name)} · ${esc(seg.from_stop_name)} → ${esc(seg.to_stop_name)}</div>
          <div style="color:#334155">Скорость: <b>${seg.median_speed_kmh.toFixed(1)} км/ч</b> (своб. ${seg.free_flow_speed_kmh.toFixed(1)})</div>
          <div style="color:#64748B">Замедление ${seg.travel_time_index.toFixed(2)}× · Разброс ${seg.buffer_time_index.toFixed(2)} · +${esc(fmtDurationSec(seg.delay_sec_per_trip))}/рейс</div>
        </div>`,
        { sticky: true },
      );
      poly.on("click", () => onSelectSegment(seg));
      poly.addTo(layer);

      if (isSelected) {
        for (const [lat, lon, title] of [
          [seg.from_lat, seg.from_lon, `От: ${seg.from_stop_name}`],
          [seg.to_lat, seg.to_lon, `До: ${seg.to_stop_name}`],
        ] as const) {
          L.circleMarker([lat, lon], {
            radius: 6,
            fillColor: "#FFFFFF",
            color: "#0F172A",
            weight: 2.5,
            fillOpacity: 1,
          })
            .bindTooltip(esc(title))
            .addTo(layer);
        }
      }
    }
  }, [segments, colorBy, selectedSegment, onSelectSegment]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !selectedSegment) return;
    const midLat = (selectedSegment.from_lat + selectedSegment.to_lat) / 2;
    const midLon = (selectedSegment.from_lon + selectedSegment.to_lon) / 2;
    map.flyTo([midLat, midLon], Math.max(map.getZoom(), 14), { duration: 0.45 });
  }, [selectedSegment]);

  const legendItems =
    colorBy === "speed"
      ? [
          { color: "#DC2626", label: "<8.5 км/ч" },
          { color: "#EA580C", label: "8.5–12" },
          { color: "#D97706", label: "12–16" },
          { color: "#0284C7", label: "16–20" },
          { color: "#059669", label: ">20" },
        ]
      : colorBy === "tti"
        ? [
            { color: "#DC2626", label: "≥2.2×" },
            { color: "#EA580C", label: "1.7–2.2×" },
            { color: "#D97706", label: "1.35–1.7×" },
            { color: "#059669", label: "<1.35×" },
          ]
        : [
            { color: "#DC2626", label: "≥0.55" },
            { color: "#EA580C", label: "0.40–0.55" },
            { color: "#D97706", label: "0.25–0.40" },
            { color: "#059669", label: "<0.25" },
          ];

  return (
    <div className="isolate relative z-0 h-full min-h-[500px] w-full overflow-hidden rounded-[24px] border border-[#0D1626]/8 bg-white shadow-[0_1px_2px_rgba(13,22,38,0.04)]">
      <div ref={containerRef} className="h-full w-full" />
      <div className="pointer-events-none absolute right-3 bottom-3 z-[400] flex flex-wrap items-center gap-2.5 rounded-full border border-[#0D1626]/8 bg-white/95 px-3.5 py-1.5 text-[11px] text-[#384760] shadow-xs backdrop-blur-md">
        <span className="font-semibold text-slate-500">
          {colorBy === "speed" ? "Скорость:" : colorBy === "tti" ? "Замедление (TTI):" : "Нестабильность (BTI):"}
        </span>
        {legendItems.map((it) => (
          <span key={it.label} className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: it.color }} />
            <span>{it.label}</span>
          </span>
        ))}
      </div>
    </div>
  );
}
