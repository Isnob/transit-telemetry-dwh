import { useEffect, useState } from "react";
import { ArrowRight, Check, Code2, Copy, Footprints, MapPin } from "lucide-react";
import { api } from "../lib/api";
import { fmtSigned } from "../lib/format";
import type { CityInfo, DataSourceMeta, LocationScoreResponse } from "../types/api";
import { ModeBadge } from "../components/Badges";
import { InfoPopover } from "../components/InfoPopover";
import { LocationMap } from "../components/LocationMap";
import { WavyProgress } from "../components/WavyProgress";

interface LocationScorePageProps {
  city: CityInfo;
  urlLat: number | null;
  urlLon: number | null;
  urlRadiusM: number | null;
  onChangeLocation: (lat: number, lon: number, radiusM: number, replace?: boolean) => void;
  onOpenStop: (stopId: string) => void;
  onDataSource: (meta: DataSourceMeta) => void;
}

const TIER_STYLES: Record<string, { bg: string; text: string; border: string; labelRu: string }> = {
  "Prime Transit Hub": {
    bg: "bg-emerald-50",
    text: "text-emerald-800",
    border: "border-emerald-200",
    labelRu: "Ключевой транспортный узел",
  },
  "High Accessibility": {
    bg: "bg-sky-50",
    text: "text-sky-800",
    border: "border-sky-200",
    labelRu: "Высокая доступность",
  },
  "Moderate Access": {
    bg: "bg-amber-50",
    text: "text-amber-800",
    border: "border-amber-200",
    labelRu: "Умеренная доступность",
  },
  "Limited Access": {
    bg: "bg-orange-50",
    text: "text-orange-800",
    border: "border-orange-200",
    labelRu: "Ограниченная доступность",
  },
  "Transit Desert": {
    bg: "bg-red-50",
    text: "text-red-800",
    border: "border-red-200",
    labelRu: "Транспортная пустыня",
  },
};

export function LocationScorePage({
  city,
  urlLat,
  urlLon,
  urlRadiusM,
  onChangeLocation,
  onOpenStop,
  onDataSource,
}: LocationScorePageProps) {
  const defaultPoint = city.landmarks[0] ?? { name: city.display_name, lat: city.center.lat, lon: city.center.lon };
  const coords = {
    lat: urlLat ?? defaultPoint.lat,
    lon: urlLon ?? defaultPoint.lon,
  };
  const radiusM = urlRadiusM ?? 500;

  const [data, setData] = useState<LocationScoreResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showApi, setShowApi] = useState(false);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    api
      .getLocationScore(city.city_id, coords.lat, coords.lon, radiusM, ctrl.signal)
      .then((res) => {
        if (ctrl.signal.aborted) return;
        setData(res);
        onDataSource(res.data_source);
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err instanceof Error ? err.message : "Ошибка расчёта доступности точки");
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false);
      });
    return () => ctrl.abort();
  }, [city.city_id, coords.lat, coords.lon, radiusM, onDataSource]);

  const apiUrl = `${window.location.origin}/api/v1/location-score?city_id=${city.city_id}&lat=${coords.lat.toFixed(5)}&lon=${coords.lon.toFixed(5)}&radius_m=${radiusM}`;
  const curlCmd = `curl -s "${apiUrl}" | jq`;

  const copyCurl = () => {
    navigator.clipboard?.writeText(curlCmd).then(() => {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    });
  };

  const tierStyle = data ? (TIER_STYLES[data.tier] ?? TIER_STYLES["Moderate Access"]) : TIER_STYLES["Moderate Access"];
  const paperGap =
    data && data.supply_delivery_pct !== null
      ? Math.round((data.supply_delivery_pct - 100) * 10) / 10
      : null;

  return (
    <div className="space-y-4">
      {/* Landmark Presets + Radius Control */}
      <div className="m3e-card space-y-2.5 p-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="mr-1 inline-flex items-center gap-1 text-xs font-semibold text-[#4A5872]">
              <MapPin className="h-3.5 w-3.5 text-[var(--hue-accent)]" />
              Точки:
            </span>
            {city.landmarks.map((lm) => {
              const active = Math.abs(lm.lat - coords.lat) < 0.0005 && Math.abs(lm.lon - coords.lon) < 0.0005;
              return (
                <button
                  key={lm.name}
                  type="button"
                  onClick={() => onChangeLocation(lm.lat, lm.lon, radiusM, false)}
                  className={`rounded-full px-3 py-1.5 text-xs font-semibold whitespace-nowrap transition-all ${
                    active
                      ? "bg-[var(--hue-container)] text-[var(--hue-on-container)] shadow-2xs"
                      : "bg-[#F2F6FC] text-[#384760] hover:bg-[#E7EEF9] hover:text-[#0D1626]"
                  }`}
                >
                  {lm.name}
                </button>
              );
            })}
          </div>

          <div className="flex items-center gap-3">
            <label className="flex items-center gap-2 text-xs whitespace-nowrap text-[#4A5872]">
              <span>Радиус:</span>
              <input
                type="range"
                min={250}
                max={1000}
                step={50}
                value={radiusM}
                onChange={(e) => onChangeLocation(coords.lat, coords.lon, Number(e.target.value), true)}
                className="w-24 accent-[var(--hue-accent)]"
              />
              <span className="font-mono-num w-12 text-right font-bold text-[#0D1626]">{radiusM} м</span>
            </label>
            <button
              type="button"
              onClick={() => setShowApi((v) => !v)}
              className={`inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-semibold whitespace-nowrap transition-all ${
                showApi
                  ? "bg-[#0D1626] text-white"
                  : "bg-[#F2F6FC] text-[#1F2D45] hover:bg-[#E7EEF9]"
              }`}
            >
              <Code2 className="h-3.5 w-3.5" />
              Пример API-запроса
            </button>
          </div>
        </div>
      </div>

      {/* Optional Live B2B REST API Drawer */}
      {error && (
        <div className="m3e-card border-red-200 bg-red-50/90 p-4 text-xs text-red-800">{error}</div>
      )}
      {showApi && (
        <div className="rounded-[24px] border border-slate-800 bg-[#0D1626] p-4 text-xs text-slate-200 shadow-lg">
          <div className="flex items-center justify-between gap-2">
            <span className="font-mono-num text-[11px] text-emerald-400">
              GET /api/v1/location-score (B2B PropTech / Ритейл / ПВЗ)
            </span>
            <button
              type="button"
              onClick={copyCurl}
              className="inline-flex items-center gap-1 rounded-full border border-slate-700 bg-slate-800 px-3 py-1 text-[11px] text-slate-200 hover:bg-slate-700"
            >
              {copied ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
              {copied ? "Скопировано" : "Копировать curl"}
            </button>
          </div>
          <pre className="font-mono-num mt-2 overflow-x-auto rounded-2xl bg-slate-900/90 p-3 text-[11px] text-sky-300">
            {curlCmd}
          </pre>
        </div>
      )}

      {/* Map + Scorecard Split */}
      <div className="grid grid-cols-1 items-stretch gap-5 xl:grid-cols-3">
        <div className="xl:col-span-2">
          <LocationMap
            lat={coords.lat}
            lon={coords.lon}
            radiusM={radiusM}
            stops={data?.stops ?? []}
            onPickPoint={(lat, lon) => onChangeLocation(lat, lon, radiusM, false)}
          />
        </div>

        {/* Location Score Card */}
        <div className="m3e-card flex flex-col justify-between p-5">
          {data ? (
            <div className="space-y-4">
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <span className="text-[11px] font-semibold tracking-wide text-[#4A5872] uppercase">
                      Оценка доступности точки
                    </span>
                    <InfoPopover
                      title="Индекс транспортной доступности (0–100)"
                      description="Оценивает, насколько удобно добираться до этой точки на общественном транспорте: учитывает фактическую частоту прибытий, разнообразие маршрутов/видов транспорта и соблюдение расписания."
                      formula="0.50·Подвоз + 0.25·Разнообразие + 0.25·Надёжность"
                      benchmark="≥ 85 — ключевой узел, 65–84 — высокая, < 25 — транспортная пустыня"
                    />
                  </div>
                  <span
                    className={`rounded-full border px-3 py-0.5 text-xs font-semibold whitespace-nowrap ${tierStyle.bg} ${tierStyle.border} ${tierStyle.text}`}
                  >
                    {tierStyle.labelRu}
                  </span>
                </div>
                <div className="flex items-baseline gap-1.5">
                  <span className="font-mono-num text-4xl font-bold tracking-tight text-[#0D1626]">
                    {data.score.toFixed(1)}
                  </span>
                  <span className="text-sm text-[#6B7A94]">/ 100</span>
                </div>
              </div>

              {/* 3-Factor Transparent Breakdown */}
              <div className="space-y-2.5 border-y border-[#0D1626]/7 py-3.5">
                {[
                  { label: "Эффективный подвоз (50%)", val: data.score_supply_component },
                  { label: "Разнообразие и рельсы (25%)", val: data.score_diversity_component },
                  { label: "Фактическая надёжность (25%)", val: data.score_reliability_component },
                ].map((c) => (
                  <div key={c.label}>
                    <div className="flex justify-between text-[11px]">
                      <span className="text-[#4A5872]">{c.label}</span>
                      <span className="font-mono-num font-bold text-[#0D1626]">{c.val.toFixed(1)}</span>
                    </div>
                    <div className="mt-1.5">
                      <WavyProgress value={c.val} color="var(--hue-accent)" />
                    </div>
                  </div>
                ))}
              </div>

              {/* Paper Transit vs Reality Card */}
              <div className="m3e-tonal-tile p-3.5">
                <div className="flex items-center justify-between text-[11px] font-semibold text-[#4A5872] uppercase">
                  <span className="inline-flex items-center gap-1">
                    <span>Реальный подвоз vs расписание</span>
                    <InfoPopover
                      title="Факт против «бумажного» расписания"
                      description="Сравнивает, сколько машин реально приходит на ближайшие остановки в час пик (по GPS) с тем, что заявлено в официальном GTFS-расписании. Одинаковые маршруты на соседних остановках не суммируются дважды."
                      formula="Вес остановки w(d) = 1 − (d / R)^1.5; пеший крюк ×1.25"
                    />
                  </span>
                  {paperGap !== null && (
                    <span
                      className={`font-mono-num ${
                        paperGap < -10 ? "text-red-700" : paperGap < -4 ? "text-amber-700" : "text-emerald-700"
                      }`}
                    >
                      {paperGap > 0 ? `+${paperGap}%` : `${paperGap}%`}
                    </span>
                  )}
                </div>
                <div className="mt-2 grid grid-cols-2 gap-2">
                  <div>
                    <div className="text-[11px] text-[#5B6B84]">Факт в час пик</div>
                    <div className="font-mono-num text-base font-bold text-[#0D1626]">
                      {data.effective_actual_veh_per_hour.toFixed(1)}{" "}
                      <span className="text-[11px] font-normal text-[#5B6B84]">ТС/ч</span>
                    </div>
                  </div>
                  <div>
                    <div className="text-[11px] text-[#5B6B84]">По расписанию</div>
                    <div className="font-mono-num text-base font-semibold text-[#4A5872]">
                      {data.effective_scheduled_veh_per_hour.toFixed(1)}{" "}
                      <span className="text-[11px] font-normal text-[#5B6B84]">ТС/ч</span>
                    </div>
                  </div>
                </div>
                <p className="mt-2 text-[11px] leading-snug text-[#5B6B84]">
                  Ближние остановки имеют больший вес, маршруты дедуплицированы, учтён реальный пеший путь ×1.25.
                </p>
              </div>

              {/* Key Catchment Numbers */}
              <div className="grid grid-cols-3 gap-2 text-center">
                <div className="m3e-tonal-tile p-2.5">
                  <div className="text-[10px] font-semibold text-[#5B6B84] uppercase">Остановки</div>
                  <div className="font-mono-num mt-0.5 text-base font-bold text-[#0D1626]">{data.stops_in_radius}</div>
                </div>
                <div className="m3e-tonal-tile p-2.5">
                  <div className="text-[10px] font-semibold text-[#5B6B84] uppercase">Маршруты</div>
                  <div className="font-mono-num mt-0.5 text-base font-bold text-[#0D1626]">{data.unique_routes_cnt}</div>
                </div>
                <div className="m3e-tonal-tile p-2.5">
                  <div className="text-[10px] font-semibold text-[#5B6B84] uppercase">Ближ. пешком</div>
                  <div className="font-mono-num mt-0.5 text-base font-bold whitespace-nowrap text-[#0D1626]">
                    {data.nearest_stop_walk_min !== null ? `${data.nearest_stop_walk_min.toFixed(1)} мин` : "—"}
                  </div>
                </div>
              </div>

              {data.mode_breakdown.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {data.mode_breakdown.map((mb) => (
                    <span
                      key={mb.transport_mode}
                      className="inline-flex items-center gap-1.5 rounded-full bg-[#F2F6FC] px-3 py-1 text-[11px]"
                    >
                      <ModeBadge mode={mb.transport_mode} compact />
                      <span className="font-mono-num font-bold text-[#0D1626]">
                        {mb.effective_actual_veh_per_hour.toFixed(1)} ТС/ч
                      </span>
                      <span className="text-[#5B6B84]">({mb.unique_routes_cnt})</span>
                    </span>
                  ))}
                </div>
              )}
            </div>
          ) : (
            <div className="flex h-full items-center justify-center text-xs text-[#6B7A94]">
              {loading ? "Расчёт доступности..." : "Кликните на карту"}
            </div>
          )}
        </div>
      </div>

      {/* Reachable Stops Table */}
      <div className="m3e-card overflow-hidden">
        <div className="flex items-center justify-between border-b border-[#0D1626]/7 px-5 py-3.5">
          <div className="flex items-center gap-2">
            <Footprints className="h-4 w-4 text-[var(--hue-accent)]" />
            <h3 className="text-[15px] font-bold tracking-tight text-[#0D1626]">
              Остановки в радиусе {radiusM} м ({data?.stops_in_radius ?? 0})
            </h3>
          </div>
          <span className="font-mono-num text-xs text-[#5B6B84]">
            {coords.lat.toFixed(5)}, {coords.lon.toFixed(5)}
          </span>
        </div>

        {data && data.stops.length > 0 ? (
          <div className="max-h-[300px] overflow-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="sticky top-0 bg-[#F2F6FC]">
                <tr className="border-b border-[#0D1626]/8 text-[11px] font-semibold tracking-wide text-[#4A5872] uppercase">
                  <th className="py-2.5 pr-3 pl-5">Остановка</th>
                  <th className="px-3 py-2.5">Транспорт</th>
                  <th className="px-3 py-2.5 text-right">Пешком</th>
                  <th className="px-3 py-2.5 text-right">Прибытий/ч (факт / план)</th>
                  <th className="px-3 py-2.5 text-right">Лишн. ожид.</th>
                  <th className="py-2.5 pr-5 pl-3">Маршруты</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#0D1626]/6">
                {data.stops.map((s) => (
                  <tr
                    key={s.stop_id}
                    onClick={() => onOpenStop(s.stop_id)}
                    className="group cursor-pointer transition-colors hover:bg-[#EDF2FA]/75"
                  >
                    <td className="py-2.5 pr-3 pl-5 font-medium text-[#0D1626] group-hover:text-[var(--hue-accent)]">
                      <span className="inline-flex items-center gap-1">
                        <span>{s.stop_name}</span>
                        <ArrowRight className="h-3 w-3 opacity-0 transition-opacity group-hover:opacity-100" />
                      </span>
                    </td>
                    <td className="px-3 py-2.5">
                      <div className="flex flex-wrap gap-1">
                        {s.modes.map((m) => (
                          <ModeBadge key={m} mode={m} compact />
                        ))}
                      </div>
                    </td>
                    <td className="font-mono-num px-3 py-2.5 text-right text-[#384760]">
                      <b>{s.walk_time_min.toFixed(1)} мин</b>{" "}
                      <span className="text-[#6B7A94]">({s.distance_m} м)</span>
                    </td>
                    <td className="font-mono-num px-3 py-2.5 text-right">
                      <span className="font-semibold text-[#0D1626]">
                        {s.actual_departures_per_hour_peak.toFixed(1)}
                      </span>
                      <span className="mx-1 text-slate-300">/</span>
                      <span className="text-[#5B6B84]">
                        {s.scheduled_departures_per_hour_peak.toFixed(1)} ТС/ч
                      </span>
                    </td>
                    <td className="font-mono-num px-3 py-2.5 text-right whitespace-nowrap text-[#384760]">
                      {fmtSigned(s.stop_ewt_min, 2, " мин")}
                    </td>
                    <td className="max-w-[240px] truncate py-2.5 pr-5 pl-3 text-[11px] text-[#5B6B84]">
                      {s.routes.slice(0, 10).join(", ")}
                      {s.routes.length > 10 ? ` +${s.routes.length - 10}` : ""}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="p-8 text-center text-xs text-[#6B7A94]">
            В радиусе {radiusM} м остановок общественного транспорта не найдено (транспортная пустыня).
            Попробуйте увеличить радиус или выбрать точку на суше.
          </div>
        )}
      </div>
    </div>
  );
}
