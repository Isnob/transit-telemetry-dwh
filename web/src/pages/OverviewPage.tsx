import { useEffect, useState } from "react";
import {
  Area,
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AlertTriangle, ArrowRight, TrendingUp } from "lucide-react";
import { api } from "../lib/api";
import { fmtInt, fmtNum, fmtShortDate, fmtSigned, getModeMeta } from "../lib/format";
import type {
  BottleneckSegment,
  DataSourceMeta,
  DayType,
  OverviewResponse,
  RouteSummary,
  TransportMode,
} from "../types/api";
import { BottleneckClassBadge, GradeBadge, ModeBadge, RoutePill } from "../components/Badges";
import { KpiCard } from "../components/KpiCard";

interface OverviewPageProps {
  cityId: string;
  mode: TransportMode | null;
  dayType: DayType | null;
  onDataSource: (meta: DataSourceMeta) => void;
  onOpenRoute: (routeId: string, directionId: number) => void;
  onOpenBottleneck: (seg: BottleneckSegment) => void;
}

export function OverviewPage({
  cityId,
  mode,
  dayType,
  onDataSource,
  onOpenRoute,
  onOpenBottleneck,
}: OverviewPageProps) {
  const [data, setData] = useState<OverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [pulseView, setPulseView] = useState<"wait" | "anomalies">("wait");
  const [routeTab, setRouteTab] = useState<"worst" | "best">("worst");

  useEffect(() => {
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    api
      .getOverview(cityId, { mode, dayType }, ctrl.signal)
      .then((res) => {
        setData(res);
        onDataSource(res.data_source);
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err instanceof Error ? err.message : "Не удалось загрузить обзор сети");
      })
      .finally(() => setLoading(false));
    return () => ctrl.abort();
  }, [cityId, mode, dayType, onDataSource]);

  if (loading && !data) {
    return (
      <div className="space-y-5">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
          {Array.from({ length: 5 }).map((_, i) => (
            <div key={i} className="h-32 animate-pulse rounded-xl border border-slate-200 bg-white" />
          ))}
        </div>
        <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
          <div className="h-80 animate-pulse rounded-xl border border-slate-200 bg-white xl:col-span-2" />
          <div className="h-80 animate-pulse rounded-xl border border-slate-200 bg-white" />
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-xl border border-red-200 bg-red-50 p-5 text-sm text-red-800">
        Ошибка загрузки аналитики: {error}
      </div>
    );
  }

  if (!data) return null;

  const { kpis } = data;
  const watchlistRoutes: RouteSummary[] = routeTab === "worst" ? data.worst_routes : data.best_routes;

  const scoreAccent =
    kpis.reliability_score >= 80
      ? "emerald"
      : kpis.reliability_score >= 68
        ? "blue"
        : kpis.reliability_score >= 58
          ? "amber"
          : "red";
  const ewtAccent = kpis.ewt_min <= 0.9 ? "emerald" : kpis.ewt_min <= 1.6 ? "amber" : "red";

  return (
    <div className="space-y-5">
      {/* KPI Strip */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
        <KpiCard
          label="Индекс надёжности"
          value={fmtNum(kpis.reliability_score, 1)}
          unit="/ 100"
          accent={scoreAccent}
          badge={<GradeBadge grade={kpis.reliability_grade} />}
          subtitle={`${fmtInt(kpis.observed_routes_cnt)} маршрутов · ${fmtInt(kpis.valid_headways_cnt)} интервалов`}
          formulaHint="40% Соблюдение интервала + 25% Анти-пачки + 20% Анти-разрывы + 15% Эффективность EWT"
        />
        <KpiCard
          label="Избыточное ожидание (EWT)"
          value={fmtSigned(kpis.ewt_min, 2)}
          unit="мин"
          accent={ewtAccent}
          subtitle={`Факт AWT ${fmtNum(kpis.awt_min, 2)} мин vs План SWT ${fmtNum(kpis.swt_min, 2)} мин`}
          formulaHint="EWT = AWT - SWT, где AWT = Σh² / (2Σh) по теории восстановления (стратифицировано по маршрутам и часам)"
        />
        <KpiCard
          label="Соблюдение интервала"
          value={`${fmtNum(kpis.headway_adherence_pct, 1)}%`}
          accent={kpis.headway_adherence_pct >= 80 ? "emerald" : kpis.headway_adherence_pct >= 70 ? "amber" : "red"}
          subtitle="Допуск ±25% от планового интервала (но не менее ±90с)"
          formulaHint="Доля прибытий с |actual - scheduled| <= max(90с, 0.25 * scheduled)"
        />
        <KpiCard
          label="Паровозики и разрывы"
          value={`${fmtNum(kpis.bunching_rate_pct, 1)}%`}
          unit={`· ${fmtNum(kpis.gap_rate_pct, 1)}%`}
          accent={kpis.bunching_rate_pct + kpis.gap_rate_pct > 20 ? "red" : "amber"}
          subtitle={`Пачки (<0.5× плана): ${fmtNum(kpis.bunching_rate_pct, 1)}% · Разрывы (>1.5×): ${fmtNum(kpis.gap_rate_pct, 1)}%`}
          formulaHint="Bunching: интервал < 50% от планового. Gap: интервал > 150% от планового (без ночных перерывов)."
        />
        <KpiCard
          label="Коммерческая скорость"
          value={fmtNum(kpis.commercial_speed_kmh, 1)}
          unit="км/ч"
          accent="blue"
          subtitle={`${fmtInt(kpis.completed_trips_cnt)} полных рейсов · ~${fmtInt(kpis.active_vehicles_cnt)} ТС`}
          formulaHint="Длина трека маршрута (от конечной до конечной) / медианная длительность завершённого рейса"
        />
      </div>

      {/* Main Charts Row */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
        {/* 24-Hour Network Pulse */}
        <div className="rounded-xl border border-slate-200/90 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.03)] xl:col-span-2">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-slate-900">
                Суточный пульс сети (05:00–23:00)
              </h2>
              <p className="mt-0.5 text-xs text-slate-500">
                {pulseView === "wait"
                  ? "Сравнение фактического (AWT) и планового (SWT) ожидания пассажиров: зазор между кривыми — избыточное ожидание EWT"
                  : "Доля «паровозиков» (bunching) и разрывов (gaps) по часам суток — пиковые волны нестабильности"}
              </p>
            </div>
            <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setPulseView("wait")}
                className={`rounded-md px-2.5 py-1 font-medium transition-colors ${
                  pulseView === "wait" ? "bg-white text-slate-900 shadow-2xs" : "text-slate-500 hover:text-slate-800"
                }`}
              >
                Ожидание (AWT/SWT)
              </button>
              <button
                type="button"
                onClick={() => setPulseView("anomalies")}
                className={`rounded-md px-2.5 py-1 font-medium transition-colors ${
                  pulseView === "anomalies" ? "bg-white text-slate-900 shadow-2xs" : "text-slate-500 hover:text-slate-800"
                }`}
              >
                Пачки и разрывы (%)
              </button>
            </div>
          </div>

          <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
            {pulseView === "wait" ? (
              <div className="flex flex-wrap items-center gap-4">
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 rounded-full bg-blue-600" /> Факт. ожидание (AWT)
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-0.5 w-4 border-t-2 border-dashed border-slate-500" /> План (SWT)
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 rounded-xs bg-amber-500/80" /> Избыточное (EWT)
                </span>
              </div>
            ) : (
              <div className="flex flex-wrap items-center gap-4">
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 rounded-xs bg-red-600" /> Паровозики (%)
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 rounded-xs bg-amber-500" /> Разрывы (%)
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-0.5 w-4 bg-emerald-600" /> Соблюдение (%)
                </span>
              </div>
            )}
          </div>

          <div className="h-[265px] w-full">
            <ResponsiveContainer width="100%" height="100%">
              {pulseView === "wait" ? (
                <ComposedChart data={data.hourly_pulse} margin={{ top: 8, right: 12, left: -6, bottom: 0 }}>
                  <defs>
                    <linearGradient id="awtGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#2563EB" stopOpacity={0.22} />
                      <stop offset="95%" stopColor="#2563EB" stopOpacity={0.02} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                  <XAxis
                    dataKey="local_hour"
                    ticks={[6, 8, 10, 12, 14, 16, 18, 20, 22]}
                    tickFormatter={(h: number) => `${String(h).padStart(2, "0")}:00`}
                    tick={{ fontSize: 11, fill: "#64748B" }}
                    axisLine={{ stroke: "#CBD5E1" }}
                    tickLine={false}
                  />
                  <YAxis
                    tick={{ fontSize: 11, fill: "#64748B" }}
                    axisLine={false}
                    tickLine={false}
                    unit=" мин"
                    width={52}
                  />
                  <Tooltip
                    contentStyle={{
                      borderRadius: "10px",
                      border: "1px solid #E2E8F0",
                      boxShadow: "0 8px 20px rgba(15,23,42,0.1)",
                      fontSize: "12px",
                    }}
                    labelFormatter={(h) => `Час: ${String(h).padStart(2, "0")}:00 – ${String(h).padStart(2, "0")}:59`}
                    formatter={(value: number, name: string) => {
                      const labels: Record<string, string> = {
                        awt_min: "Факт. ожидание (AWT)",
                        swt_min: "План. ожидание (SWT)",
                        ewt_min: "Избыточное (EWT)",
                      };
                      return [`${value.toFixed(2)} мин`, labels[name] ?? name];
                    }}
                  />
                  <Area
                    type="monotone"
                    dataKey="awt_min"
                    stroke="#2563EB"
                    strokeWidth={2.2}
                    fill="url(#awtGrad)"
                    name="awt_min"
                    isAnimationActive={false}
                  />
                  <Line
                    type="monotone"
                    dataKey="swt_min"
                    stroke="#64748B"
                    strokeWidth={1.8}
                    strokeDasharray="5 4"
                    dot={false}
                    name="swt_min"
                    isAnimationActive={false}
                  />
                  <Bar
                    dataKey="ewt_min"
                    fill="#F59E0B"
                    opacity={0.78}
                    radius={[3, 3, 0, 0]}
                    barSize={10}
                    name="ewt_min"
                    isAnimationActive={false}
                  />
                </ComposedChart>
              ) : (
                <ComposedChart data={data.hourly_pulse} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                  <XAxis
                    dataKey="local_hour"
                    ticks={[6, 8, 10, 12, 14, 16, 18, 20, 22]}
                    tickFormatter={(h: number) => `${String(h).padStart(2, "0")}:00`}
                    tick={{ fontSize: 11, fill: "#64748B" }}
                    axisLine={{ stroke: "#CBD5E1" }}
                    tickLine={false}
                  />
                  <YAxis tick={{ fontSize: 11, fill: "#64748B" }} axisLine={false} tickLine={false} unit="%" />
                  <Tooltip
                    contentStyle={{
                      borderRadius: "10px",
                      border: "1px solid #E2E8F0",
                      boxShadow: "0 8px 20px rgba(15,23,42,0.1)",
                      fontSize: "12px",
                    }}
                    labelFormatter={(h) => `Час: ${String(h).padStart(2, "0")}:00 – ${String(h).padStart(2, "0")}:59`}
                    formatter={(value: number, name: string) => {
                      const labels: Record<string, string> = {
                        bunching_rate_pct: "Паровозики (Bunching)",
                        gap_rate_pct: "Разрывы (Gaps)",
                        headway_adherence_pct: "В норме (Adherence)",
                      };
                      return [`${value.toFixed(1)}%`, labels[name] ?? name];
                    }}
                  />
                  <Bar dataKey="bunching_rate_pct" stackId="a" fill="#DC2626" barSize={14} name="bunching_rate_pct" isAnimationActive={false} />
                  <Bar dataKey="gap_rate_pct" stackId="a" fill="#F59E0B" radius={[4, 4, 0, 0]} barSize={14} name="gap_rate_pct" isAnimationActive={false} />
                  <Line
                    type="monotone"
                    dataKey="headway_adherence_pct"
                    stroke="#059669"
                    strokeWidth={2}
                    dot={false}
                    name="headway_adherence_pct"
                    isAnimationActive={false}
                  />
                </ComposedChart>
              )}
            </ResponsiveContainer>
          </div>
        </div>

        {/* Mode Comparison Matrix */}
        <div className="flex flex-col justify-between rounded-xl border border-slate-200/90 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">Срез по видам транспорта</h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Обособленные рельсовые линии vs смешанный уличный поток
            </p>

            <div className="mt-4 space-y-3">
              {data.mode_comparison.map((m) => {
                const meta = getModeMeta(m.transport_mode);
                return (
                  <div
                    key={m.transport_mode}
                    className="rounded-lg border border-slate-100 bg-slate-50/70 p-3 transition-colors hover:border-slate-200 hover:bg-white"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <ModeBadge mode={m.transport_mode} />
                      <span className="font-mono-num text-sm font-bold text-slate-900">
                        {fmtNum(m.reliability_score, 1)}{" "}
                        <span className="text-xs font-normal text-slate-400">/ 100</span>
                      </span>
                    </div>
                    <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-200/80">
                      <div
                        className="h-full rounded-full transition-all"
                        style={{
                          width: `${Math.min(100, m.reliability_score)}%`,
                          backgroundColor: meta.color,
                        }}
                      />
                    </div>
                    <div className="mt-2.5 grid grid-cols-3 gap-2 text-[11px]">
                      <div>
                        <span className="block text-slate-400">EWT</span>
                        <span className="font-mono-num font-semibold text-slate-800">
                          {fmtSigned(m.ewt_min, 2, " мин")}
                        </span>
                      </div>
                      <div>
                        <span className="block text-slate-400">Скорость</span>
                        <span className="font-mono-num font-semibold text-slate-800">
                          {fmtNum(m.commercial_speed_kmh, 1)} км/ч
                        </span>
                      </div>
                      <div>
                        <span className="block text-slate-400">Пачки</span>
                        <span className="font-mono-num font-semibold text-slate-800">
                          {fmtNum(m.bunching_rate_pct, 1)}%
                        </span>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="mt-4 rounded-lg border border-blue-100 bg-blue-50/60 px-3 py-2 text-[11px] leading-relaxed text-blue-900">
            <span className="font-semibold">Аналитический вывод:</span> рельсовый транспорт на
            обособленном полотне стабильно показывает меньший EWT и меньше «паровозиков» за счёт
            изоляции от пробок.
          </div>
        </div>
      </div>

      {/* 14-Day Trend */}
      <div className="rounded-xl border border-slate-200/90 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <TrendingUp className="h-4 w-4 text-blue-600" />
            <h2 className="text-sm font-semibold text-slate-900">Динамика за 14 дней</h2>
          </div>
          <div className="flex flex-wrap items-center gap-4 text-[11px] text-slate-500">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-blue-700" /> Индекс надёжности (0–100)
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-xs bg-amber-500/60" /> Избыточное ожидание EWT (мин)
            </span>
          </div>
        </div>

        <div className="h-[210px] w-full">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={data.daily_trend} margin={{ top: 6, right: 14, left: -12, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
              <XAxis
                dataKey="service_date"
                tickFormatter={fmtShortDate}
                tick={{ fontSize: 11, fill: "#64748B" }}
                axisLine={{ stroke: "#CBD5E1" }}
                tickLine={false}
              />
              <YAxis
                yAxisId="left"
                domain={[40, 100]}
                ticks={[40, 55, 70, 85, 100]}
                tick={{ fontSize: 11, fill: "#64748B" }}
                axisLine={false}
                tickLine={false}
              />
              <YAxis
                yAxisId="right"
                orientation="right"
                domain={[0, "auto"]}
                tick={{ fontSize: 11, fill: "#64748B" }}
                axisLine={false}
                tickLine={false}
                unit=" мин"
                width={54}
              />
              <Tooltip
                contentStyle={{
                  borderRadius: "10px",
                  border: "1px solid #E2E8F0",
                  boxShadow: "0 8px 20px rgba(15,23,42,0.1)",
                  fontSize: "12px",
                }}
                formatter={(value: number, name: string) => {
                  if (name === "reliability_score") return [`${value.toFixed(1)} / 100`, "Индекс надёжности"];
                  if (name === "ewt_min") return [`+${value.toFixed(2)} мин`, "EWT (избыт. ожидание)"];
                  return [value, name];
                }}
              />
              <Bar yAxisId="right" dataKey="ewt_min" fill="#F59E0B" opacity={0.48} barSize={16} radius={[3, 3, 0, 0]} isAnimationActive={false} />
              <Line
                yAxisId="left"
                type="monotone"
                dataKey="reliability_score"
                stroke="#1D4ED8"
                strokeWidth={2.4}
                dot={{ r: 3, fill: "#1D4ED8", strokeWidth: 0 }}
                activeDot={{ r: 5 }}
                isAnimationActive={false}
              />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* Actionable Watchlists */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
        {/* Routes Watchlist */}
        <div className="rounded-xl border border-slate-200/90 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
          <div className="mb-4 flex items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-slate-900">Рейтинг маршрутов</h2>
              <p className="text-xs text-slate-500">Нажмите на маршрут для 1D-профиля и карты</p>
            </div>
            <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setRouteTab("worst")}
                className={`rounded-md px-2.5 py-1 font-medium ${
                  routeTab === "worst" ? "bg-white text-red-700 shadow-2xs" : "text-slate-500"
                }`}
              >
                Проблемные
              </button>
              <button
                type="button"
                onClick={() => setRouteTab("best")}
                className={`rounded-md px-2.5 py-1 font-medium ${
                  routeTab === "best" ? "bg-white text-emerald-700 shadow-2xs" : "text-slate-500"
                }`}
              >
                Лидеры
              </button>
            </div>
          </div>

          <div className="divide-y divide-slate-100">
            {watchlistRoutes.map((r) => (
              <button
                key={`${r.route_id}:${r.direction_id}`}
                type="button"
                onClick={() => onOpenRoute(r.route_id, r.direction_id)}
                className="group flex w-full items-center justify-between gap-3 py-2.5 text-left transition-colors hover:bg-slate-50/90"
              >
                <div className="flex min-w-0 items-center gap-2.5">
                  <RoutePill shortName={r.route_short_name} mode={r.transport_mode} color={r.route_color} />
                  <div className="min-w-0">
                    <div className="truncate text-xs font-semibold text-slate-900 group-hover:text-blue-700">
                      {r.route_long_name}
                    </div>
                    <div className="mt-0.5 truncate text-[11px] text-slate-500">
                      {r.operator_name} · EWT {fmtSigned(r.ewt_min, 2, " мин")} · пачки {fmtNum(r.bunching_rate_pct, 1)}%
                    </div>
                  </div>
                </div>
                <div className="flex flex-shrink-0 items-center gap-2">
                  <GradeBadge grade={r.reliability_grade} score={r.reliability_score} />
                  <ArrowRight className="h-3.5 w-3.5 text-slate-300 transition-transform group-hover:translate-x-0.5 group-hover:text-blue-600" />
                </div>
              </button>
            ))}
          </div>
        </div>

        {/* Severe Bottlenecks Watchlist */}
        <div className="rounded-xl border border-slate-200/90 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
          <div className="mb-4 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 text-red-600" />
              <div>
                <h2 className="text-sm font-semibold text-slate-900">Критические перегоны</h2>
                <p className="text-xs text-slate-500">Нажмите для перехода к узлу на карте заторов</p>
              </div>
            </div>
          </div>

          <div className="divide-y divide-slate-100">
            {data.top_bottlenecks.map((b) => (
              <button
                key={`${b.route_id}:${b.direction_id}:${b.from_stop_id}:${b.to_stop_id}`}
                type="button"
                onClick={() => onOpenBottleneck(b)}
                className="group flex w-full items-center justify-between gap-3 py-2.5 text-left transition-colors hover:bg-slate-50/90"
              >
                <div className="flex min-w-0 items-center gap-2.5">
                  <RoutePill shortName={b.route_short_name} mode={b.transport_mode} />
                  <div className="min-w-0">
                    <div className="truncate text-xs font-semibold text-slate-900 group-hover:text-blue-700">
                      {b.from_stop_name} → {b.to_stop_name}
                    </div>
                    <div className="mt-0.5 flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
                      <span className="font-mono-num font-semibold text-red-700">
                        {b.median_speed_kmh.toFixed(1)} км/ч
                      </span>
                      <span>· TTI {b.travel_time_index.toFixed(2)}×</span>
                      <span>· BTI {b.buffer_time_index.toFixed(2)}</span>
                      <span>· +{Math.round(b.delay_sec_per_trip)}с/рейс</span>
                    </div>
                  </div>
                </div>
                <div className="flex flex-shrink-0 items-center gap-2">
                  <BottleneckClassBadge cls={b.bottleneck_class} />
                  <ArrowRight className="h-3.5 w-3.5 text-slate-300 transition-transform group-hover:translate-x-0.5 group-hover:text-blue-600" />
                </div>
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
