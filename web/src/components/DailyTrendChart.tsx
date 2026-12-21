import { useMemo } from "react";
import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  ChevronLeft,
  ChevronRight,
  RotateCcw,
  TrendingUp,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { fmtInt, fmtShortDate, fmtSigned, pluralRu } from "../lib/format";
import { useSmoothViewport } from "../lib/useSmoothViewport";
import type { DailyTrendPoint } from "../types/api";
import { InfoPopover } from "./InfoPopover";

interface DailySlot {
  idx: number;
  service_date: string;
  shortDate: string;
  day_type: "weekday" | "weekend";
  hasData: boolean;
  reliability_score: number | null;
  ewt_min: number | null;
  completed_trips_cnt: number;
  valid_headways_cnt: number;
}

interface DailyTrendChartProps {
  dailyTrend: DailyTrendPoint[];
}

function parseUtcDay(dateStr: string): number {
  const [y, m, d] = dateStr.split("-").map(Number);
  return Date.UTC(y, (m || 1) - 1, d || 1);
}

function formatUtcDay(ms: number): { dateStr: string; dayType: "weekday" | "weekend" } {
  const dt = new Date(ms);
  const y = dt.getUTCFullYear();
  const m = String(dt.getUTCMonth() + 1).padStart(2, "0");
  const d = String(dt.getUTCDate()).padStart(2, "0");
  const dow = dt.getUTCDay();
  return {
    dateStr: `${y}-${m}-${d}`,
    dayType: dow === 0 || dow === 6 ? "weekend" : "weekday",
  };
}

function buildDailySlots(trend: DailyTrendPoint[]): DailySlot[] {
  if (trend.length === 0) return [];
  const byDate = new Map<string, DailyTrendPoint>();
  let minMs = Infinity;
  let maxMs = -Infinity;
  for (const pt of trend) {
    const ms = parseUtcDay(pt.service_date);
    if (ms < minMs) minMs = ms;
    if (ms > maxMs) maxMs = ms;
    byDate.set(pt.service_date, pt);
  }

  const dayMs = 86_400_000;
  const slots: DailySlot[] = [];
  let idx = 0;
  for (let ms = minMs; ms <= maxMs; ms += dayMs) {
    const { dateStr, dayType } = formatUtcDay(ms);
    const pt = byDate.get(dateStr);
    slots.push({
      idx,
      service_date: dateStr,
      shortDate: fmtShortDate(dateStr),
      day_type: pt?.day_type ?? dayType,
      hasData: Boolean(pt),
      reliability_score: pt ? pt.reliability_score : null,
      ewt_min: pt ? pt.ewt_min : null,
      completed_trips_cnt: pt?.completed_trips_cnt ?? 0,
      valid_headways_cnt: pt?.valid_headways_cnt ?? 0,
    });
    idx += 1;
  }
  return slots;
}

const MIN_WINDOW = 2;

export function DailyTrendChart({ dailyTrend }: DailyTrendChartProps) {
  const allSlots = useMemo(() => buildDailySlots(dailyTrend), [dailyTrend]);
  const totalSlots = allSlots.length;
  const observedDaysTotal = dailyTrend.length;

  const vp = useSmoothViewport({
    totalSlots,
    minWindow: MIN_WINDOW,
    defaultWindow: totalSlots > 30 ? 14 : "all",
    resetKey: `${allSlots[0]?.service_date ?? ""}:${allSlots[totalSlots - 1]?.service_date ?? ""}`,
  });

  const ticks = useMemo(() => {
    if (totalSlots === 0) return [];
    const span = Math.max(1, vp.viewEnd - vp.viewStart);
    const step = span <= 10 ? 1 : span <= 21 ? 2 : span <= 45 ? 5 : 7;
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

  const stepSize = Math.max(1, Math.round(vp.visibleCount / 3));

  return (
    <div className="m3e-card p-5">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <TrendingUp className="h-4 w-4 text-[var(--hue-accent)]" />
          <h2 className="text-[15px] font-bold tracking-tight text-[#0D1626]">Динамика по дням наблюдений</h2>
          <span className="rounded-full bg-[var(--hue-container)] px-2.5 py-0.5 text-[11px] font-bold text-[var(--hue-on-container)]">
            {observedDaysTotal} {pluralRu(observedDaysTotal, "день", "дня", "дней")} в DWH
          </span>
          <InfoPopover
            align="left"
            title="Календарная шкала по дням"
            description="Ось X построена по всем календарным датам без сжатия: дни, когда сборщик не работал, показаны как честные разрывы. Можно приближать масштаб и сдвигать окно по времени."
          />
        </div>
        <div className="flex flex-wrap items-center gap-4 text-[11px] text-[#5B6B84]">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-blue-700" /> Индекс надёжности (0–100)
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-xs bg-amber-500/60" /> Лишнее ожидание EWT (мин)
          </span>
        </div>
      </div>

      {/* Zoom & Pan Toolbar */}
      {totalSlots > 1 && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-2xl bg-[#F2F6FC] px-3 py-2 text-xs">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-[11px] font-semibold text-[#5B6B84]">Масштаб:</span>
            {([3, 7, 14, 30] as const)
              .filter((d) => d < totalSlots)
              .map((d) => {
                const active = vp.visibleCount === d && vp.isZoomedOrPanned;
                return (
                  <button
                    key={d}
                    type="button"
                    onClick={() => vp.setWindowSize(d)}
                    className={`rounded-full px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                      active
                        ? "bg-[var(--hue-accent)] text-white"
                        : "bg-white text-[#384760] hover:bg-[#E7EEF9]"
                    }`}
                  >
                    {d} дн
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
              Весь ({totalSlots} {pluralRu(totalSlots, "день", "дня", "дней")})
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

          <div className="flex items-center gap-2">
            <span className="hidden text-[11px] text-[#5B6B84] md:inline">
              В окне: <b className="font-mono-num text-[#0D1626]">{observedInWindow}</b> из{" "}
              <span className="font-mono-num">{vp.visibleCount}</span> дн. с данными
            </span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => vp.panBy(-stepSize)}
                disabled={vp.viewStart <= 0.02}
                title="Сдвинуться назад по датам"
                className="inline-flex items-center gap-0.5 rounded-full bg-white px-2 py-1 text-[11px] font-semibold text-[#384760] transition-colors hover:bg-[#E7EEF9] disabled:opacity-40"
              >
                <ChevronLeft className="h-3.5 w-3.5" /> Раньше
              </button>
              <button
                type="button"
                onClick={() => vp.panBy(stepSize)}
                disabled={vp.viewEnd >= vp.maxIdx - 0.02}
                title="Сдвинуться вперёд по датам"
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
        </div>
      )}

      {totalSlots === 0 ? (
        <div className="flex h-[180px] items-center justify-center rounded-2xl border border-dashed border-[#0D1626]/12 text-xs text-[#6B7A94]">
          Нет дневных срезов для выбранных фильтров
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
            className={`h-[215px] w-full select-none ${
              vp.isZoomedOrPanned ? (vp.isDragging ? "cursor-grabbing" : "cursor-grab") : ""
            }`}
          >
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={allSlots} margin={{ top: 14, right: 12, left: -10, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                <XAxis
                  type="number"
                  dataKey="idx"
                  domain={[vp.viewStart - 0.35, vp.viewEnd + 0.35]}
                  ticks={ticks}
                  allowDataOverflow
                  tickFormatter={(v: number) => allSlots[Math.round(v)]?.shortDate ?? ""}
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
                    borderRadius: "14px",
                    border: "1px solid #E2E8F0",
                    boxShadow: "0 10px 24px rgba(15,23,42,0.12)",
                    fontSize: "12px",
                  }}
                  labelFormatter={(_dt, payload) => {
                    const row = payload?.[0]?.payload as DailySlot | undefined;
                    if (!row) return "";
                    const dayTag = row.day_type === "weekend" ? "выходной" : "будни";
                    if (!row.hasData) return `${row.shortDate} (${dayTag}) · нет наблюдений`;
                    const partialNote = row.valid_headways_cnt < 100 ? " · неполные сутки" : "";
                    return `${row.shortDate} (${dayTag}) · ${fmtInt(row.completed_trips_cnt)} рейсов${partialNote}`;
                  }}
                  formatter={(value: number, name: string) => {
                    if (name === "reliability_score") return [`${value.toFixed(1)} / 100`, "Индекс надёжности"];
                    if (name === "ewt_min") return [`${fmtSigned(value, 2)} мин`, "Лишнее ожидание (EWT)"];
                    return [value, name];
                  }}
                />
                <Bar
                  yAxisId="right"
                  dataKey="ewt_min"
                  fill="#F59E0B"
                  opacity={0.55}
                  barSize={vp.visibleCount > 14 ? 14 : 28}
                  radius={[5, 5, 0, 0]}
                  isAnimationActive={false}
                />
                <Line
                  yAxisId="left"
                  type="monotone"
                  dataKey="reliability_score"
                  connectNulls={false}
                  stroke="#1D4ED8"
                  strokeWidth={2.4}
                  dot={{ r: 4.5, fill: "#1D4ED8", stroke: "#FFFFFF", strokeWidth: 1.5 }}
                  activeDot={{ r: 6 }}
                  isAnimationActive={false}
                />
              </ComposedChart>
            </ResponsiveContainer>
          </div>

          {totalSlots > 1 && (
            <div className="mt-3 space-y-1">
              <div
                ref={vp.minimapRef}
                onClick={vp.onMinimapClick}
                className="relative h-6 w-full cursor-pointer overflow-hidden rounded-full bg-[#EDF2FA] px-1.5"
                title="Кликните или перетащите выделенное окно для перемещения по датам"
              >
                <div className="pointer-events-none flex h-full w-full items-center gap-[3px]">
                  {allSlots.map((slot) => (
                    <div
                      key={slot.service_date}
                      className="h-2.5 flex-1 rounded-full"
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
                <span>{allSlots[0]?.shortDate}</span>
                <span className="hidden sm:inline">
                  Тяните окно на шкале или график (при приближении) · Ctrl + колёсико — масштаб
                </span>
                <span>{allSlots[allSlots.length - 1]?.shortDate}</span>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
