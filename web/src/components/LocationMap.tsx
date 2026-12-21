import { useEffect, useRef } from "react";
import L from "leaflet";
import type { NearbyStopInfo } from "../types/api";

const TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const TILE_ATTR = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>';

function esc(s: string): string {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

interface LocationMapProps {
  lat: number;
  lon: number;
  radiusM: number;
  stops: NearbyStopInfo[];
  onPickPoint: (lat: number, lon: number) => void;
}

export function LocationMap({ lat, lon, radiusM, stops, onPickPoint }: LocationMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const layerRef = useRef<L.LayerGroup | null>(null);
  const onPickRef = useRef(onPickPoint);
  onPickRef.current = onPickPoint;

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    const map = L.map(containerRef.current, { zoomControl: true, scrollWheelZoom: true }).setView(
      [lat, lon],
      14,
    );
    L.tileLayer(TILE_URL, { attribution: TILE_ATTR, maxZoom: 19 }).addTo(map);
    layerRef.current = L.layerGroup().addTo(map);

    map.on("click", (ev: L.LeafletMouseEvent) => {
      onPickRef.current(
        Number(ev.latlng.lat.toFixed(5)),
        Number(ev.latlng.lng.toFixed(5)),
      );
    });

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

    // Внешний радиус (R) и ближняя зона шаговой доступности (R / 2)
    L.circle([lat, lon], {
      radius: radiusM,
      color: "#2563EB",
      weight: 2,
      fillColor: "#3B82F6",
      fillOpacity: 0.08,
      dashArray: "6 5",
    }).addTo(layer);

    L.circle([lat, lon], {
      radius: Math.round(radiusM / 2),
      color: "#0284C7",
      weight: 1.25,
      fillColor: "#0EA5E9",
      fillOpacity: 0.06,
      dashArray: "3 4",
    }).addTo(layer);

    // Линии пешеходной связи и маркеры остановок
    for (const s of stops) {
      L.polyline(
        [
          [lat, lon],
          [s.stop_lat, s.stop_lon],
        ],
        {
          color: "#64748B",
          weight: 1.2,
          opacity: 0.35,
          dashArray: "2 4",
        },
      ).addTo(layer);

      const hasTram = s.modes.includes("tram");
      const fillColor = hasTram
        ? "#DC2626"
        : s.actual_departures_per_hour_peak >= 20
          ? "#059669"
          : s.actual_departures_per_hour_peak >= 10
            ? "#2563EB"
            : "#64748B";

      const marker = L.circleMarker([s.stop_lat, s.stop_lon], {
        radius: Math.min(8.5, 4.5 + Math.log10(Math.max(2, s.actual_departures_per_hour_peak)) * 2.5),
        fillColor,
        color: "#FFFFFF",
        weight: 2,
        fillOpacity: 0.92,
      });

      marker.bindTooltip(
        `<div style="min-width:175px">
          <div style="font-weight:700">${esc(s.stop_name)}</div>
          <div style="color:#334155">Пешком: <b>${s.walk_time_min.toFixed(1)} мин</b> (${s.distance_m} м напрямую)</div>
          <div style="color:#475569">Факт: <b>${s.actual_departures_per_hour_peak.toFixed(1)} ТС/ч</b> · План: ${s.scheduled_departures_per_hour_peak.toFixed(1)}</div>
          <div style="color:#64748B">Маршруты: ${esc(s.routes.slice(0, 8).join(", "))}</div>
        </div>`,
      );
      marker.addTo(layer);
    }

    // Точка анализа (якорный маркер)
    L.circleMarker([lat, lon], {
      radius: 9,
      fillColor: "#1D4ED8",
      color: "#FFFFFF",
      weight: 3,
      fillOpacity: 1,
    })
      .bindTooltip(`Точка анализа (${lat.toFixed(4)}, ${lon.toFixed(4)})`)
      .addTo(layer);

    const targetZoom = radiusM <= 350 ? 15 : radiusM <= 700 ? 14 : 13;
    map.flyTo([lat, lon], targetZoom, { duration: 0.45 });
  }, [lat, lon, radiusM, stops]);

  return (
    <div className="isolate relative z-0 h-full min-h-[500px] w-full overflow-hidden rounded-[24px] border border-[#0D1626]/8 bg-white shadow-[0_1px_2px_rgba(13,22,38,0.04)]">
      <div ref={containerRef} className="h-full w-full cursor-crosshair" />
      <div className="pointer-events-none absolute top-3 left-14 z-[400] rounded-full border border-[#0D1626]/8 bg-white/95 px-3.5 py-1.5 text-xs font-medium text-[#1F2D45] shadow-xs backdrop-blur-md">
        Кликните в любую точку карты для расчёта <span className="font-mono-num text-[var(--hue-accent)]">/location-score</span>
      </div>
      <div className="pointer-events-none absolute right-3 bottom-3 z-[400] flex flex-wrap items-center gap-2.5 rounded-full border border-[#0D1626]/8 bg-white/95 px-3.5 py-1.5 text-[11px] text-[#384760] shadow-xs backdrop-blur-md">
        <span className="inline-flex items-center gap-1">
          <span className="h-2.5 w-2.5 rounded-full bg-[#DC2626]" /> Трамвай
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-2.5 w-2.5 rounded-full bg-[#059669]" /> ≥20 ТС/ч
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-2.5 w-2.5 rounded-full bg-[#2563EB]" /> 10–20 ТС/ч
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-2.5 w-2.5 rounded-full bg-[#64748B]" /> &lt;10 ТС/ч
        </span>
      </div>
    </div>
  );
}
