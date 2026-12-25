import { useEffect, useState } from "react";
import {
  Area,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ArrowLeft, ArrowRight, ChevronRight, Info, Moon, RefreshCw, Signpost } from "lucide-react";
import { fmtDurationSec, fmtInt, fmtNum, fmtPct, fmtSigned, fmtSpeed } from "../lib/format";
import type { BottleneckSegment, RouteDetailResponse } from "../types/api";
import { BottleneckClassBadge, GradeBadge, ModeBadge, RoutePill } from "./Badges";
import { InfoPopover } from "./InfoPopover";
import { RouteMap } from "./RouteMap";
import { WavyProgress } from "./WavyProgress";

interface RouteDetailViewProps {
  detail: RouteDetailResponse | null;
  loading: boolean;
  error: string | null;
  onClose: () => void;
  onSelectDirection: (routeId: string, directionId: number) => void;
  onOpenBottleneck: (seg: BottleneckSegment) => void;
  onOpenStop: (stopId: string) => void;
}

const HIST_COLORS: Record<string, string> = {
  bunched: "#DC2626",
  early: "#F59E0B",
  on_target: "#059669",
  late: "#F97316",
  gap: "#991B1B",
};

export function RouteDetailView({
  detail,
  loading,
  error,
  onClose,
  onSelectDirection,
  onOpenBottleneck,
  onOpenStop,
}: RouteDetailViewProps) {
  const [highlightedStopId, setHighlightedStopId] = useState<string | null>(null);

  useEffect(() => {
    setHighlightedStopId(null);
  }, [detail?.summary.route_id, detail?.summary.direction_id]);

  const backButton = (
    <button
      type="button"
      onClick={onClose}
      className="inline-flex items-center gap-1.5 rounded-full bg-white px-4 py-2 text-xs font-semibold text-[#1F2D45] shadow-[0_1px_2px_rgba(13,22,38,0.06)] ring-1 ring-[#0D1626]/8 transition-all hover:bg-[#EDF2FA]"
    >
      <ArrowLeft className="h-3.5 w-3.5" /> Все маршруты
    </button>
  );

  if (loading || (!detail && !error)) {
    return (
      <div className="space-y-4">
        {backButton}
        <div className="m3e-card h-96 animate-pulse" />
      </div>
    );
  }

  if (error || !detail) {
    return (
      <div className="space-y-4">
        {backButton}
        <div className="m3e-card border-red-200 bg-red-50/90 p-5 text-xs text-red-800">
          {error ?? "Не удалось загрузить паспорт маршрута"}
        </div>
      </div>
    );
  }

  const s = detail.summary;
  const highlightedStop = detail.stop_profile.find((sp) => sp.stop_id === highlightedStopId) ?? null;
  const slowestSegs = [...detail.segments].sort((a, b) => b.severity_score - a.severity_score).slice(0, 6);

  return (
    <div className="space-y-5">
      {/* Back + Direction switcher */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        {backButton}

        {detail.available_directions.length > 1 && (
          <div className="m3e-segmented inline-flex items-center gap-1">
            <RefreshCw className="ml-2 h-3.5 w-3.5 text-[#6B7A94]" />
            {detail.available_directions.map((dir) => (
              <button
                key={dir}
                type="button"
                data-active={dir === s.direction_id}
                onClick={() => {
                  setHighlightedStopId(null);
                  onSelectDirection(s.route_id, dir);
                }}
                className="m3e-segmented-btn"
              >
                {dir === 0 ? "Прямое направление (туда)" : "Обратное направление (обратно)"}
              </button>
            ))}
          </div>
        )}
      </div>

      {s.valid_headways_cnt === 0 && (
        <div className="m3e-card flex items-start gap-3 border-amber-200 bg-amber-50/85 p-4 text-xs text-amber-950">
          <Info className="mt-0.5 h-4 w-4 flex-shrink-0 text-amber-600" />
          <div>
            <span className="font-semibold">По этому направлению пока нет накопленных GPS-интервалов.</span>{" "}
            Отображены паспорт, геометрия трассы и последовательность остановок из справочника GTFS Static.
          </div>
        </div>
      )}

      {/* Route Passport Header Card */}
      <div className="m3e-card p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <RoutePill shortName={s.route_short_name} mode={s.transport_mode} color={s.route_color} />
              <ModeBadge mode={s.transport_mode} />
              {s.is_circular && (
                <span className="rounded-full bg-[var(--hue-container)] px-2.5 py-0.5 text-[11px] font-semibold text-[var(--hue-on-container)]">
                  Кольцевой
                </span>
              )}
              {s.is_night && (
                <span className="inline-flex items-center gap-1 rounded-full bg-slate-800 px-2.5 py-0.5 text-[11px] font-semibold text-white">
                  <Moon className="h-3 w-3" /> Ночной
                </span>
              )}
              <span className="text-xs text-[#6B7A94]">ID: {s.route_id}</span>
            </div>
            <h2 className="text-lg font-bold tracking-tight text-[#0D1626]">{s.route_long_name}</h2>
            {(s.origin_stop_name || s.destination_stop_name) && (
              <p className="text-xs font-medium text-[#1F2D45]">
                Направление: {s.origin_stop_name ?? "Старт"} {s.is_circular ? "↻" : "→"}{" "}
                {s.destination_stop_name ?? "Финиш"}
              </p>
            )}
            <p className="text-xs text-[#4A5872]">
              Перевозчик: <span className="font-semibold text-[#1F2D45]">{s.operator_name}</span> · Трасса{" "}
              <span className="font-mono-num font-semibold text-[#1F2D45]">{fmtNum(s.track_length_km, 2)} км</span> ·{" "}
              <span className="font-mono-num font-semibold text-[#1F2D45]">{s.stops_cnt}</span> остановок ·{" "}
              <span className="font-mono-num font-semibold text-[#1F2D45]">{fmtInt(s.completed_trips_cnt)}</span> рейсов
            </p>
          </div>

          <div className="flex items-center gap-4">
            <div className="text-right">
              <div className="text-[11px] font-semibold tracking-wide text-[#5B6B84] uppercase">Индекс надёжности</div>
              <div className="mt-0.5 flex items-center justify-end gap-2">
                <span className="font-mono-num text-3xl font-bold tracking-tight text-[#0D1626]">
                  {s.valid_headways_cnt > 0 ? s.reliability_score.toFixed(1) : "—"}
                </span>
                <GradeBadge grade={s.reliability_grade} />
              </div>
            </div>
          </div>
        </div>

        {/* Transparent 4-Component Score Breakdown */}
        <div className="mt-5 grid grid-cols-2 gap-3 border-t border-[#0D1626]/7 pt-4 sm:grid-cols-4">
          {[
            { label: "Соблюдение (40%)", val: s.score_adherence_component, detail: `Факт: ${fmtPct(s.headway_adherence_pct)}` },
            { label: "Анти-пачки (25%)", val: s.score_bunching_component, detail: `Пачки: ${fmtPct(s.bunching_rate_pct)}` },
            { label: "Анти-разрывы (20%)", val: s.score_gap_component, detail: `Разрывы: ${fmtPct(s.gap_rate_pct)}` },
            { label: "Эффективность EWT (15%)", val: s.score_ewt_component, detail: `EWT: ${fmtSigned(s.ewt_min, 2, " мин")}` },
          ].map((comp) => (
            <div key={comp.label} className="m3e-tonal-tile p-3">
              <div className="flex items-center justify-between text-[11px]">
                <span className="text-[#4A5872]">{comp.label}</span>
                <span className="font-mono-num font-bold text-[#0D1626]">{comp.val.toFixed(0)}</span>
              </div>
              <div className="mt-2">
                <WavyProgress value={comp.val} color="var(--hue-accent)" />
              </div>
              <div className="mt-1.5 text-[11px] text-[#5B6B84]">{comp.detail}</div>
            </div>
          ))}
        </div>

        {/* Core Route Metrics Strip */}
        <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          {[
            {
              k: "Интервал (факт / план)",
              v: `${fmtNum(s.avg_actual_headway_min, 1)} / ${fmtNum(s.avg_scheduled_headway_min, 1)} мин`,
              help: "Средний фактический интервал между машинами по сравнению с плановым расписанием.",
            },
            {
              k: "Ожидание (факт / план)",
              v: `${fmtNum(s.awt_min, 2)} / ${fmtNum(s.swt_min, 2)} мин`,
              help: "Среднее фактическое время ожидания пассажира на остановке (AWT) против идеального по графику (SWT).",
            },
            {
              k: "Разброс интервалов (CV)",
              v: fmtNum(s.headway_cv, 3),
              help: "Коэффициент вариации интервалов (σ / μ). Чем ближе к 0, тем ровнее интервалы; > 0.45 означает хаотичное движение.",
            },
            {
              k: "Средняя скорость",
              v: fmtSpeed(s.commercial_speed_kmh),
              help: "Коммерческая скорость от старта до финиша с учётом остановок и пробок.",
            },
            {
              k: "Время рейса (обычно / пик)",
              v: `${fmtNum(s.median_trip_duration_min, 1)} / ${fmtNum(s.p90_trip_duration_min, 1)} мин`,
              help: "Медианная (обычная, P50) и затяжная (90-й перцентиль, P90) длительность полного рейса.",
            },
            {
              k: "Покрытие расписанием",
              v: fmtPct(s.schedule_match_pct),
              help: "Доля фактических интервалов, для которых найден точный плановый интервал в GTFS.",
            },
          ].map((m) => (
            <div key={m.k} className="m3e-tonal-tile px-3 py-2.5">
              <div className="flex items-center justify-between gap-1 text-[11px] text-[#5B6B84]">
                <span className="truncate">{m.k}</span>
                <InfoPopover title={m.k} description={m.help} />
              </div>
              <div className="font-mono-num mt-0.5 text-xs font-bold text-[#0D1626]">{m.v}</div>
            </div>
          ))}
        </div>
      </div>

      {/* Map + Headway Distribution */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
        <div className="m3e-card p-5 xl:col-span-2">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-[15px] font-bold tracking-tight text-[#0D1626]">
                География трассы и скорости по перегонам
              </h3>
              <p className="text-xs text-[#4A5872]">
                Реальная геометрия GTFS · кликните на остановку на карте или графике для перехода к её статистике
              </p>
            </div>
            {highlightedStop && (
              <button
                type="button"
                onClick={() => onOpenStop(highlightedStop.stop_id)}
                className="inline-flex items-center gap-1.5 rounded-full bg-[var(--hue-container)] px-3 py-1.5 text-xs font-semibold text-[var(--hue-on-container)] transition-transform hover:brightness-98 active:scale-97"
              >
                <Signpost className="h-3.5 w-3.5" />
                <span>Статистика «{highlightedStop.stop_name}»</span>
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
          <RouteMap
            trackCoords={detail.track_coords}
            stops={detail.stop_profile}
            segments={detail.segments}
            highlightedStopId={highlightedStopId}
            onSelectStop={setHighlightedStopId}
          />
        </div>

        <div className="m3e-card flex flex-col justify-between p-5">
          <div>
            <h3 className="text-[15px] font-bold tracking-tight text-[#0D1626]">Распределение интервалов</h3>
            <p className="mt-0.5 text-xs text-[#4A5872]">
              Отношение фактического интервала к плановому (actual / scheduled)
            </p>
            <div className="mt-3 h-[240px] w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  data={detail.headway_distribution}
                  layout="vertical"
                  margin={{ top: 4, right: 16, left: 6, bottom: 0 }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" horizontal={false} />
                  <XAxis type="number" unit="%" tick={{ fontSize: 11, fill: "#64748B" }} axisLine={false} tickLine={false} />
                  <YAxis
                    type="category"
                    dataKey="label"
                    width={118}
                    tick={{ fontSize: 11, fill: "#334155" }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <Tooltip
                    contentStyle={{ borderRadius: "14px", border: "1px solid #E2E8F0", fontSize: "12px" }}
                    formatter={(val: number, _name, item) => [
                      `${val.toFixed(1)}% (${fmtInt(item.payload.count)} набл.)`,
                      "Доля",
                    ]}
                  />
                  <Bar dataKey="share_pct" radius={[0, 6, 6, 0]} barSize={20} isAnimationActive={false}>
                    {detail.headway_distribution.map((entry) => (
                      <Cell key={entry.bucket} fill={HIST_COLORS[entry.status] ?? "#64748B"} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
          <p className="m3e-tonal-tile p-3 text-[11px] leading-relaxed text-[#4A5872]">
            Пороги классификации:{" "}
            <span className="font-mono-num font-semibold text-[#0D1626]">&lt;0.5×</span> — пачка,{" "}
            <span className="font-mono-num font-semibold text-[#0D1626]">0.75–1.25×</span> — целевой коридор,{" "}
            <span className="font-mono-num font-semibold text-[#0D1626]">&gt;1.5×</span> — разрыв.
          </p>
        </div>
      </div>

      {/* Signature 1D-Linearization Snowball Profile + Hourly Profile */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
        <div className="m3e-card p-5">
          <div className="mb-2 flex flex-wrap items-start justify-between gap-2">
            <div>
              <div className="flex items-center gap-1.5">
                <h3 className="text-[15px] font-bold tracking-tight text-[#0D1626]">
                  Как сбивается график по ходу маршрута (от старта к финишу)
                </h3>
                <InfoPopover
                  align="left"
                  title="Эффект «снежного кома» на маршруте"
                  description="Ось X — доля пройденного пути от начальной остановки (0%) до конечной (100%). Если машина задерживается в начале, на следующих остановках скапливается больше пассажиров и сзади её догоняет следующая («паровозик»). Нажмите на точку, чтобы подсветить остановку на карте."
                />
              </div>
              <p className="mt-0.5 text-xs text-[#4A5872]">
                Рост лишнего ожидания (EWT) и «паровозиков» вдоль трассы · клик подсветит остановку на карте
              </p>
            </div>
            <div className="flex items-center gap-3 text-[11px] text-[#5B6B84]">
              <span className="inline-flex items-center gap-1">
                <span className="h-2.5 w-2.5 rounded-full bg-blue-600" /> EWT (мин)
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="h-0.5 w-3.5 bg-red-600" /> Пачки (%)
              </span>
            </div>
          </div>
          <div className="h-[250px] w-full">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart
                data={detail.stop_profile}
                margin={{ top: 8, right: 12, left: -4, bottom: 0 }}
                onClick={(state) => {
                  const sid = state?.activePayload?.[0]?.payload?.stop_id as string | undefined;
                  if (sid) setHighlightedStopId(sid);
                }}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                <XAxis
                  type="number"
                  dataKey="stop_pos"
                  domain={[0, 1]}
                  ticks={[0, 0.25, 0.5, 0.75, 1]}
                  tickFormatter={(p: number) => `${Math.round(p * 100)}%`}
                  tick={{ fontSize: 11, fill: "#64748B" }}
                  axisLine={{ stroke: "#CBD5E1" }}
                  tickLine={false}
                />
                <YAxis yAxisId="left" unit=" мин" width={54} tick={{ fontSize: 11, fill: "#64748B" }} axisLine={false} tickLine={false} />
                <YAxis yAxisId="right" orientation="right" unit="%" width={42} tick={{ fontSize: 11, fill: "#64748B" }} axisLine={false} tickLine={false} />
                <Tooltip
                  contentStyle={{ borderRadius: "14px", border: "1px solid #E2E8F0", fontSize: "12px" }}
                  labelFormatter={(_v, payload) => {
                    const pt = payload?.[0]?.payload;
                    return pt ? `#${pt.stop_order} ${pt.stop_name} (${Math.round(pt.stop_pos * 100)}%)` : "";
                  }}
                  formatter={(value: number, name: string) =>
                    name === "ewt_min"
                      ? [fmtSigned(value, 2, " мин"), "EWT на остановке"]
                      : [fmtPct(value), "Доля пачек"]
                  }
                />
                <Area
                  yAxisId="left"
                  type="monotone"
                  dataKey="ewt_min"
                  stroke="#2563EB"
                  fill="#DBEAFE"
                  strokeWidth={2}
                  name="ewt_min"
                  isAnimationActive={false}
                />
                <Line
                  yAxisId="right"
                  type="monotone"
                  dataKey="bunching_rate_pct"
                  stroke="#DC2626"
                  strokeWidth={2}
                  dot={false}
                  name="bunching_rate_pct"
                  isAnimationActive={false}
                />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="m3e-card p-5">
          <div className="mb-2 flex flex-wrap items-start justify-between gap-2">
            <div>
              <h3 className="text-[15px] font-bold tracking-tight text-[#0D1626]">Почасовой профиль интервалов</h3>
              <p className="mt-0.5 text-xs text-[#4A5872]">
                Фактический и плановый интервал по наблюдаемым часам + лишнее ожидание (EWT)
              </p>
            </div>
            <div className="flex items-center gap-3 text-[11px] text-[#5B6B84]">
              <span className="inline-flex items-center gap-1">
                <span className="h-0.5 w-3.5 bg-blue-700" /> Факт
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="h-0.5 w-3.5 border-t-2 border-dashed border-slate-500" /> План
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="h-2.5 w-2.5 rounded-xs bg-amber-500/80" /> EWT
              </span>
            </div>
          </div>
          <div className="h-[250px] w-full">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart
                data={Array.from({ length: 24 }, (_, hour) => {
                  const pt = detail.hourly_profile.find((h) => h.local_hour === hour);
                  return {
                    local_hour: hour,
                    avg_actual_headway_min: pt?.avg_actual_headway_min ?? null,
                    avg_scheduled_headway_min: pt?.avg_scheduled_headway_min ?? null,
                    ewt_min: pt?.ewt_min ?? null,
                  };
                })}
                margin={{ top: 8, right: 12, left: -4, bottom: 0 }}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                <XAxis
                  dataKey="local_hour"
                  tickFormatter={(h: number) => `${String(h).padStart(2, "0")}:00`}
                  tick={{ fontSize: 11, fill: "#64748B" }}
                  axisLine={{ stroke: "#CBD5E1" }}
                  tickLine={false}
                />
                <YAxis width={54} tick={{ fontSize: 11, fill: "#64748B" }} axisLine={false} tickLine={false} unit=" мин" />
                <Tooltip
                  contentStyle={{ borderRadius: "14px", border: "1px solid #E2E8F0", fontSize: "12px" }}
                  labelFormatter={(h) => `${String(h).padStart(2, "0")}:00 – ${String(h).padStart(2, "0")}:59`}
                  formatter={(val: number, name: string) => {
                    const map: Record<string, string> = {
                      avg_actual_headway_min: "Факт. интервал",
                      avg_scheduled_headway_min: "План. интервал",
                      ewt_min: "EWT",
                    };
                    return [
                      name === "ewt_min"
                        ? fmtSigned(val, 2, " мин")
                        : val !== null && val !== undefined
                          ? `${fmtNum(val, 1)} мин`
                          : "—",
                      map[name] ?? name,
                    ];
                  }}
                />
                <Bar dataKey="ewt_min" fill="#F59E0B" opacity={0.75} barSize={10} radius={[3, 3, 0, 0]} name="ewt_min" isAnimationActive={false} />
                <Line type="monotone" dataKey="avg_actual_headway_min" connectNulls={false} stroke="#1D4ED8" strokeWidth={2.2} dot={{ r: 3, fill: "#1D4ED8" }} name="avg_actual_headway_min" isAnimationActive={false} />
                <Line type="monotone" dataKey="avg_scheduled_headway_min" connectNulls={false} stroke="#64748B" strokeWidth={1.6} strokeDasharray="4 4" dot={{ r: 2.5, fill: "#64748B" }} name="avg_scheduled_headway_min" isAnimationActive={false} />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Route Stops Interactive List */}
      {detail.stop_profile.length > 0 && (
        <div className="m3e-card overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#0D1626]/7 px-5 py-3.5">
            <div>
              <h3 className="text-[15px] font-bold tracking-tight text-[#0D1626]">
                Остановки маршрута по ходу движения ({detail.stop_profile.length})
              </h3>
              <p className="text-xs text-[#4A5872]">
                Нажмите на остановку, чтобы открыть её статистику: сколько транспорта приходит в час и по каким направлениям
              </p>
            </div>
          </div>
          <div className="max-h-[280px] overflow-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="sticky top-0 bg-[#F2F6FC]">
                <tr className="border-b border-[#0D1626]/8 text-[10.5px] font-semibold tracking-wide text-[#4A5872] uppercase">
                  <th className="py-2.5 pr-2 pl-5">#</th>
                  <th className="px-2 py-2.5">Остановка</th>
                  <th className="px-2 py-2.5 text-right">Позиция</th>
                  <th className="px-2 py-2.5 text-right">Интервал (факт / план)</th>
                  <th className="px-2 py-2.5 text-right">Лишн. ож. (EWT)</th>
                  <th className="px-2 py-2.5 text-right">Пачки</th>
                  <th className="py-2.5 pr-5 pl-2 text-right">В графике</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#0D1626]/6">
                {detail.stop_profile.map((sp) => (
                  <tr
                    key={`${sp.stop_order}:${sp.stop_id}`}
                    onMouseEnter={() => setHighlightedStopId(sp.stop_id)}
                    onClick={() => onOpenStop(sp.stop_id)}
                    className={`group cursor-pointer transition-colors ${
                      highlightedStopId === sp.stop_id ? "bg-[var(--hue-container)]/50" : "hover:bg-[#EDF2FA]/75"
                    }`}
                  >
                    <td className="font-mono-num py-2 pr-2 pl-5 text-[#6B7A94]">{sp.stop_order}</td>
                    <td className="px-2 py-2 font-medium text-[#0D1626] group-hover:text-[var(--hue-accent)]">
                      {sp.stop_name}
                    </td>
                    <td className="font-mono-num px-2 py-2 text-right text-[#5B6B84]">
                      {Math.round(sp.stop_pos * 100)}%
                    </td>
                    <td className="font-mono-num px-2 py-2 text-right text-[#384760]">
                      {sp.avg_actual_headway_min === null && sp.avg_scheduled_headway_min === null
                        ? "—"
                        : `${fmtNum(sp.avg_actual_headway_min, 1)} / ${fmtNum(sp.avg_scheduled_headway_min, 1)} мин`}
                    </td>
                    <td className="font-mono-num px-2 py-2 text-right font-semibold text-[#1F2D45]">
                      {fmtSigned(sp.ewt_min, 2, " мин")}
                    </td>
                    <td className="font-mono-num px-2 py-2 text-right text-red-700">{fmtPct(sp.bunching_rate_pct)}</td>
                    <td className="font-mono-num py-2 pr-5 pl-2 text-right text-[#384760]">
                      <div className="inline-flex items-center gap-1">
                        <span>{fmtPct(sp.headway_adherence_pct)}</span>
                        <ChevronRight className="h-3.5 w-3.5 text-[#8A97AE] group-hover:text-[var(--hue-accent)]" />
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Slowest Segments of This Route */}
      {slowestSegs.length > 0 && (
        <div className="m3e-card p-5">
          <h3 className="text-[15px] font-bold tracking-tight text-[#0D1626]">Самые медленные перегоны маршрута</h3>
          <p className="mt-0.5 text-xs text-[#4A5872]">
            Нажмите на перегон, чтобы открыть его на общегородской карте заторов
          </p>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-[#0D1626]/8 text-[11px] font-semibold tracking-wide text-[#4A5872] uppercase">
                  <th className="py-2.5 pr-3">Перегон</th>
                  <th className="px-3 py-2.5 text-right">Дист.</th>
                  <th className="px-3 py-2.5 text-right">Скорость (обычн. / пик)</th>
                  <th className="px-3 py-2.5 text-right">Замедление (TTI)</th>
                  <th className="px-3 py-2.5 text-right">Разброс (BTI)</th>
                  <th className="px-3 py-2.5 text-right">Потеря времени</th>
                  <th className="pl-3 py-2.5">Статус</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#0D1626]/6">
                {slowestSegs.map((seg) => (
                  <tr
                    key={`${seg.from_stop_id}:${seg.to_stop_id}`}
                    onClick={() => onOpenBottleneck(seg)}
                    className="cursor-pointer transition-colors hover:bg-[#EDF2FA]/75"
                  >
                    <td className="py-2.5 pr-3 font-medium text-[#0D1626]">
                      {seg.from_stop_name} → {seg.to_stop_name}
                    </td>
                    <td className="font-mono-num px-3 py-2.5 text-right text-[#4A5872]">{seg.dist_m} м</td>
                    <td className="font-mono-num px-3 py-2.5 text-right font-semibold text-[#0D1626]">
                      {seg.median_speed_kmh.toFixed(1)} / {fmtSpeed(seg.peak_median_speed_kmh)}
                    </td>
                    <td className="font-mono-num px-3 py-2.5 text-right text-[#384760]">
                      {seg.travel_time_index.toFixed(2)}×
                    </td>
                    <td className="font-mono-num px-3 py-2.5 text-right text-[#384760]">
                      {seg.buffer_time_index.toFixed(2)}
                    </td>
                    <td className="font-mono-num px-3 py-2.5 text-right text-red-700">
                      +{fmtDurationSec(seg.delay_sec_per_trip)}
                    </td>
                    <td className="pl-3 py-2.5">
                      <BottleneckClassBadge cls={seg.bottleneck_class} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
