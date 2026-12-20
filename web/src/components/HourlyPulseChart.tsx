import { useEffect, useMemo, useRef, useState } from "react";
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
import {
  ChevronLeft,
  ChevronRight,
  RotateCcw,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { fmtInt, fmtShortDate, fmtSigned, pluralRu } from "../lib/format";
import { useSmoothViewport } from "../lib/useSmoothViewport";
import type { HourlyPulsePoint, HourlyTimelinePoint } from "../types/api";
import { InfoPopover } from "./InfoPopover";

interface ChartSlot {
  idx: number;
  key: string;
  label: string;
  shortTick: string;
  tooltipTitle: string;
  local_hour: number;
  service_date?: string;
  hasData: boolean;
  valid_headways_cnt: number;
  awt_min: number | null;
  swt_min: number | null;
  ewt_min: number | null;
  bunching_rate_pct: number | null;
  gap_rate_pct: number | null;
  headway_adherence_pct: number | null;
}

interface HourlyPulseChartProps {
  hourlyPulse: HourlyPulsePoint[];
  hourlyTimeline?: HourlyTimelinePoint[];
}

function parseUtcHour(serviceDate: string, hour: number): number {
  const [y, m, d] = serviceDate.split("-").map(Number);
  return Date.UTC(y, (m || 1) - 1, d || 1, hour, 0, 0);
}

function formatUtcDate(ms: number): { dateStr: string; hour: number } {
  const dt = new Date(ms);
  const y = dt.getUTCFullYear();
  const m = String(dt.getUTCMonth() + 1).padStart(2, "0");
  const d = String(dt.getUTCDate()).padStart(2, "0");
  return { dateStr: `${y}-${m}-${d}`, hour: dt.getUTCHours() };
}

function buildChronoSlots(timeline: HourlyTimelinePoint[]): ChartSlot[] {
  if (timeline.length === 0) return [];
  const byKey = new Map<string, HourlyTimelinePoint>();
  let minMs = Infinity;
  let maxMs = -Infinity;
  for (const pt of timeline) {
    const ms = parseUtcHour(pt.service_date, pt.local_hour);
    if (ms < minMs) minMs = ms;
    if (ms > maxMs) maxMs = ms;
    byKey.set(`${pt.service_date}T${String(pt.local_hour).padStart(2, "0")}`, pt);
  }

  const maxSpanMs = 336 * 3600_000;
  if (maxMs - minMs > maxSpanMs) {
    minMs = maxMs - maxSpanMs;
  }
  if (maxMs - minMs < 5 * 3600_000) {
    minMs = maxMs - 5 * 3600_000;
  }

  const slots: ChartSlot[] = [];
  let idx = 0;
  let prevDate = "";
  for (let ms = minMs; ms <= maxMs; ms += 3600_000) {
    const { dateStr, hour } = formatUtcDate(ms);
    const key = `${dateStr}T${String(hour).padStart(2, "0")}`;
    const pt = byKey.get(key);
    const hourStr = `${String(hour).padStart(2, "0")}:00`;
    const isDayStart = dateStr !== prevDate;
    prevDate = dateStr;
    const shortDate = fmtShortDate(dateStr);

    slots.push({
      idx,
      key,
      label: `${shortDate} ${hourStr}`,
      shortTick: isDayStart || hour === 0 ? `${shortDate} ${hourStr}` : hourStr,
      tooltipTitle: `${shortDate}, ${hourStr}–${String(hour).padStart(2, "0")}:59`,
      local_hour: hour,
      service_date: dateStr,
      hasData: Boolean(pt),
      valid_headways_cnt: pt?.valid_headways_cnt ?? 0,
      awt_min: pt ? pt.awt_min : null,
      swt_min: pt ? pt.swt_min : null,
      ewt_min: pt ? pt.ewt_min : null,
      bunching_rate_pct: pt ? pt.bunching_rate_pct : null,
      gap_rate_pct: pt ? pt.gap_rate_pct : null,
      headway_adherence_pct: pt ? pt.headway_adherence_pct : null,
    });
    idx += 1;
  }
  return slots;
}

function build24hSlots(pulse: HourlyPulsePoint[]): ChartSlot[] {
  const byHour = new Map<number, HourlyPulsePoint>();
  for (const pt of pulse) {
    byHour.set(pt.local_hour, pt);
  }
  return Array.from({ length: 24 }, (_, hour) => {
    const pt = byHour.get(hour);
    const hourStr = `${String(hour).padStart(2, "0")}:00`;
    return {
      idx: hour,
      key: `h-${hour}`,
      label: hourStr,
      shortTick: hourStr,
      tooltipTitle: `${hourStr}–${String(hour).padStart(2, "0")}:59`,
      local_hour: hour,
      hasData: Boolean(pt),
      valid_headways_cnt: pt?.valid_headways_cnt ?? 0,
      awt_min: pt ? pt.awt_min : null,
      swt_min: pt ? pt.swt_min : null,
      ewt_min: pt ? pt.ewt_min : null,
      bunching_rate_pct: pt ? pt.bunching_rate_pct : null,
      gap_rate_pct: pt ? pt.gap_rate_pct : null,
      headway_adherence_pct: pt ? pt.headway_adherence_pct : null,
    };
  });
}

const MIN_WINDOW = 4;

export function HourlyPulseChart({ hourlyPulse, hourlyTimeline }: HourlyPulseChartProps) {
  const hasTimeline = Boolean(hourlyTimeline && hourlyTimeline.length > 0);
  const [axisMode, setAxisMode] = useState<"chrono" | "day24">(hasTimeline ? "chrono" : "day24");
  const [pulseView, setPulseView] = useState<"wait" | "anomalies">("wait");

  const initSynced = useRef(false);
  useEffect(() => {
    if (hasTimeline && !initSynced.current) {
      initSynced.current = true;
      setAxisMode("chrono");
    }
  }, [hasTimeline]);

  const effectiveAxisMode = hasTimeline ? axisMode : "day24";

  const allSlots = useMemo(
    () =>
      effectiveAxisMode === "chrono"
        ? buildChronoSlots(hourlyTimeline ?? [])
        : build24hSlots(hourlyPulse),
    [effectiveAxisMode, hourlyTimeline, hourlyPulse],
  );

  const totalSlots = allSlots.length;
  const vp = useSmoothViewport({
    totalSlots,
    minWindow: MIN_WINDOW,
    defaultWindow: effectiveAxisMode === "chrono" ? 24 : "all",
    resetKey: effectiveAxisMode,
  });

  // Compute clean integer ticks inside the continuous floating-point domain
  const ticks = useMemo(() => {
    if (totalSlots === 0) return [];
    const span = Math.max(1, vp.viewEnd - vp.viewStart);
    const step = span <= 8 ? 1 : span <= 16 ? 2 : span <= 32 ? 3 : span <= 72 ? 6 : 12;
    const firstTick = Math.ceil(vp.viewStart / step) * step;
    const res: number[] = [];
    for (let t = firstTick; t <= vp.viewEnd + 0.001; t += step) {
      if (t >= 0 && t < totalSlots) res.push(t);
    }
    return res;
  }, [vp.viewStart, vp.viewEnd, totalSlots]);

  const firstIdx = Math.max(0, Math.min(totalSlots - 1, Math.round(vp.viewStart)));
  const lastIdx = Math.max(0, Math.min(totalSlots - 1, Math.round(vp.viewEnd)));
  const observedInWindow = useMemo(() => {
    let cnt = 0;
    for (let i = firstIdx; i <= lastIdx; i++) {
      if (allSlots[i]?.hasData) cnt++;
    }
    return cnt;
  }, [allSlots, firstIdx, lastIdx]);
  const totalObserved = useMemo(() => allSlots.filter((s) => s.hasData).length, [allSlots]);

  const rangeTitle =
    totalSlots === 0
      ? "нет данных"
      : effectiveAxisMode === "chrono"
        ? `${allSlots[firstIdx]?.label ?? ""} — ${allSlots[lastIdx]?.label ?? ""}`
        : `${String(allSlots[firstIdx]?.local_hour ?? 0).padStart(2, "0")}:00–${String(allSlots[lastIdx]?.local_hour ?? 23).padStart(2, "0")}:59`;

  const stepSize = Math.max(1, Math.round(vp.visibleCount / 3));

  return (
    <div className="m3e-card p-5 xl:col-span-2">
      {/* Header Row */}
      <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-1.5">
            <h2 className="text-[15px] font-bold tracking-tight text-[#0D1626]">
              Почасовая динамика сети ({rangeTitle})
            </h2>
            <InfoPopover
              align="left"
              title="Как читать почасовой график"
              description="В режиме «Хронология» часы идут подряд по датам (включая переход 23:00 → 00:00 через полночь), а в режиме «Сутки (24ч)» показан профиль 00:00–23:59. Часы без телеметрии отображаются как честные разрывы, без искусственного соединения линией."
              formula="Зазор = Факт. ожидание (AWT) − Плановое ожидание (SWT) = EWT"
            />
          </div>
          <p className="mt-0.5 text-xs text-[#4A5872]">
            {pulseView === "wait"
              ? "Среднее время ожидания на остановке по часам: факт против планового расписания"
              : "Доля «паровозиков» и разрывов по часам вместе с процентом рейсов по графику"}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {hasTimeline && (
            <div className="m3e-segmented" role="group" aria-label="Режим оси времени">
              <button
                type="button"
                data-active={effectiveAxisMode === "chrono"}
                onClick={() => setAxisMode("chrono")}
                className="m3e-segmented-btn"
              >
                Хронология
              </button>
              <button
                type="button"
                data-active={effectiveAxisMode === "day24"}
                onClick={() => setAxisMode("day24")}
                className="m3e-segmented-btn"
              >
                Сутки (24ч)
              </button>
            </div>
          )}

          <div className="m3e-segmented" role="group" aria-label="Метрика графика">
            <button
              type="button"
              data-active={pulseView === "wait"}
              onClick={() => setPulseView("wait")}
              className="m3e-segmented-btn"
            >
              Время ожидания
            </button>
            <button
              type="button"
              data-active={pulseView === "anomalies"}
              onClick={() => setPulseView("anomalies")}
              className="m3e-segmented-btn"
            >
              Сбои графика (%)
            </button>
          </div>
        </div>
      </div>

      {/* Zoom & Time Navigation Bar */}
      {totalSlots > 0 && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-2xl bg-[#F2F6FC] px-3 py-2 text-xs">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-[11px] font-semibold text-[#5B6B84]">Масштаб:</span>
            {([6, 12, 24] as const)
              .filter((h) => h < totalSlots)
              .map((h) => {
                const active = vp.visibleCount === h && vp.isZoomedOrPanned;
                return (
                  <button
                    key={h}
                    type="button"
                    onClick={() => vp.setWindowSize(h)}
                    className={`rounded-full px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                      active
                        ? "bg-[var(--hue-accent)] text-white"
                        : "bg-white text-[#384760] hover:bg-[#E7EEF9]"
                    }`}
                  >
                    {h} ч
                  </button>
                );
              })}
            <button
              type="button"
              onClick={() => vp.setWindowSize("all")}
              className={`rounded-full px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                !vp.isZoomedOrPanned
                  ? "bg-[var(--hue-accent)] text-white"
                  : "bg-white text-[#384760] hover:bg-[#E7EEF9]"
              }`}
            >
              Весь ({totalSlots} ч)
            </button>

            <div className="ml-1 inline-flex items-center gap-1">
              <button
                type="button"
                onClick={() => vp.zoomBy(0.68)}
                disabled={vp.viewEnd - vp.viewStart <= vp.effMinSpan + 0.05}
                title="Приблизить (Ctrl + колёсико)"
                className="rounded-full bg-white p-1 text-[#384760] transition-colors hover:bg-[#E7EEF9] disabled:opacity-40"
              >
                <ZoomIn className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                onClick={() => vp.zoomBy(1.45)}
                disabled={!vp.isZoomedOrPanned}
                title="Отдалить"
                className="rounded-full bg-white p-1 text-[#384760] transition-colors hover:bg-[#E7EEF9] disabled:opacity-40"
              >
                <ZoomOut className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => vp.panBy(-stepSize)}
              disabled={vp.viewStart <= 0.02}
              title="Сдвинуться назад по времени"
              className="inline-flex items-center gap-0.5 rounded-full bg-white px-2 py-1 text-[11px] font-semibold text-[#384760] transition-colors hover:bg-[#E7EEF9] disabled:opacity-40"
            >
              <ChevronLeft className="h-3.5 w-3.5" /> Раньше
            </button>
            <button
              type="button"
              onClick={() => vp.panBy(stepSize)}
              disabled={vp.viewEnd >= vp.maxIdx - 0.02}
              title="Сдвинуться вперёд по времени"
              className="inline-flex items-center gap-0.5 rounded-full bg-white px-2 py-1 text-[11px] font-semibold text-[#384760] transition-colors hover:bg-[#E7EEF9] disabled:opacity-40"
            >
              Позже <ChevronRight className="h-3.5 w-3.5" />
            </button>
            {vp.isZoomedOrPanned && (
              <button
                type="button"
                onClick={() => vp.setWindowSize("all")}
                title="Сбросить масштаб"
                className="inline-flex items-center gap-1 rounded-full bg-white px-2 py-1 text-[11px] font-semibold text-[var(--hue-accent)] transition-colors hover:bg-[var(--hue-container)]"
              >
                <RotateCcw className="h-3 w-3" />
              </button>
            )}
          </div>
        </div>
      )}

      {/* Legend + Honest Coverage Counter */}
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-[11px] text-[#5B6B84]">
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
        <span className="text-[11px] text-[#5B6B84]">
          В окне: <b className="font-mono-num text-[#0D1626]">{observedInWindow}</b> из{" "}
          <span className="font-mono-num">{vp.visibleCount}</span>{" "}
          {pluralRu(vp.visibleCount, "часа", "часов", "часов")} с данными (всего {totalObserved} ч)
        </span>
      </div>

      {/* Main Chart Area */}
      {totalObserved === 0 ? (
        <div className="flex h-[265px] items-center justify-center rounded-2xl border border-dashed border-[#0D1626]/12 text-xs text-[#6B7A94]">
          Нет почасовых наблюдений для выбранных фильтров
        </div>
      ) : (
        <>
          <div
            ref={vp.chartBoxRef}
            onPointerDown={vp.onChartPointerDown}
            onPointerMove={vp.onChartPointerMove}
            onPointerUp={vp.onChartPointerUp}
            onPointerCancel={vp.onChartPointerUp}
            onWheel={vp.onChartWheel}
            className={`h-[265px] w-full select-none ${
              vp.isZoomedOrPanned ? (vp.isDragging ? "cursor-grabbing" : "cursor-grab") : ""
            }`}
          >
            <ResponsiveContainer width="100%" height="100%">
              {pulseView === "wait" ? (
                <ComposedChart data={allSlots} margin={{ top: 8, right: 16, left: -4, bottom: 0 }}>
                  <defs>
                    <linearGradient id="awtGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#2563EB" stopOpacity={0.2} />
                      <stop offset="95%" stopColor="#2563EB" stopOpacity={0.02} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                  <XAxis
                    type="number"
                    dataKey="idx"
                    domain={[vp.viewStart - 0.35, vp.viewEnd + 0.35]}
                    ticks={ticks}
                    allowDataOverflow
                    tickFormatter={(v: number) => allSlots[Math.round(v)]?.shortTick ?? ""}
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
                      borderRadius: "14px",
                      border: "1px solid #E2E8F0",
                      boxShadow: "0 10px 24px rgba(15,23,42,0.12)",
                      fontSize: "12px",
                    }}
                    labelFormatter={(_label, payload) => {
                      const row = payload?.[0]?.payload as ChartSlot | undefined;
                      if (!row) return "";
                      if (!row.hasData) return `${row.tooltipTitle} · нет наблюдений`;
                      return `${row.tooltipTitle} · ${fmtInt(row.valid_headways_cnt)} интервалов`;
                    }}
                    formatter={(value: number, name: string) => {
                      const labels: Record<string, string> = {
                        awt_min: "Фактическое ожидание",
                        swt_min: "Ожидание по расписанию",
                        ewt_min: "Лишнее ожидание (EWT)",
                      };
                      return [
                        `${name === "ewt_min" ? fmtSigned(value, 2) : value.toFixed(2)} мин`,
                        labels[name] ?? name,
                      ];
                    }}
                  />
                  <Area
                    type="monotone"
                    dataKey="awt_min"
                    connectNulls={false}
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
                    connectNulls={false}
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
                    radius={[4, 4, 0, 0]}
                    barSize={vp.visibleCount > 20 ? 10 : 16}
                    name="ewt_min"
                    isAnimationActive={false}
                  />
                </ComposedChart>
              ) : (
                <ComposedChart data={allSlots} margin={{ top: 8, right: 16, left: -10, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                  <XAxis
                    type="number"
                    dataKey="idx"
                    domain={[vp.viewStart - 0.35, vp.viewEnd + 0.35]}
                    ticks={ticks}
                    allowDataOverflow
                    tickFormatter={(v: number) => allSlots[Math.round(v)]?.shortTick ?? ""}
                    tick={{ fontSize: 11, fill: "#64748B" }}
                    axisLine={{ stroke: "#CBD5E1" }}
                    tickLine={false}
                  />
                  <YAxis tick={{ fontSize: 11, fill: "#64748B" }} axisLine={false} tickLine={false} unit="%" />
                  <Tooltip
                    contentStyle={{
                      borderRadius: "14px",
                      border: "1px solid #E2E8F0",
                      boxShadow: "0 10px 24px rgba(15,23,42,0.12)",
                      fontSize: "12px",
                    }}
                    labelFormatter={(_label, payload) => {
                      const row = payload?.[0]?.payload as ChartSlot | undefined;
                      if (!row) return "";
                      if (!row.hasData) return `${row.tooltipTitle} · нет наблюдений`;
                      return `${row.tooltipTitle} · ${fmtInt(row.valid_headways_cnt)} интервалов`;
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
                  <Bar
                    dataKey="bunching_rate_pct"
                    stackId="a"
                    fill="#DC2626"
                    barSize={vp.visibleCount > 20 ? 10 : 16}
                    name="bunching_rate_pct"
                    isAnimationActive={false}
                  />
                  <Bar
                    dataKey="gap_rate_pct"
                    stackId="a"
                    fill="#F59E0B"
                    radius={[4, 4, 0, 0]}
                    barSize={vp.visibleCount > 20 ? 10 : 16}
                    name="gap_rate_pct"
                    isAnimationActive={false}
                  />
                  <Line
                    type="monotone"
                    dataKey="headway_adherence_pct"
                    connectNulls={false}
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

          {/* Interactive Timeline Minimap / Scrubber */}
          {totalSlots > 1 && (
            <div className="mt-3 space-y-1">
              <div
                ref={vp.minimapRef}
                onClick={vp.onMinimapClick}
                className="relative h-7 w-full cursor-pointer overflow-hidden rounded-full bg-[#EDF2FA] px-1.5"
                title="Кликните или перетащите выделенное окно для перемещения по времени"
              >
                <div className="pointer-events-none flex h-full w-full items-center gap-[2px]">
                  {allSlots.map((slot) => (
                    <div
                      key={slot.key}
                      className="h-3 flex-1 rounded-full"
                      style={{
                        backgroundColor: slot.hasData ? "rgba(26, 86, 219, 0.34)" : "rgba(13, 22, 38, 0.06)",
                      }}
                    />
                  ))}
                </div>

                <div
                  onPointerDown={vp.onThumbPointerDown}
                  onPointerMove={vp.onThumbPointerMove}
                  onPointerUp={vp.onThumbPointerUp}
                  onPointerCancel={vp.onThumbPointerUp}
                  style={{
                    left: `${Math.min(100 - vp.thumbWidthPct, vp.thumbLeftPct)}%`,
                    width: `${vp.thumbWidthPct}%`,
                  }}
                  className="absolute top-0.5 bottom-0.5 cursor-grab rounded-full border-2 border-[var(--hue-accent)] bg-[var(--hue-accent)]/15 shadow-xs active:cursor-grabbing"
                />
              </div>
              <div className="flex items-center justify-between px-1 text-[10px] text-[#6B7A94]">
                <span>{allSlots[0]?.label}</span>
                <span className="hidden sm:inline">
                  Тяните окно на шкале или график (при приближении) · Ctrl + колёсико — масштаб
                </span>
                <span>{allSlots[allSlots.length - 1]?.label}</span>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
