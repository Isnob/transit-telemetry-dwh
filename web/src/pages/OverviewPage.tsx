import { useEffect, useState } from "react";
import {
  Area,
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AlertTriangle, ArrowRight, Info, TrendingUp } from "lucide-react";
import { api } from "../lib/api";
import {
  fmtDurationSec,
  fmtInt,
  fmtNum,
  fmtShortDate,
  fmtSigned,
  getModeMeta,
  pluralRu,
} from "../lib/format";
import type {
  BottleneckSegment,
  DataSourceMeta,
  DayType,
  OverviewResponse,
  RouteSummary,
  TransportMode,
} from "../types/api";
import { BottleneckClassBadge, GradeBadge, ModeBadge, RoutePill } from "../components/Badges";
import { InfoPopover } from "../components/InfoPopover";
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
  const hasObservations = kpis.valid_headways_cnt > 0;
  const anomalyTotalPct = kpis.bunching_rate_pct + kpis.gap_rate_pct;
  const watchlistRoutes: RouteSummary[] = routeTab === "worst" ? data.worst_routes : data.best_routes;

  const scoreAccent = !hasObservations
    ? "default"
    : kpis.reliability_score >= 80
      ? "emerald"
      : kpis.reliability_score >= 68
        ? "blue"
        : kpis.reliability_score >= 58
          ? "amber"
          : "red";
  const ewtAccent = !hasObservations
    ? "default"
    : kpis.ewt_min <= 0.9
      ? "emerald"
      : kpis.ewt_min <= 1.8
        ? "amber"
        : "red";

  const observedHours = data.hourly_pulse.map((h) => h.local_hour);
  const hourRangeLabel =
    observedHours.length === 0
      ? "нет данных"
      : observedHours.length === 1
        ? `${String(observedHours[0]).padStart(2, "0")}:00`
        : `${String(observedHours[0]).padStart(2, "0")}:00–${String(observedHours[observedHours.length - 1]).padStart(2, "0")}:59`;

  const daysCount = data.daily_trend.length;

  return (
    <div className="space-y-5">
      {!hasObservations && (
        <div className="flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50/80 p-4 text-xs text-amber-900">
          <Info className="mt-0.5 h-4 w-4 flex-shrink-0 text-amber-600" />
          <div>
            <span className="font-semibold">За выбранное сочетание фильтров пока нет наблюдений.</span>{" "}
            Сборщик телеметрии работает в реальном времени — переключите фильтр дней на «Все дни» или выберите другой вид транспорта.
          </div>
        </div>
      )}

      {/* KPI Strip */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
        <KpiCard
          label="Индекс надёжности"
          value={hasObservations ? fmtNum(kpis.reliability_score, 1) : "—"}
          unit={hasObservations ? "/ 100" : undefined}
          accent={scoreAccent}
          badge={<GradeBadge grade={kpis.reliability_grade} />}
          subtitle={`${fmtInt(kpis.observed_routes_cnt)} ${pluralRu(kpis.observed_routes_cnt, "маршрут", "маршрута", "маршрутов")} · ${fmtInt(kpis.valid_headways_cnt)} интервалов`}
          help={{
            description:
              "Сводная оценка стабильности работы сети по шкале от 0 до 100. Учитывает точность интервалов, долю «паровозиков», разрывы и лишнее ожидание пассажиров.",
            formula: "0.40·По графику + 0.25·Анти-пачки + 0.20·Анти-разрывы + 0.15·EWT",
            benchmark: "A ≥ 85 (отлично), B ≥ 72 (хорошо), C ≥ 58 (удовлетв.), D/F < 58",
          }}
        />
        <KpiCard
          label="Лишнее ожидание (EWT)"
          value={hasObservations ? fmtSigned(kpis.ewt_min, 2) : "—"}
          unit={hasObservations ? "мин" : undefined}
          accent={ewtAccent}
          subtitle={
            hasObservations
              ? `Факт ${fmtNum(kpis.awt_min, 2)} мин vs по графику ${fmtNum(kpis.swt_min, 2)} мин`
              : "Нет совпадений с расписанием"
          }
          help={{
            description:
              "Excess Wait Time — сколько лишних минут в среднем стоит пассажир на остановке сверх планового расписания из-за неравномерного движения. Значение ≤ 0 означает, что транспорт ходит не реже плана.",
            formula: "EWT = AWT − SWT, где AWT = Σh² / (2·Σh) по теории восстановления",
            benchmark: "≤ 0.8 мин — отличный сервис (стандарт TfL), > 2.0 мин — серьёзный сбой",
          }}
        />
        <KpiCard
          label="Прибытие по графику"
          value={hasObservations ? `${fmtNum(kpis.headway_adherence_pct, 1)}%` : "—"}
          accent={
            !hasObservations
              ? "default"
              : kpis.headway_adherence_pct >= 80
                ? "emerald"
                : kpis.headway_adherence_pct >= 65
                  ? "amber"
                  : "red"
          }
          subtitle="В коридоре ±25% от планового интервала (не строже ±90 сек)"
          help={{
            description:
              "Доля прибытий на остановки, когда фактический интервал между машинами уложился в допустимое отклонение от расписания.",
            formula: "|факт − план| ≤ max(90 сек, 0.25 × план)",
            benchmark: "Типовой целевой порог брутто-контрактов (SLA): 80–85%",
          }}
        />
        <KpiCard
          label="Сбойные интервалы"
          value={hasObservations ? `${fmtNum(anomalyTotalPct, 1)}%` : "—"}
          accent={
            !hasObservations
              ? "default"
              : anomalyTotalPct <= 10
                ? "emerald"
                : anomalyTotalPct <= 22
                  ? "amber"
                  : "red"
          }
          subtitle={`Пачки (<0.5×): ${fmtNum(kpis.bunching_rate_pct, 1)}% · Разрывы (>1.5×): ${fmtNum(kpis.gap_rate_pct, 1)}%`}
          help={{
            description:
              "Суммарная доля грубых нарушений ритма движения: «паровозики» (машины идут вплотную друг за другом) и разрывы (слишком долгая пауза между рейсами). Ночные перерывы исключены.",
            formula: "Пачка: факт < 0.5× плана; Разрыв: факт > 1.5× плана",
            benchmark: "< 10% — ритмичная работа, > 25% — системная рассинхронизация",
          }}
        />
        <KpiCard
          label="Средняя скорость"
          value={kpis.completed_trips_cnt > 0 ? fmtNum(kpis.commercial_speed_kmh, 1) : "—"}
          unit={kpis.completed_trips_cnt > 0 ? "км/ч" : undefined}
          accent="blue"
          subtitle={`${fmtInt(kpis.completed_trips_cnt)} полных рейсов · ${fmtInt(kpis.active_vehicles_cnt)} уник. ТС`}
          help={{
            description:
              "Коммерческая (эксплуатационная) скорость от конечной до конечной с учётом всех остановок, светофоров и дорожных заторов.",
            formula: "Длина трассы маршрута / медианная длительность рейса",
            benchmark: "16–22 км/ч — норма для города; < 14 км/ч — сильное влияние пробок",
          }}
        />
      </div>

      {/* Main Charts Row */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
        {/* Hourly Network Dynamics */}
        <div className="rounded-xl border border-slate-200/90 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.03)] xl:col-span-2">
          <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
            <div>
              <div className="flex items-center gap-1.5">
                <h2 className="text-sm font-semibold text-slate-900">
                  Почасовая динамика сети ({hourRangeLabel})
                </h2>
                <InfoPopover
                  align="left"
                  title="Как читать почасовой график"
                  description="Показывает реальные часы, по которым в хранилище накоплены телеметрические данные. Чем меньше зазор между синей линией (факт) и пунктиром (расписание), тем точнее ходит транспорт."
                  formula="Зазор = Факт. ожидание (AWT) − Плановое ожидание (SWT) = EWT"
                />
              </div>
              <p className="mt-0.5 text-xs text-slate-500">
                {pulseView === "wait"
                  ? "Среднее время ожидания на остановке по часам суток: факт против планового расписания"
                  : "Доля «паровозиков» и разрывов по часам суток вместе с процентом рейсов по графику"}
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
                Время ожидания
              </button>
              <button
                type="button"
                onClick={() => setPulseView("anomalies")}
                className={`rounded-md px-2.5 py-1 font-medium transition-colors ${
                  pulseView === "anomalies" ? "bg-white text-slate-900 shadow-2xs" : "text-slate-500 hover:text-slate-800"
                }`}
              >
                Сбои графика (%)
              </button>
            </div>
          </div>

          <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
            {pulseView === "wait" ? (
              <div className="flex flex-wrap items-center gap-4">
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 rounded-full bg-blue-600" /> Фактическое ожидание
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-0.5 w-4 border-t-2 border-dashed border-slate-500" /> По расписанию
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 rounded-xs bg-amber-500/80" /> Лишнее ожидание (EWT)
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
                  <span className="h-0.5 w-4 bg-emerald-600" /> По графику (%)
                </span>
              </div>
            )}
            <span className="text-[11px] text-slate-400">
              {observedHours.length} {pluralRu(observedHours.length, "час наблюдений", "часа наблюдений", "часов наблюдений")}
            </span>
          </div>

          {data.hourly_pulse.length === 0 ? (
            <div className="flex h-[265px] items-center justify-center rounded-lg border border-dashed border-slate-200 text-xs text-slate-400">
              Нет почасовых наблюдений для выбранных фильтров
            </div>
          ) : (
            <div className="h-[265px] w-full">
              <ResponsiveContainer width="100%" height="100%">
                {pulseView === "wait" ? (
                  <ComposedChart data={data.hourly_pulse} margin={{ top: 8, right: 12, left: -4, bottom: 0 }}>
                    <defs>
                      <linearGradient id="awtGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="#2563EB" stopOpacity={0.2} />
                        <stop offset="95%" stopColor="#2563EB" stopOpacity={0.02} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                    <XAxis
                      dataKey="local_hour"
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
                      width={54}
                    />
                    <ReferenceLine y={0} stroke="#CBD5E1" />
                    <Tooltip
                      contentStyle={{
                        borderRadius: "10px",
                        border: "1px solid #E2E8F0",
                        boxShadow: "0 8px 20px rgba(15,23,42,0.1)",
                        fontSize: "12px",
                      }}
                      labelFormatter={(h, payload) => {
                        const cnt = payload?.[0]?.payload?.valid_headways_cnt as number | undefined;
                        return `${String(h).padStart(2, "0")}:00–${String(h).padStart(2, "0")}:59${cnt ? ` · ${fmtInt(cnt)} интервалов` : ""}`;
                      }}
                      formatter={(value: number, name: string) => {
                        const labels: Record<string, string> = {
                          awt_min: "Фактическое ожидание",
                          swt_min: "Ожидание по расписанию",
                          ewt_min: "Лишнее ожидание (EWT)",
                        };
                        return [`${name === "ewt_min" ? fmtSigned(value, 2) : value.toFixed(2)} мин`, labels[name] ?? name];
                      }}
                    />
                    <Area
                      type="monotone"
                      dataKey="awt_min"
                      stroke="#2563EB"
                      strokeWidth={2.2}
                      fill="url(#awtGrad)"
                      dot={{ r: 3.5, fill: "#2563EB", strokeWidth: 0 }}
                      name="awt_min"
                      isAnimationActive={false}
                    />
                    <Line
                      type="monotone"
                      dataKey="swt_min"
                      stroke="#64748B"
                      strokeWidth={1.8}
                      strokeDasharray="5 4"
                      dot={{ r: 3, fill: "#64748B", strokeWidth: 0 }}
                      name="swt_min"
                      isAnimationActive={false}
                    />
                    <Bar
                      dataKey="ewt_min"
                      fill="#F59E0B"
                      opacity={0.78}
                      radius={[3, 3, 0, 0]}
                      barSize={14}
                      name="ewt_min"
                      isAnimationActive={false}
                    />
                  </ComposedChart>
                ) : (
                  <ComposedChart data={data.hourly_pulse} margin={{ top: 8, right: 12, left: -10, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                    <XAxis
                      dataKey="local_hour"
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
                      labelFormatter={(h, payload) => {
                        const cnt = payload?.[0]?.payload?.valid_headways_cnt as number | undefined;
                        return `${String(h).padStart(2, "0")}:00–${String(h).padStart(2, "0")}:59${cnt ? ` · ${fmtInt(cnt)} интервалов` : ""}`;
                      }}
                      formatter={(value: number, name: string) => {
                        const labels: Record<string, string> = {
                          bunching_rate_pct: "Паровозики",
                          gap_rate_pct: "Разрывы интервалов",
                          headway_adherence_pct: "Прибытие по графику",
                        };
                        return [`${value.toFixed(1)}%`, labels[name] ?? name];
                      }}
                    />
                    <Bar dataKey="bunching_rate_pct" stackId="a" fill="#DC2626" barSize={16} name="bunching_rate_pct" isAnimationActive={false} />
                    <Bar dataKey="gap_rate_pct" stackId="a" fill="#F59E0B" radius={[4, 4, 0, 0]} barSize={16} name="gap_rate_pct" isAnimationActive={false} />
                    <Line
                      type="monotone"
                      dataKey="headway_adherence_pct"
                      stroke="#059669"
                      strokeWidth={2.2}
                      dot={{ r: 3.5, fill: "#059669", strokeWidth: 0 }}
                      name="headway_adherence_pct"
                      isAnimationActive={false}
                    />
                  </ComposedChart>
                )}
              </ResponsiveContainer>
            </div>
          )}
        </div>

        {/* Mode Comparison Matrix */}
        <div className="rounded-xl border border-slate-200/90 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
          <div>
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-slate-900">Срез по видам транспорта</h2>
              <InfoPopover
                title="Взвешенное сравнение видов"
                description="Показатели взвешены по реальному числу интервалов и завершённых рейсов каждого маршрута, а число машин (ТС) посчитано без дублирования по направлениям."
              />
            </div>
            <p className="mt-0.5 text-xs text-slate-500">
              Надёжность, лишнее ожидание, скорость и доля «паровозиков»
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
                      <span className="font-mono-num whitespace-nowrap text-sm font-bold text-slate-900">
                        {fmtNum(m.reliability_score, 1)}{" "}
                        <span className="text-xs font-normal text-slate-400">/ 100</span>
                      </span>
                    </div>
                    <div className="mt-1 text-[11px] text-slate-400">
                      {fmtInt(m.routes_cnt)} маршр. · {fmtInt(m.active_vehicles_cnt)} ТС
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
                        <span className="block text-slate-400">Лишн. ожид.</span>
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
        </div>
      </div>

      {/* Daily Trend */}
      <div className="rounded-xl border border-slate-200/90 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <TrendingUp className="h-4 w-4 text-blue-600" />
            <h2 className="text-sm font-semibold text-slate-900">Динамика по дням наблюдений</h2>
            <span className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
              {daysCount} {pluralRu(daysCount, "день", "дня", "дней")} в DWH
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-4 text-[11px] text-slate-500">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-blue-700" /> Индекс надёжности (0–100)
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-xs bg-amber-500/60" /> Лишнее ожидание EWT (мин)
            </span>
          </div>
        </div>

        {data.daily_trend.length === 0 ? (
          <div className="flex h-[180px] items-center justify-center rounded-lg border border-dashed border-slate-200 text-xs text-slate-400">
            Нет дневных срезов для выбранных фильтров
          </div>
        ) : (
          <div className="h-[210px] w-full">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={data.daily_trend} margin={{ top: 14, right: 8, left: -10, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                <XAxis
                  dataKey="service_date"
                  tickFormatter={(d: string) => fmtShortDate(d)}
                  tick={{ fontSize: 11, fill: "#64748B" }}
                  axisLine={{ stroke: "#CBD5E1" }}
                  tickLine={false}
                />
                <YAxis
                  yAxisId="left"
                  domain={[0, 100]}
                  ticks={[0, 25, 50, 75, 100]}
                  tick={{ fontSize: 11, fill: "#64748B" }}
                  axisLine={false}
                  tickLine={false}
                />
                <YAxis
                  yAxisId="right"
                  orientation="right"
                  domain={["auto", "auto"]}
                  tickFormatter={(v: number) => `${v.toFixed(1)} мин`}
                  tick={{ fontSize: 11, fill: "#64748B" }}
                  axisLine={false}
                  tickLine={false}
                  width={68}
                />
                <Tooltip
                  contentStyle={{
                    borderRadius: "10px",
                    border: "1px solid #E2E8F0",
                    boxShadow: "0 8px 20px rgba(15,23,42,0.1)",
                    fontSize: "12px",
                  }}
                  labelFormatter={(dt, payload) => {
                    const row = payload?.[0]?.payload;
                    if (!row) return String(dt);
                    const dayTag = row.day_type === "weekend" ? "выходной" : "будни";
                    const partialNote = row.valid_headways_cnt < 100 ? " · неполные сутки" : "";
                    return `${fmtShortDate(String(dt))} (${dayTag}) · ${fmtInt(row.completed_trips_cnt)} рейсов${partialNote}`;
                  }}
                  formatter={(value: number, name: string) => {
                    if (name === "reliability_score") return [`${value.toFixed(1)} / 100`, "Индекс надёжности"];
                    if (name === "ewt_min") return [`${fmtSigned(value, 2)} мин`, "Лишнее ожидание (EWT)"];
                    return [value, name];
                  }}
                />
                <Bar yAxisId="right" dataKey="ewt_min" fill="#F59E0B" opacity={0.55} barSize={28} radius={[4, 4, 0, 0]} isAnimationActive={false} />
                <Line
                  yAxisId="left"
                  type="monotone"
                  dataKey="reliability_score"
                  stroke="#1D4ED8"
                  strokeWidth={2.4}
                  dot={{ r: 4.5, fill: "#1D4ED8", stroke: "#FFFFFF", strokeWidth: 1.5 }}
                  activeDot={{ r: 6 }}
                  isAnimationActive={false}
                />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>

      {/* Actionable Watchlists */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
        {/* Routes Watchlist */}
        <div className="rounded-xl border border-slate-200/90 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
          <div className="mb-4 flex items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-slate-900">Рейтинг маршрутов</h2>
              <p className="text-xs text-slate-500">Нажмите на маршрут для карты трассы и разбора интервалов</p>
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
                      {r.operator_name} · лишн. ожид. {fmtSigned(r.ewt_min, 2, " мин")} · пачки {fmtNum(r.bunching_rate_pct, 1)}%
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
                <p className="text-xs text-slate-500">Нажмите для перехода к участку на карте заторов</p>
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
                      <span>· замедление {b.travel_time_index.toFixed(2)}×</span>
                      <span>· потеря +{fmtDurationSec(b.delay_sec_per_trip)}/рейс</span>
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
