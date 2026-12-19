import { useEffect, useRef, useState } from "react";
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
import {
  ArrowLeft,
  ArrowUpDown,
  ChevronRight,
  RefreshCw,
  Search,
  X,
} from "lucide-react";
import { api } from "../lib/api";
import { fmtDirectionLabel, fmtDurationSec, fmtInt, fmtNum, fmtSigned } from "../lib/format";
import type {
  BottleneckSegment,
  DataSourceMeta,
  ReliabilityGrade,
  RouteDetailResponse,
  RouteSummary,
  TransportMode,
} from "../types/api";
import {
  BottleneckClassBadge,
  ConfidenceDot,
  GradeBadge,
  ModeBadge,
  RoutePill,
} from "../components/Badges";
import { InfoPopover } from "../components/InfoPopover";
import { RouteMap } from "../components/RouteMap";

interface RoutesPageProps {
  cityId: string;
  mode: TransportMode | null;
  initialRoute: { routeId: string; directionId: number } | null;
  initialOperatorFilter: string | null;
  onClearOperatorFilter: () => void;
  onDataSource: (meta: DataSourceMeta) => void;
  onOpenBottleneck: (seg: BottleneckSegment) => void;
}

const HIST_COLORS: Record<string, string> = {
  bunched: "#DC2626",
  early: "#F59E0B",
  on_target: "#059669",
  late: "#F97316",
  gap: "#991B1B",
};

export function RoutesPage({
  cityId,
  mode,
  initialRoute,
  initialOperatorFilter,
  onClearOperatorFilter,
  onDataSource,
  onOpenBottleneck,
}: RoutesPageProps) {
  const [routes, setRoutes] = useState<RouteSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [search, setSearch] = useState("");
  const [grade, setGrade] = useState<ReliabilityGrade | null>(null);
  const [sortBy, setSortBy] = useState<string>("reliability_score");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");

  const [selected, setSelected] = useState<{ routeId: string; directionId: number } | null>(initialRoute);
  const [detail, setDetail] = useState<RouteDetailResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [highlightedStopId, setHighlightedStopId] = useState<string | null>(null);
  const prevCityIdRef = useRef(cityId);

  useEffect(() => {
    setSelected(initialRoute);
  }, [initialRoute]);

  useEffect(() => {
    if (prevCityIdRef.current !== cityId) {
      prevCityIdRef.current = cityId;
      setSelected(null);
      setDetail(null);
    }
  }, [cityId]);

  useEffect(() => {
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    api
      .getRoutes(
        cityId,
        {
          mode,
          grade,
          operator: initialOperatorFilter,
          search,
          sortBy,
          sortDir,
          limit: 200,
        },
        ctrl.signal,
      )
      .then((res) => {
        setRoutes(res.items);
        setTotal(res.total);
        onDataSource(res.data_source);
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err instanceof Error ? err.message : "Ошибка загрузки маршрутов");
      })
      .finally(() => setLoading(false));
    return () => ctrl.abort();
  }, [cityId, mode, grade, initialOperatorFilter, search, sortBy, sortDir, onDataSource]);

  useEffect(() => {
    if (!selected) {
      setDetail(null);
      return;
    }
    const ctrl = new AbortController();
    setDetailLoading(true);
    setHighlightedStopId(null);
    api
      .getRouteDetail(cityId, selected.routeId, selected.directionId, ctrl.signal)
      .then((res) => {
        setDetail(res);
        onDataSource(res.data_source);
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setDetail(null);
      })
      .finally(() => setDetailLoading(false));
    return () => ctrl.abort();
  }, [cityId, selected, onDataSource]);

  const toggleSort = (col: string, defaultDir: "asc" | "desc" = "desc") => {
    if (sortBy === col) {
      setSortDir((prev) => (prev === "asc" ? "desc" : "asc"));
    } else {
      setSortBy(col);
      setSortDir(defaultDir);
    }
  };

  // --- ROUTE DEEP-DIVE VIEW ---
  if (selected) {
    if (detailLoading || !detail) {
      return (
        <div className="space-y-4">
          <button
            type="button"
            onClick={() => setSelected(null)}
            className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600 hover:text-slate-900"
          >
            <ArrowLeft className="h-3.5 w-3.5" /> К таблице маршрутов
          </button>
          <div className="h-96 animate-pulse rounded-xl border border-slate-200 bg-white" />
        </div>
      );
    }

    const s = detail.summary;
    const slowestSegs = [...detail.segments]
      .sort((a, b) => b.severity_score - a.severity_score)
      .slice(0, 6);

    return (
      <div className="space-y-5">
        {/* Back + Direction switcher */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <button
            type="button"
            onClick={() => setSelected(null)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 shadow-2xs transition-colors hover:bg-slate-50"
          >
            <ArrowLeft className="h-3.5 w-3.5" /> Все маршруты
          </button>

          {detail.available_directions.length > 1 && (
            <div className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white p-1 text-xs">
              <RefreshCw className="ml-1.5 h-3.5 w-3.5 text-slate-400" />
              {detail.available_directions.map((dir) => (
                <button
                  key={dir}
                  type="button"
                  onClick={() => setSelected({ routeId: s.route_id, directionId: dir })}
                  className={`rounded-md px-2.5 py-1 font-medium transition-colors ${
                    dir === s.direction_id
                      ? "bg-slate-900 text-white"
                      : "text-slate-600 hover:bg-slate-100"
                  }`}
                >
                  {dir === 0 ? "Прямое направление (туда)" : "Обратное направление (обратно)"}
                </button>
              ))}
            </div>
          )}
        </div>

        {/* Route Passport Header Card */}
        <div className="rounded-xl border border-slate-200/90 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="min-w-0 space-y-1.5">
              <div className="flex flex-wrap items-center gap-2">
                <RoutePill shortName={s.route_short_name} mode={s.transport_mode} color={s.route_color} />
                <ModeBadge mode={s.transport_mode} />
                {s.is_circular && (
                  <span className="rounded-md border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[11px] font-medium text-indigo-700">
                    Кольцевой
                  </span>
                )}
                <span className="text-xs text-slate-400">ID: {s.route_id}</span>
              </div>
              <h2 className="text-base font-bold text-slate-900">{s.route_long_name}</h2>
              <p className="text-xs text-slate-500">
                Перевозчик: <span className="font-medium text-slate-700">{s.operator_name}</span> · Трасса{" "}
                <span className="font-mono-num font-medium text-slate-700">{fmtNum(s.track_length_km, 2)} км</span> ·{" "}
                <span className="font-mono-num font-medium text-slate-700">{s.stops_cnt}</span> остановок ·{" "}
                <span className="font-mono-num font-medium text-slate-700">{fmtInt(s.completed_trips_cnt)}</span> рейсов
              </p>
            </div>

            <div className="flex items-center gap-4">
              <div className="text-right">
                <div className="text-[11px] font-medium text-slate-400 uppercase">Индекс надёжности</div>
                <div className="mt-0.5 flex items-center justify-end gap-2">
                  <span className="font-mono-num text-3xl font-bold text-slate-900">
                    {s.reliability_score.toFixed(1)}
                  </span>
                  <GradeBadge grade={s.reliability_grade} />
                </div>
              </div>
            </div>
          </div>

          {/* Transparent 4-Component Score Breakdown */}
          <div className="mt-5 grid grid-cols-2 gap-3 border-t border-slate-100 pt-4 sm:grid-cols-4">
            {[
              { label: "Соблюдение (40%)", val: s.score_adherence_component, detail: `Факт: ${fmtNum(s.headway_adherence_pct, 1)}%` },
              { label: "Анти-пачки (25%)", val: s.score_bunching_component, detail: `Пачки: ${fmtNum(s.bunching_rate_pct, 1)}%` },
              { label: "Анти-разрывы (20%)", val: s.score_gap_component, detail: `Разрывы: ${fmtNum(s.gap_rate_pct, 1)}%` },
              { label: "Эффективность EWT (15%)", val: s.score_ewt_component, detail: `EWT: ${fmtSigned(s.ewt_min, 2, " мин")}` },
            ].map((comp) => (
              <div key={comp.label} className="rounded-lg bg-slate-50/80 p-2.5">
                <div className="flex items-center justify-between text-[11px]">
                  <span className="text-slate-500">{comp.label}</span>
                  <span className="font-mono-num font-semibold text-slate-800">{comp.val.toFixed(0)}</span>
                </div>
                <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
                  <div
                    className="h-full rounded-full bg-blue-600"
                    style={{ width: `${Math.min(100, comp.val)}%` }}
                  />
                </div>
                <div className="mt-1 text-[11px] text-slate-500">{comp.detail}</div>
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
                v: `${fmtNum(s.commercial_speed_kmh, 1)} км/ч`,
                help: "Коммерческая скорость от старта до финиша с учётом остановок и пробок.",
              },
              {
                k: "Время рейса (обычно / пик)",
                v: `${fmtNum(s.median_trip_duration_min, 1)} / ${fmtNum(s.p90_trip_duration_min, 1)} мин`,
                help: "Медианная (обычная, P50) и затяжная (90-й перцентиль, P90) длительность полного рейса.",
              },
              {
                k: "Покрытие расписанием",
                v: `${fmtNum(s.schedule_match_pct, 1)}%`,
                help: "Доля фактических интервалов, для которых найден точный плановый интервал в GTFS.",
              },
            ].map((m) => (
              <div key={m.k} className="rounded-lg border border-slate-100 px-3 py-2">
                <div className="flex items-center justify-between gap-1 text-[11px] text-slate-400">
                  <span className="truncate">{m.k}</span>
                  <InfoPopover title={m.k} description={m.help} />
                </div>
                <div className="font-mono-num mt-0.5 text-xs font-semibold text-slate-900">{m.v}</div>
              </div>
            ))}
          </div>
        </div>

        {/* Map + Headway Distribution */}
        <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
          <div className="rounded-xl border border-slate-200/90 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)] xl:col-span-2">
            <div className="mb-3 flex items-center justify-between">
              <div>
                <h3 className="text-sm font-semibold text-slate-900">
                  География трассы и скорости по перегонам
                </h3>
                <p className="text-xs text-slate-500">
                  Реальная геометрия GTFS · наведите на перегон или остановку для диагностики
                </p>
              </div>
            </div>
            <RouteMap
              trackCoords={detail.track_coords}
              stops={detail.stop_profile}
              segments={detail.segments}
              highlightedStopId={highlightedStopId}
              onSelectStop={setHighlightedStopId}
            />
          </div>

          <div className="flex flex-col justify-between rounded-xl border border-slate-200/90 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
            <div>
              <h3 className="text-sm font-semibold text-slate-900">Распределение интервалов</h3>
              <p className="mt-0.5 text-xs text-slate-500">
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
                      contentStyle={{ borderRadius: "10px", border: "1px solid #E2E8F0", fontSize: "12px" }}
                      formatter={(val: number, _name, item) => [
                        `${val.toFixed(1)}% (${fmtInt(item.payload.count)} набл.)`,
                        "Доля",
                      ]}
                    />
                    <Bar dataKey="share_pct" radius={[0, 4, 4, 0]} barSize={20} isAnimationActive={false}>
                      {detail.headway_distribution.map((entry) => (
                        <Cell key={entry.bucket} fill={HIST_COLORS[entry.status] ?? "#64748B"} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
            <p className="rounded-lg bg-slate-50 p-2.5 text-[11px] leading-relaxed text-slate-600">
              Пороги классификации:{" "}
              <span className="font-mono-num font-semibold">&lt;0.5×</span> — пачка,{" "}
              <span className="font-mono-num font-semibold">0.75–1.25×</span> — целевой коридор,{" "}
              <span className="font-mono-num font-semibold">&gt;1.5×</span> — разрыв.
            </p>
          </div>
        </div>

        {/* Signature 1D-Linearization Snowball Profile + Hourly Profile */}
        <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
          <div className="rounded-xl border border-slate-200/90 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
            <div className="mb-2 flex flex-wrap items-start justify-between gap-2">
              <div>
                <div className="flex items-center gap-1.5">
                  <h3 className="text-sm font-semibold text-slate-900">
                    Как сбивается график по ходу маршрута (от старта к финишу)
                  </h3>
                  <InfoPopover
                    align="left"
                    title="Эффект «снежного кома» на маршруте"
                    description="Ось X — доля пройденного пути от начальной остановки (0%) до конечной (100%). Если машина задерживается в начале, на следующих остановках скапливается больше пассажиров и сзади её догоняет следующая («паровозик»). Нажмите на точку, чтобы подсветить остановку на карте."
                  />
                </div>
                <p className="mt-0.5 text-xs text-slate-500">
                  Рост лишнего ожидания (EWT) и «паровозиков» вдоль трассы · клик подсветит остановку на карте
                </p>
              </div>
              <div className="flex items-center gap-3 text-[11px] text-slate-500">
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
                    contentStyle={{ borderRadius: "10px", border: "1px solid #E2E8F0", fontSize: "12px" }}
                    labelFormatter={(_v, payload) => {
                      const pt = payload?.[0]?.payload;
                      return pt ? `#${pt.stop_order} ${pt.stop_name} (${Math.round(pt.stop_pos * 100)}%)` : "";
                    }}
                    formatter={(value: number, name: string) =>
                      name === "ewt_min"
                        ? [`+${value.toFixed(2)} мин`, "EWT на остановке"]
                        : [`${value.toFixed(1)}%`, "Доля пачек"]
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

          <div className="rounded-xl border border-slate-200/90 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
            <div className="mb-2 flex flex-wrap items-start justify-between gap-2">
              <div>
                <h3 className="text-sm font-semibold text-slate-900">Почасовой профиль интервалов</h3>
                <p className="mt-0.5 text-xs text-slate-500">
                  Фактический и плановый интервал по наблюдаемым часам + лишнее ожидание (EWT)
                </p>
              </div>
              <div className="flex items-center gap-3 text-[11px] text-slate-500">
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
                <ComposedChart data={detail.hourly_profile} margin={{ top: 8, right: 12, left: -4, bottom: 0 }}>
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
                    contentStyle={{ borderRadius: "10px", border: "1px solid #E2E8F0", fontSize: "12px" }}
                    labelFormatter={(h) => `${String(h).padStart(2, "0")}:00 – ${String(h).padStart(2, "0")}:59`}
                    formatter={(val: number, name: string) => {
                      const map: Record<string, string> = {
                        avg_actual_headway_min: "Факт. интервал",
                        avg_scheduled_headway_min: "План. интервал",
                        ewt_min: "EWT",
                      };
                      return [`${val.toFixed(1)} мин`, map[name] ?? name];
                    }}
                  />
                  <Bar dataKey="ewt_min" fill="#F59E0B" opacity={0.75} barSize={10} radius={[3, 3, 0, 0]} name="ewt_min" isAnimationActive={false} />
                  <Line type="monotone" dataKey="avg_actual_headway_min" stroke="#1D4ED8" strokeWidth={2.2} dot={{ r: 3, fill: "#1D4ED8" }} name="avg_actual_headway_min" isAnimationActive={false} />
                  <Line type="monotone" dataKey="avg_scheduled_headway_min" stroke="#64748B" strokeWidth={1.6} strokeDasharray="4 4" dot={{ r: 2.5, fill: "#64748B" }} name="avg_scheduled_headway_min" isAnimationActive={false} />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
          </div>
        </div>

        {/* Slowest Segments of This Route */}
        <div className="rounded-xl border border-slate-200/90 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
          <h3 className="text-sm font-semibold text-slate-900">Самые медленные перегоны маршрута</h3>
          <p className="mt-0.5 text-xs text-slate-500">
            Нажмите на перегон, чтобы открыть его на общегородской карте заторов
          </p>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
                  <th className="py-2 pr-3">Перегон</th>
                  <th className="px-3 py-2 text-right">Дист.</th>
                  <th className="px-3 py-2 text-right">Скорость (обычн. / пик)</th>
                  <th className="px-3 py-2 text-right">Замедление (TTI)</th>
                  <th className="px-3 py-2 text-right">Разброс (BTI)</th>
                  <th className="px-3 py-2 text-right">Потеря времени</th>
                  <th className="pl-3 py-2">Статус</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {slowestSegs.map((seg) => (
                  <tr
                    key={`${seg.from_stop_id}:${seg.to_stop_id}`}
                    onClick={() => onOpenBottleneck(seg)}
                    className="cursor-pointer transition-colors hover:bg-slate-50"
                  >
                    <td className="py-2.5 pr-3 font-medium text-slate-900">
                      {seg.from_stop_name} → {seg.to_stop_name}
                    </td>
                    <td className="font-mono-num px-3 py-2.5 text-right text-slate-600">{seg.dist_m} м</td>
                    <td className="font-mono-num px-3 py-2.5 text-right font-semibold text-slate-900">
                      {seg.median_speed_kmh.toFixed(1)} / {seg.peak_median_speed_kmh?.toFixed(1) ?? "—"} км/ч
                    </td>
                    <td className="font-mono-num px-3 py-2.5 text-right text-slate-700">
                      {seg.travel_time_index.toFixed(2)}×
                    </td>
                    <td className="font-mono-num px-3 py-2.5 text-right text-slate-700">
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
      </div>
    );
  }

  // --- ROUTES SCORECARD TABLE VIEW ---
  return (
    <div className="space-y-4">
      {/* Search + Grade filters */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200/90 bg-white p-3.5 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="relative">
            <Search className="pointer-events-none absolute top-1/2 left-3 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Номер, название или перевозчик..."
              className="w-64 rounded-lg border border-slate-200 bg-slate-50/70 py-1.5 pr-3 pl-8 text-xs text-slate-800 placeholder:text-slate-400 focus:border-blue-500 focus:bg-white focus:outline-hidden"
            />
          </div>

          <div className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setGrade(null)}
              className={`rounded-md px-2 py-1 font-medium ${
                grade === null ? "bg-white text-slate-900 shadow-2xs" : "text-slate-500"
              }`}
            >
              Все классы
            </button>
            {(["A", "B", "C", "D", "F"] as ReliabilityGrade[]).map((g) => (
              <button
                key={g}
                type="button"
                onClick={() => setGrade(grade === g ? null : g)}
                className={`font-mono-num rounded-md px-2 py-1 font-semibold ${
                  grade === g ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-white"
                }`}
              >
                {g}
              </button>
            ))}
          </div>

          {initialOperatorFilter && (
            <span className="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1 text-xs font-medium text-blue-800">
              Перевозчик: {initialOperatorFilter}
              <button type="button" onClick={onClearOperatorFilter} aria-label="Сбросить фильтр перевозчика">
                <X className="h-3.5 w-3.5" />
              </button>
            </span>
          )}
        </div>

        <span className="text-xs text-slate-500">
          Найдено: <span className="font-mono-num font-semibold text-slate-800">{total}</span> направлений
        </span>
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-xs text-red-700">{error}</div>
      )}

      {/* Scorecard Table */}
      <div className="overflow-hidden rounded-xl border border-slate-200/90 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50/80 text-[10.5px] font-semibold tracking-wide text-slate-500 uppercase">
                <th className="py-3 pr-2 pl-3 whitespace-nowrap">
                  <button type="button" onClick={() => toggleSort("route_short_name", "asc")} className="inline-flex items-center gap-1 uppercase hover:text-slate-900">
                    Маршрут <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="px-1.5 py-3 whitespace-nowrap">Перевозчик</th>
                <th className="px-1.5 py-3 text-right whitespace-nowrap">
                  <button type="button" onClick={() => toggleSort("reliability_score", "asc")} className="inline-flex items-center gap-1 uppercase hover:text-slate-900">
                    Надёжн. <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="px-1.5 py-3 text-right whitespace-nowrap">
                  <button type="button" onClick={() => toggleSort("ewt_min", "desc")} className="inline-flex items-center gap-1 uppercase hover:text-slate-900" title="Excess Wait Time — лишнее время ожидания сверх расписания">
                    Лишн. ож. <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="px-1.5 py-3 text-right whitespace-nowrap">
                  <button type="button" onClick={() => toggleSort("headway_adherence_pct", "asc")} className="inline-flex items-center gap-1 uppercase hover:text-slate-900" title="Доля прибытий в допуске ±25% (или ±90 сек)">
                    В графике <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="px-1.5 py-3 text-right whitespace-nowrap">
                  <button type="button" onClick={() => toggleSort("bunching_rate_pct", "desc")} className="inline-flex items-center gap-1 uppercase hover:text-slate-900" title="Доля «паровозиков» (<0.5×) и разрывов (>1.5×)">
                    Пачки / Разр. <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="px-1.5 py-3 text-right whitespace-nowrap">Интервал (мин)</th>
                <th className="px-1.5 py-3 text-right whitespace-nowrap">
                  <button type="button" onClick={() => toggleSort("commercial_speed_kmh", "asc")} className="inline-flex items-center gap-1 uppercase hover:text-slate-900">
                    Скорость <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="py-3 pr-3 pl-1.5 text-right whitespace-nowrap">Рейсы</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading && routes.length === 0 ? (
                <tr>
                  <td colSpan={9} className="py-10 text-center text-slate-400">
                    Загрузка паспортов маршрутов...
                  </td>
                </tr>
              ) : routes.length === 0 ? (
                <tr>
                  <td colSpan={9} className="py-10 text-center text-slate-400">
                    По заданным фильтрам маршруты не найдены.
                  </td>
                </tr>
              ) : (
                routes.map((r) => (
                  <tr
                    key={`${r.route_id}:${r.direction_id}`}
                    onClick={() => setSelected({ routeId: r.route_id, directionId: r.direction_id })}
                    className="group cursor-pointer transition-colors hover:bg-blue-50/40"
                  >
                    <td className="py-2.5 pr-2 pl-3">
                      <div className="flex items-center gap-2">
                        <RoutePill shortName={r.route_short_name} mode={r.transport_mode} color={r.route_color} />
                        <div className="min-w-0 max-w-[162px]">
                          <div className="truncate font-semibold text-slate-900 group-hover:text-blue-700" title={r.route_long_name}>
                            {r.route_long_name}
                          </div>
                          <div className="mt-0.5 flex items-center gap-1.5 text-[11px] text-slate-400">
                            <span>{fmtDirectionLabel(r.direction_id)}</span>
                            <span>·</span>
                            <span>{fmtNum(r.track_length_km, 1)} км</span>
                            <span>·</span>
                            <span>{r.stops_cnt} ост.</span>
                            <ConfidenceDot level={r.confidence_level} />
                          </div>
                        </div>
                      </div>
                    </td>
                    <td className="max-w-[116px] truncate px-1.5 py-2.5 text-slate-600" title={r.operator_name}>
                      {r.operator_name}
                    </td>
                    <td className="px-1.5 py-2.5 text-right whitespace-nowrap">
                      <GradeBadge grade={r.reliability_grade} score={r.reliability_score} />
                    </td>
                    <td className="font-mono-num px-1.5 py-2.5 text-right font-semibold whitespace-nowrap text-slate-800">
                      <span className={(r.ewt_min ?? 0) >= 2.0 ? "text-red-700" : (r.ewt_min ?? 0) >= 1.2 ? "text-amber-700" : "text-emerald-700"}>
                        {fmtSigned(r.ewt_min, 2, " мин")}
                      </span>
                    </td>
                    <td className="font-mono-num px-1.5 py-2.5 text-right whitespace-nowrap text-slate-700">
                      {fmtNum(r.headway_adherence_pct, 1)}%
                    </td>
                    <td className="font-mono-num px-1.5 py-2.5 text-right whitespace-nowrap text-slate-600">
                      <span className="text-red-700">{fmtNum(r.bunching_rate_pct, 1)}%</span>
                      <span className="mx-0.5 text-slate-300">/</span>
                      <span className="text-amber-700">{fmtNum(r.gap_rate_pct, 1)}%</span>
                    </td>
                    <td className="font-mono-num px-1.5 py-2.5 text-right whitespace-nowrap text-slate-600" title="Фактический / плановый интервал (мин)">
                      {fmtNum(r.avg_actual_headway_min, 1)} / {fmtNum(r.avg_scheduled_headway_min, 1)}
                    </td>
                    <td className="font-mono-num px-1.5 py-2.5 text-right whitespace-nowrap text-slate-700">
                      {fmtNum(r.commercial_speed_kmh, 1)} км/ч
                    </td>
                    <td className="font-mono-num py-2.5 pr-3 pl-1.5 text-right whitespace-nowrap text-slate-600">
                      <div className="inline-flex items-center gap-1">
                        <span>{fmtInt(r.completed_trips_cnt)}</span>
                        <ChevronRight className="h-3.5 w-3.5 text-slate-300 group-hover:text-blue-600" />
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
