import { useEffect, useState } from "react";
import { Check, Code2, Copy, Footprints, MapPin } from "lucide-react";
import { api } from "../lib/api";
import { fmtSigned } from "../lib/format";
import type { CityInfo, DataSourceMeta, LocationScoreResponse } from "../types/api";
import { ModeBadge } from "../components/Badges";
import { InfoPopover } from "../components/InfoPopover";
import { LocationMap } from "../components/LocationMap";

interface LocationScorePageProps {
  city: CityInfo;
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

export function LocationScorePage({ city, onDataSource }: LocationScorePageProps) {
  const defaultPoint = city.landmarks[0] ?? { name: city.display_name, lat: city.center.lat, lon: city.center.lon };
  const [coords, setCoords] = useState<{ lat: number; lon: number }>({
    lat: defaultPoint.lat,
    lon: defaultPoint.lon,
  });
  const [radiusM, setRadiusM] = useState<number>(500);
  const [data, setData] = useState<LocationScoreResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [showApi, setShowApi] = useState(false);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    const pt = city.landmarks[0] ?? { lat: city.center.lat, lon: city.center.lon };
    setCoords({ lat: pt.lat, lon: pt.lon });
  }, [city.city_id]);

  useEffect(() => {
    const ctrl = new AbortController();
    setLoading(true);
    api
      .getLocationScore(city.city_id, coords.lat, coords.lon, radiusM, ctrl.signal)
      .then((res) => {
        setData(res);
        onDataSource(res.data_source);
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
      })
      .finally(() => setLoading(false));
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
      <div className="space-y-2.5 rounded-xl border border-slate-200/90 bg-white p-3.5 shadow-2xs">
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="mr-1 inline-flex items-center gap-1 text-xs font-medium text-slate-500">
              <MapPin className="h-3.5 w-3.5 text-blue-600" />
              Точки:
            </span>
            {city.landmarks.map((lm) => {
              const active = Math.abs(lm.lat - coords.lat) < 0.0005 && Math.abs(lm.lon - coords.lon) < 0.0005;
              return (
                <button
                  key={lm.name}
                  type="button"
                  onClick={() => setCoords({ lat: lm.lat, lon: lm.lon })}
                  className={`rounded-lg border px-2.5 py-1 text-xs font-medium whitespace-nowrap transition-colors ${
                    active
                      ? "border-blue-300 bg-blue-50 text-blue-800"
                      : "border-slate-200 bg-slate-50 text-slate-600 hover:bg-white hover:text-slate-900"
                  }`}
                >
                  {lm.name}
                </button>
              );
            })}
          </div>

          <div className="flex items-center gap-3">
            <label className="flex items-center gap-2 text-xs whitespace-nowrap text-slate-600">
              <span>Радиус:</span>
              <input
                type="range"
                min={250}
                max={1000}
                step={50}
                value={radiusM}
                onChange={(e) => setRadiusM(Number(e.target.value))}
                className="w-24 accent-blue-600"
              />
              <span className="font-mono-num w-12 text-right font-semibold text-slate-900">{radiusM} м</span>
            </label>
            <button
              type="button"
              onClick={() => setShowApi((v) => !v)}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium whitespace-nowrap transition-colors ${
                showApi
                  ? "border-slate-900 bg-slate-900 text-white"
                  : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
              }`}
            >
              <Code2 className="h-3.5 w-3.5" />
              Пример API-запроса
            </button>
          </div>
        </div>
      </div>

      {/* Optional Live B2B REST API Drawer */}
      {showApi && (
        <div className="rounded-xl border border-slate-800 bg-slate-950 p-4 text-xs text-slate-200">
          <div className="flex items-center justify-between gap-2">
            <span className="font-mono-num text-[11px] text-emerald-400">
              GET /api/v1/location-score (B2B PropTech / Ритейл / ПВЗ)
            </span>
            <button
              type="button"
              onClick={copyCurl}
              className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-800 px-2.5 py-1 text-[11px] text-slate-200 hover:bg-slate-700"
            >
              {copied ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
              {copied ? "Скопировано" : "Копировать curl"}
            </button>
          </div>
          <pre className="font-mono-num mt-2 overflow-x-auto rounded-lg bg-slate-900 p-2.5 text-[11px] text-sky-300">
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
            onPickPoint={(lat, lon) => setCoords({ lat, lon })}
          />
        </div>

        {/* Location Score Card */}
        <div className="flex flex-col justify-between rounded-xl border border-slate-200/90 bg-white p-5 shadow-2xs">
          {data ? (
            <div className="space-y-4">
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <span className="text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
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
                    className={`rounded-lg border px-2.5 py-0.5 text-xs font-semibold whitespace-nowrap ${tierStyle.bg} ${tierStyle.border} ${tierStyle.text}`}
                  >
                    {tierStyle.labelRu}
                  </span>
                </div>
                <div className="flex items-baseline gap-1.5">
                  <span className="font-mono-num text-4xl font-bold text-slate-900">
                    {data.score.toFixed(1)}
                  </span>
                  <span className="text-sm text-slate-400">/ 100</span>
                </div>
              </div>

              {/* 3-Factor Transparent Breakdown */}
              <div className="space-y-2 border-y border-slate-100 py-3">
                {[
                  { label: "Эффективный подвоз (50%)", val: data.score_supply_component },
                  { label: "Разнообразие и рельсы (25%)", val: data.score_diversity_component },
                  { label: "Фактическая надёжность (25%)", val: data.score_reliability_component },
                ].map((c) => (
                  <div key={c.label}>
                    <div className="flex justify-between text-[11px]">
                      <span className="text-slate-500">{c.label}</span>
                      <span className="font-mono-num font-semibold text-slate-800">{c.val.toFixed(1)}</span>
                    </div>
                    <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                      <div
                        className="h-full rounded-full bg-blue-600 transition-all"
                        style={{ width: `${Math.min(100, c.val)}%` }}
                      />
                    </div>
                  </div>
                ))}
              </div>

              {/* Paper Transit vs Reality Card */}
              <div className="rounded-lg border border-slate-200/80 bg-slate-50/70 p-3">
                <div className="flex items-center justify-between text-[11px] font-semibold text-slate-500 uppercase">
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
                    <div className="text-[11px] text-slate-400">Факт в час пик</div>
                    <div className="font-mono-num text-base font-bold text-slate-900">
                      {data.effective_actual_veh_per_hour.toFixed(1)}{" "}
                      <span className="text-[11px] font-normal text-slate-500">ТС/ч</span>
                    </div>
                  </div>
                  <div>
                    <div className="text-[11px] text-slate-400">По расписанию</div>
                    <div className="font-mono-num text-base font-semibold text-slate-600">
                      {data.effective_scheduled_veh_per_hour.toFixed(1)}{" "}
                      <span className="text-[11px] font-normal text-slate-500">ТС/ч</span>
                    </div>
                  </div>
                </div>
                <p className="mt-2 text-[11px] leading-snug text-slate-500">
                  Ближние остановки имеют больший вес, маршруты дедуплицированы, учтён реальный пеший путь ×1.25.
                </p>
              </div>

              {/* Key Catchment Numbers */}
              <div className="grid grid-cols-3 gap-2 text-center">
                <div className="rounded-lg border border-slate-100 p-2">
                  <div className="text-[10px] text-slate-400 uppercase">Остановки</div>
                  <div className="font-mono-num mt-0.5 text-base font-bold text-slate-900">{data.stops_in_radius}</div>
                </div>
                <div className="rounded-lg border border-slate-100 p-2">
                  <div className="text-[10px] text-slate-400 uppercase">Маршруты</div>
                  <div className="font-mono-num mt-0.5 text-base font-bold text-slate-900">{data.unique_routes_cnt}</div>
                </div>
                <div className="rounded-lg border border-slate-100 p-2">
                  <div className="text-[10px] text-slate-400 uppercase">Ближ. пешком</div>
                  <div className="font-mono-num mt-0.5 text-base font-bold whitespace-nowrap text-slate-900">
                    {data.nearest_stop_walk_min !== null ? `${data.nearest_stop_walk_min.toFixed(1)} мин` : "—"}
                  </div>
                </div>
              </div>

              {data.mode_breakdown.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {data.mode_breakdown.map((mb) => (
                    <span
                      key={mb.transport_mode}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px]"
                    >
                      <ModeBadge mode={mb.transport_mode} compact />
                      <span className="font-mono-num font-semibold text-slate-800">
                        {mb.effective_actual_veh_per_hour.toFixed(1)} ТС/ч
                      </span>
                      <span className="text-slate-400">({mb.unique_routes_cnt})</span>
                    </span>
                  ))}
                </div>
              )}
            </div>
          ) : (
            <div className="flex h-full items-center justify-center text-xs text-slate-400">
              {loading ? "Расчёт доступности..." : "Кликните на карту"}
            </div>
          )}
        </div>
      </div>

      {/* Reachable Stops Table */}
      <div className="overflow-hidden rounded-xl border border-slate-200/90 bg-white shadow-2xs">
        <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
          <div className="flex items-center gap-2">
            <Footprints className="h-4 w-4 text-blue-600" />
            <h3 className="text-sm font-semibold text-slate-900">
              Остановки в радиусе {radiusM} м ({data?.stops_in_radius ?? 0})
            </h3>
          </div>
          <span className="font-mono-num text-xs text-slate-400">
            {coords.lat.toFixed(5)}, {coords.lon.toFixed(5)}
          </span>
        </div>

        {data && data.stops.length > 0 ? (
          <div className="max-h-[300px] overflow-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="sticky top-0 bg-slate-50">
                <tr className="border-b border-slate-200 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
                  <th className="py-2.5 pr-3 pl-4">Остановка</th>
                  <th className="px-3 py-2.5">Транспорт</th>
                  <th className="px-3 py-2.5 text-right">Пешком</th>
                  <th className="px-3 py-2.5 text-right">Прибытий/ч (факт / план)</th>
                  <th className="px-3 py-2.5 text-right">Лишн. ожид.</th>
                  <th className="py-2.5 pr-4 pl-3">Маршруты</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.stops.map((s) => (
                  <tr key={s.stop_id} className="hover:bg-slate-50/70">
                    <td className="py-2.5 pr-3 pl-4 font-medium text-slate-900">{s.stop_name}</td>
                    <td className="px-3 py-2.5">
                      <div className="flex flex-wrap gap-1">
                        {s.modes.map((m) => (
                          <ModeBadge key={m} mode={m} compact />
                        ))}
                      </div>
                    </td>
                    <td className="font-mono-num px-3 py-2.5 text-right text-slate-700">
                      <b>{s.walk_time_min.toFixed(1)} мин</b>{" "}
                      <span className="text-slate-400">({s.distance_m} м)</span>
                    </td>
                    <td className="font-mono-num px-3 py-2.5 text-right">
                      <span className="font-semibold text-slate-900">
                        {s.actual_departures_per_hour_peak.toFixed(1)}
                      </span>
                      <span className="mx-1 text-slate-300">/</span>
                      <span className="text-slate-500">
                        {s.scheduled_departures_per_hour_peak.toFixed(1)} ТС/ч
                      </span>
                    </td>
                    <td className="font-mono-num px-3 py-2.5 text-right whitespace-nowrap text-slate-700">
                      {fmtSigned(s.stop_ewt_min, 2, " мин")}
                    </td>
                    <td className="max-w-[240px] truncate py-2.5 pr-4 pl-3 text-[11px] text-slate-500">
                      {s.routes.slice(0, 10).join(", ")}
                      {s.routes.length > 10 ? ` +${s.routes.length - 10}` : ""}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="p-8 text-center text-xs text-slate-400">
            В радиусе {radiusM} м остановок общественного транспорта не найдено (транспортная пустыня).
            Попробуйте увеличить радиус или выбрать точку на суше.
          </div>
        )}
      </div>
    </div>
  );
}
