import { useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  LabelList,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AlertTriangle, ArrowRight, CheckCircle2, Clock, Database, Layers, ShieldAlert } from "lucide-react";
import { api } from "../lib/api";
import { fmtInt, fmtNum, fmtSigned, getModeMeta, pluralRu } from "../lib/format";
import type {
  DataSourceMeta,
  OperatorSLARow,
  PipelineHealthRow,
  TransportMode,
} from "../types/api";
import { ModeBadge, RiskTierBadge } from "../components/Badges";
import { InfoPopover } from "../components/InfoPopover";

interface CarriersHealthPageProps {
  cityId: string;
  mode: TransportMode | null;
  activeTab: "sla" | "health";
  onChangeTab: (tab: "sla" | "health") => void;
  onDataSource: (meta: DataSourceMeta) => void;
  onFilterRoutesByOperator: (operatorName: string) => void;
}

const PIPELINE_STAGES = [
  { step: "01", name: "GTFS-RT & Static", tech: "Protobuf (20s) + ZIP", desc: "Мультигородской сбор + DLQ" },
  { step: "02", name: "Kafka KRaft", tech: "vehicle_positions / dlq", desc: "Буфер и отбраковка битых координат" },
  { step: "03", name: "Iceberg Bronze/Silver", tech: "MinIO S3 + PySpark", desc: "availableNow стримы + MERGE dt pruning" },
  { step: "04", name: "1D-Линеаризация", tech: "Shapely + Arrow", desc: "Рейсы (вкл. кольца) и интерполяция" },
  { step: "05", name: "Gold DWH Marts", tech: "Trino 468 + dbt-trino", desc: "9 аналитических витрин + SCD2 + 97 тестов" },
  { step: "06", name: "Serving & BI", tech: "FastAPI + React", desc: "REST API /location-score и аналитика" },
];

function shortOperatorLabel(name: string, modeShort: string, needsModeTag: boolean): string {
  const cleaned = name
    .replace(/^(СПб ГУП|ГУП|ООО|АО|ИП)\s+/i, "")
    .replace(/[«»"]/g, "")
    .trim();
  const base = cleaned.length > 22 ? `${cleaned.slice(0, 20)}…` : cleaned;
  return needsModeTag ? `${base} (${modeShort})` : base;
}

export function CarriersHealthPage({
  cityId,
  mode,
  activeTab: tab,
  onChangeTab: setTab,
  onDataSource,
  onFilterRoutesByOperator,
}: CarriersHealthPageProps) {
  const [slaTarget, setSlaTarget] = useState<number>(85);
  const [operators, setOperators] = useState<OperatorSLARow[]>([]);
  const [healthRows, setHealthRows] = useState<PipelineHealthRow[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const ctrl = new AbortController();
    setLoading(true);
    Promise.all([
      api.getOperators(cityId, slaTarget, mode, ctrl.signal),
      api.getPipelineHealth(ctrl.signal),
    ])
      .then(([opsRes, healthRes]) => {
        setOperators(opsRes.items);
        setHealthRows(healthRes.cities);
        onDataSource(opsRes.data_source);
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
      })
      .finally(() => setLoading(false));
    return () => ctrl.abort();
  }, [cityId, slaTarget, mode, onDataSource]);

  const opNameCounts = operators.reduce<Record<string, number>>((acc, o) => {
    acc[o.operator_name] = (acc[o.operator_name] ?? 0) + 1;
    return acc;
  }, {});

  const chartData = operators.map((o) => {
    const mShort = getModeMeta(o.transport_mode).short;
    const needsTag = (opNameCounts[o.operator_name] ?? 0) > 1;
    return {
      label: shortOperatorLabel(o.operator_name, mShort, needsTag),
      fullName: `${o.operator_name} · ${getModeMeta(o.transport_mode).label}`,
      regularity_pct: o.regularity_pct,
      regLabel: `${o.regularity_pct.toFixed(1)}%`,
      transport_mode: o.transport_mode,
      fill:
        o.regularity_pct >= slaTarget
          ? "#059669"
          : o.regularity_pct >= slaTarget - 7
            ? "#D97706"
            : "#DC2626",
    };
  });
  const chartHeight = Math.max(180, chartData.length * 36 + 32);

  return (
    <div className="space-y-5">
      {/* Sub-navigation Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex rounded-xl border border-slate-200 bg-white p-1 text-xs shadow-2xs">
          <button
            type="button"
            onClick={() => setTab("sla")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 font-semibold transition-colors ${
              tab === "sla" ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-slate-50"
            }`}
          >
            <ShieldAlert className="h-3.5 w-3.5" />
            Качество работы перевозчиков (SLA)
          </button>
          <button
            type="button"
            onClick={() => setTab("health")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 font-semibold transition-colors ${
              tab === "health" ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-slate-50"
            }`}
          >
            <Database className="h-3.5 w-3.5" />
            Данные, конвейер и формулы
          </button>
        </div>

        {tab === "sla" && (
          <div className="flex items-center gap-2.5 rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs shadow-2xs">
            <span className="font-medium text-slate-600">Минимальный порог по графику (SLA):</span>
            <InfoPopover
              title="Целевой порог контракта (SLA)"
              description="Минимальный процент рейсов, которые перевозчик обязан выполнить в рамках планового интервала по брутто-контракту. Двигайте ползунок, чтобы смоделировать штрафные риски при разных требованиях."
            />
            <input
              type="range"
              min={70}
              max={95}
              step={1}
              value={slaTarget}
              onChange={(e) => setSlaTarget(Number(e.target.value))}
              className="w-28 accent-blue-600"
            />
            <span className="font-mono-num w-10 text-right font-bold text-blue-700">{slaTarget}%</span>
          </div>
        )}
      </div>

      {tab === "sla" ? (
        <div className="space-y-5">
          {/* Carrier Regularity vs SLA Threshold Chart */}
          <div className="rounded-xl border border-slate-200/90 bg-white p-5 shadow-2xs">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-slate-900">
                  Регулярность перевозчиков относительно порога SLA ({slaTarget}%)
                </h2>
                <p className="mt-0.5 text-xs text-slate-500">
                  Брутто-контрактный аудит: доля интервалов в целевом допуске ±25% (или ±90с)
                </p>
              </div>
              <span className="text-[11px] text-slate-400">
                Пунктирная линия — целевой порог контракта ({slaTarget}%)
              </span>
            </div>

            <div style={{ height: `${chartHeight}px` }} className="w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData} layout="vertical" margin={{ top: 6, right: 48, left: 10, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" horizontal={false} />
                  <XAxis type="number" domain={[0, 100]} unit="%" tick={{ fontSize: 11, fill: "#64748B" }} axisLine={false} tickLine={false} />
                  <YAxis
                    type="category"
                    dataKey="label"
                    interval={0}
                    width={215}
                    tick={{ fontSize: 11, fill: "#334155" }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <Tooltip
                    contentStyle={{ borderRadius: "10px", border: "1px solid #E2E8F0", fontSize: "12px" }}
                    formatter={(val: number) => [`${val.toFixed(1)}%`, "Регулярность (в норме)"]}
                    labelFormatter={(_l, payload) => payload?.[0]?.payload?.fullName ?? ""}
                  />
                  <ReferenceLine x={slaTarget} stroke="#1D4ED8" strokeDasharray="4 4" strokeWidth={2} />
                  <Bar dataKey="regularity_pct" radius={[0, 5, 5, 0]} barSize={22} isAnimationActive={false}>
                    {chartData.map((entry, idx) => (
                      <Cell key={`${entry.fullName}-${idx}`} fill={entry.fill} />
                    ))}
                    <LabelList
                      dataKey="regLabel"
                      position="insideLeft"
                      offset={10}
                      style={{ fontSize: "11px", fontWeight: 600, fill: "#FFFFFF", fontFamily: "JetBrains Mono, monospace" }}
                    />
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>

          {/* Carrier SLA Table */}
          <div className="overflow-hidden rounded-xl border border-slate-200/90 bg-white shadow-2xs">
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50/80 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
                    <th className="py-3 pr-3 pl-4">Перевозчик</th>
                    <th className="px-3 py-3">Транспорт</th>
                    <th className="px-3 py-3 text-right">По графику</th>
                    <th className="px-3 py-3 text-right">Запас / дефицит SLA</th>
                    <th className="px-3 py-3 text-right">Лишн. ожид. (EWT)</th>
                    <th className="px-3 py-3 text-right">Пачки / Разрывы</th>
                    <th className="px-3 py-3 text-right">Ниже порога SLA</th>
                    <th className="px-3 py-3">Уровень риска</th>
                    <th className="py-3 pr-4 pl-2 text-right" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {loading && operators.length === 0 ? (
                    <tr>
                      <td colSpan={9} className="py-10 text-center text-slate-400">
                        Загрузка SLA-отчёта...
                      </td>
                    </tr>
                  ) : (
                    operators.map((op) => (
                      <tr
                        key={`${op.operator_name}:${op.transport_mode}`}
                        onClick={() => onFilterRoutesByOperator(op.operator_name)}
                        className="group cursor-pointer transition-colors hover:bg-blue-50/40"
                      >
                        <td className="py-3 pr-3 pl-4">
                          <div className="font-semibold text-slate-900 group-hover:text-blue-700">
                            {op.operator_name}
                          </div>
                          <div className="text-[11px] text-slate-400">
                            {op.routes_cnt} маршр. · {fmtInt(op.completed_trips_cnt)} рейсов · {fmtNum(op.avg_commercial_speed_kmh, 1)} км/ч
                          </div>
                        </td>
                        <td className="px-3 py-3">
                          <ModeBadge mode={op.transport_mode} compact />
                        </td>
                        <td className="font-mono-num px-3 py-3 text-right font-bold whitespace-nowrap text-slate-900">
                          {op.regularity_pct.toFixed(1)}%
                        </td>
                        <td
                          className={`font-mono-num px-3 py-3 text-right font-semibold whitespace-nowrap ${
                            op.sla_gap_pp >= 0 ? "text-emerald-700" : "text-red-700"
                          }`}
                        >
                          {fmtSigned(op.sla_gap_pp, 1, " п.п.")}
                        </td>
                        <td className="font-mono-num px-3 py-3 text-right whitespace-nowrap text-slate-700">
                          {fmtSigned(op.ewt_min, 2, " мин")}
                        </td>
                        <td className="font-mono-num px-3 py-3 text-right whitespace-nowrap text-slate-600">
                          <span className="text-red-700">{op.bunching_rate_pct.toFixed(1)}%</span>
                          <span className="mx-1 text-slate-300">/</span>
                          <span className="text-amber-700">{op.gap_rate_pct.toFixed(1)}%</span>
                        </td>
                        <td className="font-mono-num px-3 py-3 text-right whitespace-nowrap text-slate-800">
                          <b>{op.routes_failing_sla_cnt}</b> / {op.routes_cnt}
                        </td>
                        <td className="px-3 py-3 whitespace-nowrap">
                          <RiskTierBadge tier={op.penalty_risk_tier} />
                        </td>
                        <td className="py-3 pr-4 pl-2 text-right">
                          <ArrowRight className="inline h-3.5 w-3.5 text-slate-300 group-hover:text-blue-600" />
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      ) : (
        <div className="space-y-5">
          {/* Lakehouse Lineage Pipeline */}
          <div className="rounded-xl border border-slate-200/90 bg-white p-5 shadow-2xs">
            <div className="mb-4 flex items-center gap-2">
              <Layers className="h-4 w-4 text-blue-600" />
              <h2 className="text-sm font-semibold text-slate-900">Архитектура конвейера данных (Medallion Lakehouse)</h2>
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6">
              {PIPELINE_STAGES.map((st) => (
                <div key={st.step} className="rounded-lg border border-slate-200/80 bg-slate-50/70 p-3">
                  <div className="font-mono-num text-[10px] font-bold text-blue-600">STAGE {st.step}</div>
                  <div className="mt-1 text-xs font-bold text-slate-900">{st.name}</div>
                  <div className="mt-0.5 text-[11px] font-medium text-slate-600">{st.tech}</div>
                  <div className="mt-1.5 text-[11px] leading-snug text-slate-500">{st.desc}</div>
                </div>
              ))}
            </div>
          </div>

          {/* City Telemetry & Data Quality Cards */}
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
            {healthRows.map((row) => {
              const statusMeta =
                row.status === "healthy"
                  ? {
                      cls: "border-emerald-200 bg-emerald-50 text-emerald-700",
                      label: "Работает штатно",
                      Icon: CheckCircle2,
                    }
                  : row.status === "degraded"
                    ? {
                        cls: "border-amber-200 bg-amber-50 text-amber-700",
                        label: "Задержка фида",
                        Icon: Clock,
                      }
                    : {
                        cls: "border-red-200 bg-red-50 text-red-700",
                        label: "Нет свежих пингов",
                        Icon: AlertTriangle,
                      };
              const StatusIcon = statusMeta.Icon;
              return (
                <div key={row.city_id} className="rounded-xl border border-slate-200/90 bg-white p-5 shadow-2xs">
                  <div className="flex items-center justify-between gap-2">
                    <div>
                      <h3 className="text-sm font-bold text-slate-900">
                        {row.display_name} <span className="font-mono-num text-xs font-normal text-slate-400">({row.city_id})</span>
                      </h3>
                      <p className="text-xs text-slate-500">Часовой пояс: {row.timezone}</p>
                    </div>
                    <span className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-xs font-semibold ${statusMeta.cls}`}>
                      <StatusIcon className="h-3.5 w-3.5" />
                      {statusMeta.label}
                    </span>
                  </div>

                  <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3">
                    {[
                      { k: "Задержка фида", v: row.feed_lag_minutes !== null ? `${row.feed_lag_minutes.toFixed(1)} мин` : "—" },
                      { k: "Всего GPS-пингов", v: fmtInt(row.total_pings_cnt) },
                      { k: "Пингов за 24ч", v: fmtInt(row.pings_24h) },
                      { k: "Покрытие маршрутов", v: `${row.route_coverage_pct.toFixed(1)}%` },
                      { k: "Точный календарь", v: `${row.exact_calendar_match_pct.toFixed(1)}%` },
                      { k: "Всего рейсов", v: fmtInt(row.total_trips_cnt) },
                    ].map((m) => (
                      <div key={m.k} className="rounded-lg border border-slate-100 bg-slate-50/60 px-3 py-2">
                        <div className="text-[11px] text-slate-400">{m.k}</div>
                        <div className="font-mono-num mt-0.5 text-sm font-bold text-slate-900">{m.v}</div>
                      </div>
                    ))}
                  </div>

                  <div className="mt-3 text-[11px] leading-relaxed text-slate-500">
                    Зафиксированы пинги по{" "}
                    <b className="font-mono-num text-slate-700">{fmtInt(row.routes_observed_total)}</b> из{" "}
                    <b className="font-mono-num text-slate-700">{fmtInt(row.gtfs_routes_cnt)}</b>{" "}
                    {pluralRu(row.gtfs_routes_cnt, "маршрута", "маршрутов", "маршрутов")} GTFS Static (
                    <b className="font-mono-num text-slate-700">{fmtInt(row.gtfs_stops_cnt)}</b>{" "}
                    {pluralRu(row.gtfs_stops_cnt, "остановка", "остановки", "остановок")}, всего{" "}
                    <b className="font-mono-num text-slate-700">{fmtInt(row.total_arrivals_cnt)}</b> прибытий и{" "}
                    <b className="font-mono-num text-slate-700">{fmtInt(row.valid_headways_cnt)}</b> интервалов).
                  </div>
                </div>
              );
            })}
          </div>

          {/* Transparent Analytical Methodology */}
          <div className="rounded-xl border border-slate-200/90 bg-white p-5 shadow-2xs">
            <h2 className="text-sm font-semibold text-slate-900">
              Методология и формулы расчёта (Transit Engineering Reference)
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Все показатели прозрачны и синхронизированы между Gold-витринами dbt-trino и Serving API
            </p>
            <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
              {[
                {
                  title: "Excess Wait Time (EWT)",
                  formula: "AWT = Σh² / (2Σh),  EWT = AWT_matched − SWT",
                  note: "Теория восстановления (методика TfL / TCQSM). Стратифицируется по (маршрут, направление, time_band) для исключения межмаршрутного смешивания дисперсий.",
                },
                {
                  title: "Reliability Score (0–100)",
                  formula: "0.40·Adherence + 0.25·AntiBunch + 0.20·AntiGap + 0.15·EWT",
                  note: "Классы: A ≥ 85, B ≥ 72, C ≥ 58, D ≥ 42, F < 42. Ночные перерывы (>2ч или >4× плана) отсечены флагом is_service_break.",
                },
                {
                  title: "Индексы заторов TTI и BTI",
                  formula: "TTI = P50 / P15 (free-flow),  BTI = (P90 − P50) / P50",
                  note: "Высокий TTI + низкий BTI → хронический предсказуемый затор (кандидат на выделенку). Высокий BTI → непредсказуемые всплески, порождающие пачки.",
                },
                {
                  title: "1D-Линеаризация и кольца",
                  formula: "pos ∈ [0.0, 1.0], старт ≤0.03, финиш ≥0.95 (кольца ≥0.85 → ≤0.05)",
                  note: "Устраняет GPS-джиттер на конечных и телепорты (>15% трассы за <2 мин). Автоматически детектирует кольцевые маршруты по замкнутой геометрии (<250 м).",
                },
                {
                  title: "Location Score (/location-score)",
                  formula: "w(d) = 1 − (d/R)^1.5, пешком = 1.25·d / 75 м/мин",
                  note: "Дедуплицирует маршруты, чтобы несколько остановок одного автобуса в радиусе не удваивали его частоту. Показывает разрыв «Бумажный транспорт vs Факт».",
                },
                {
                  title: "Гибридный план расписания",
                  formula: "COALESCE(frequencies.csv, LAG(stop_times.csv) по часам)",
                  note: "Нормализует пост-полуночные GTFS-рейсы (24:00–28:59) в сутки [0..86400) и маркирует schedule_match_type (exact_calendar / dow_fallback / unmatched).",
                },
              ].map((m) => (
                <div key={m.title} className="rounded-lg border border-slate-100 bg-slate-50/70 p-3.5">
                  <div className="text-xs font-bold text-slate-900">{m.title}</div>
                  <div className="font-mono-num mt-1.5 rounded bg-white px-2 py-1 text-[11px] font-medium text-blue-800 border border-slate-200/70">
                    {m.formula}
                  </div>
                  <p className="mt-2 text-[11px] leading-relaxed text-slate-600">{m.note}</p>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
