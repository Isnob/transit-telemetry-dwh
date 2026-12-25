import { useEffect, useState } from "react";
import { AlertTriangle, ArrowRight, Info } from "lucide-react";
import { api } from "../lib/api";
import {
  fmtDurationSec,
  fmtInt,
  fmtNum,
  fmtPct,
  fmtSigned,
  fmtSpeed,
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
import { DailyTrendChart } from "../components/DailyTrendChart";
import { HourlyPulseChart } from "../components/HourlyPulseChart";
import { WavyProgress } from "../components/WavyProgress";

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
  const [routeTab, setRouteTab] = useState<"worst" | "best">("worst");

  useEffect(() => {
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    api
      .getOverview(cityId, { mode, dayType }, ctrl.signal)
      .then((res) => {
        if (ctrl.signal.aborted) return;
        setData(res);
        onDataSource(res.data_source);
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err instanceof Error ? err.message : "Не удалось загрузить обзор сети");
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false);
      });
    return () => ctrl.abort();
  }, [cityId, mode, dayType, onDataSource]);

  if (loading && !data) {
    return (
      <div className="space-y-5">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
          {Array.from({ length: 5 }).map((_, i) => (
            <div key={i} className="m3e-card h-36 animate-pulse" />
          ))}
        </div>
        <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
          <div className="m3e-card h-80 animate-pulse xl:col-span-2" />
          <div className="m3e-card h-80 animate-pulse" />
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="m3e-card border-red-200 bg-red-50/90 p-5 text-sm text-red-800">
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
  const ewtAccent =
    !hasObservations || kpis.ewt_min === null
      ? "default"
      : kpis.ewt_min <= 0.9
        ? "emerald"
        : kpis.ewt_min <= 1.8
          ? "amber"
          : "red";

  return (
    <div className="space-y-5">
      {!hasObservations && (
        <div className="m3e-card flex items-start gap-3 border-amber-200 bg-amber-50/85 p-4 text-xs text-amber-950">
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
          unit={hasObservations && kpis.ewt_min !== null ? "мин" : undefined}
          accent={ewtAccent}
          subtitle={
            hasObservations && kpis.swt_min !== null
              ? `Факт ${fmtNum(kpis.awt_min, 2)} мин vs по графику ${fmtNum(kpis.swt_min, 2)} мин`
              : hasObservations
                ? `Факт ${fmtNum(kpis.awt_min, 2)} мин · нет совпадений с расписанием`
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
          value={hasObservations ? fmtPct(kpis.headway_adherence_pct) : "—"}
          accent={
            !hasObservations || kpis.headway_adherence_pct === null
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
          value={kpis.completed_trips_cnt > 0 && kpis.commercial_speed_kmh !== null ? fmtNum(kpis.commercial_speed_kmh, 1) : "—"}
          unit={kpis.completed_trips_cnt > 0 && kpis.commercial_speed_kmh !== null ? "км/ч" : undefined}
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
        <HourlyPulseChart
          hourlyPulse={data.hourly_pulse}
          hourlyTimeline={data.hourly_timeline}
        />

        {/* Mode Comparison Matrix */}
        <div className="m3e-card p-5">
          <div>
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-[15px] font-bold tracking-tight text-[#0D1626]">Срез по видам транспорта</h2>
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
                    className="m3e-tonal-tile p-3.5 transition-colors hover:bg-[#E7EEF9]/70"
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
                    <div className="mt-2">
                      <WavyProgress value={m.reliability_score} color={meta.color} />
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
                          {fmtSpeed(m.commercial_speed_kmh)}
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
      <DailyTrendChart dailyTrend={data.daily_trend} />

      {/* Actionable Watchlists */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
        {/* Routes Watchlist */}
        <div className="m3e-card p-5">
          <div className="mb-4 flex items-center justify-between gap-2">
            <div>
              <h2 className="text-[15px] font-bold tracking-tight text-[#0D1626]">Рейтинг маршрутов</h2>
              <p className="text-xs text-[#4A5872]">Нажмите на маршрут для карты трассы и разбора интервалов</p>
            </div>
            <div className="m3e-segmented">
              <button
                type="button"
                data-active={routeTab === "worst"}
                onClick={() => setRouteTab("worst")}
                className="m3e-segmented-btn"
              >
                Проблемные
              </button>
              <button
                type="button"
                data-active={routeTab === "best"}
                onClick={() => setRouteTab("best")}
                className="m3e-segmented-btn"
              >
                Лидеры
              </button>
            </div>
          </div>

          <div className="space-y-1">
            {watchlistRoutes.map((r) => (
              <button
                key={`${r.route_id}:${r.direction_id}`}
                type="button"
                onClick={() => onOpenRoute(r.route_id, r.direction_id)}
                className="group flex w-full items-center justify-between gap-3 rounded-2xl px-2.5 py-2.5 text-left transition-colors hover:bg-[#EDF2FA]/85"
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
        <div className="m3e-card p-5">
          <div className="mb-4 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 text-red-600" />
              <div>
                <h2 className="text-[15px] font-bold tracking-tight text-[#0D1626]">Критические перегоны</h2>
                <p className="text-xs text-[#4A5872]">Нажмите для перехода к участку на карте заторов</p>
              </div>
            </div>
          </div>

          <div className="space-y-1">
            {data.top_bottlenecks.map((b) => (
              <button
                key={`${b.route_id}:${b.direction_id}:${b.from_stop_id}:${b.to_stop_id}`}
                type="button"
                onClick={() => onOpenBottleneck(b)}
                className="group flex w-full items-center justify-between gap-3 rounded-2xl px-2.5 py-2.5 text-left transition-colors hover:bg-[#EDF2FA]/85"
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
