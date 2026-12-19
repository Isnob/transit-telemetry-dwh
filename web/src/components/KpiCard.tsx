import { Info } from "lucide-react";
import type { ReactNode } from "react";

interface KpiCardProps {
  label: string;
  value: string;
  unit?: string;
  subtitle?: string;
  badge?: ReactNode;
  formulaHint?: string;
  accent?: "default" | "emerald" | "amber" | "red" | "blue";
}

const ACCENT_TOP: Record<NonNullable<KpiCardProps["accent"]>, string> = {
  default: "bg-slate-200",
  emerald: "bg-emerald-500",
  amber: "bg-amber-500",
  red: "bg-red-500",
  blue: "bg-blue-600",
};

export function KpiCard({
  label,
  value,
  unit,
  subtitle,
  badge,
  formulaHint,
  accent = "default",
}: KpiCardProps) {
  return (
    <div className="group relative flex flex-col justify-between overflow-hidden rounded-xl border border-slate-200/90 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)] transition-shadow hover:shadow-[0_4px_12px_rgba(15,23,42,0.06)]">
      <div className={`absolute inset-x-0 top-0 h-[3px] ${ACCENT_TOP[accent]}`} />
      <div className="flex items-start justify-between gap-2">
        <span className="text-xs font-medium tracking-wide text-slate-500 uppercase">{label}</span>
        {formulaHint && (
          <div className="relative flex-shrink-0">
            <button
              type="button"
              aria-label={`Формула: ${label}`}
              className="rounded p-0.5 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-600"
              title={formulaHint}
            >
              <Info className="h-3.5 w-3.5" />
            </button>
          </div>
        )}
      </div>

      <div className="mt-2.5 flex items-baseline gap-1.5">
        <span className="font-mono-num text-2xl font-bold tracking-tight text-slate-900">{value}</span>
        {unit && <span className="text-sm font-medium text-slate-500">{unit}</span>}
        {badge && <div className="ml-auto">{badge}</div>}
      </div>

      {subtitle && <p className="mt-2 text-xs leading-relaxed text-slate-500">{subtitle}</p>}
    </div>
  );
}
