import type { BottleneckClass, ReliabilityGrade, RiskTier, TransportMode } from "../types/api";
import { BOTTLENECK_CLASS_META, getModeMeta, GRADE_STYLE, RISK_TIER_META } from "../lib/format";

export function ModeBadge({ mode, compact = false }: { mode: TransportMode | string; compact?: boolean }) {
  const m = getModeMeta(mode);
  return (
    <span
      className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-0.5 text-xs font-semibold ${m.bg} ${m.border} ${m.text}`}
    >
      <span className="h-1.5 w-1.5 rounded-full" style={{ backgroundColor: m.color }} />
      {compact ? m.short : m.label}
    </span>
  );
}

export function RoutePill({
  shortName,
  mode,
  color,
}: {
  shortName: string;
  mode: TransportMode | string;
  color?: string | null;
}) {
  const m = getModeMeta(mode);
  const bgColor = color ? `#${color.replace(/^#/, "")}` : m.color;
  return (
    <span
      className="font-mono-num inline-flex min-w-[2.6rem] items-center justify-center rounded-full px-2.5 py-0.5 text-xs font-bold text-white shadow-[0_2px_6px_rgba(13,22,38,0.12)]"
      style={{ backgroundColor: bgColor }}
    >
      {shortName}
    </span>
  );
}

export function GradeBadge({ grade, score }: { grade: ReliabilityGrade; score?: number }) {
  const st = GRADE_STYLE[grade] ?? GRADE_STYLE.C;
  return (
    <span
      className={`font-mono-num inline-flex items-center gap-1 whitespace-nowrap rounded-full border px-2.5 py-0.5 text-xs font-bold ${st.bg} ${st.border} ${st.text}`}
    >
      <span>{grade}</span>
      {score !== undefined && <span className="opacity-80">· {score.toFixed(1)}</span>}
    </span>
  );
}

export function BottleneckClassBadge({ cls }: { cls: BottleneckClass }) {
  const meta = BOTTLENECK_CLASS_META[cls] ?? BOTTLENECK_CLASS_META.moderate_slowdown;
  return (
    <span
      className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-0.5 text-xs font-semibold ${meta.bg} ${meta.border} ${meta.text}`}
    >
      <span className="h-1.5 w-1.5 rounded-full" style={{ backgroundColor: meta.hex }} />
      {meta.label}
    </span>
  );
}

export function RiskTierBadge({ tier }: { tier: RiskTier }) {
  const meta = RISK_TIER_META[tier] ?? RISK_TIER_META.medium;
  return (
    <span
      className={`inline-flex items-center whitespace-nowrap rounded-full border px-2.5 py-0.5 text-xs font-semibold ${meta.bg} ${meta.border} ${meta.text}`}
    >
      {meta.label}
    </span>
  );
}

export function ConfidenceDot({ level }: { level: "high" | "medium" | "low" }) {
  const cfg = {
    high: { color: "bg-[#0B875B]", label: "Высокая выборка (≥50 интервалов)" },
    medium: { color: "bg-amber-400", label: "Средняя выборка (15–49 интервалов)" },
    low: { color: "bg-slate-300", label: "Малая выборка (<15 интервалов)" },
  }[level];
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-slate-500" title={cfg.label}>
      <span className={`h-2 w-2 rounded-full ${cfg.color}`} />
      <span className="sr-only">{cfg.label}</span>
    </span>
  );
}
