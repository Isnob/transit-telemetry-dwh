import type { ReactNode } from "react";
import { InfoPopover } from "./InfoPopover";

interface KpiCardProps {
  label: string;
  value: string;
  unit?: string;
  subtitle?: string;
  badge?: ReactNode;
  help?: {
    description: string;
    formula?: string;
    benchmark?: string;
  };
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
  help,
  accent = "default",
}: KpiCardProps) {
  return (
    <div className="relative flex flex-col justify-between rounded-xl border border-slate-200/90 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)] transition-shadow hover:shadow-[0_4px_12px_rgba(15,23,42,0.06)]">
      <div className={`absolute inset-x-0 top-0 h-[3px] rounded-t-xl ${ACCENT_TOP[accent]}`} />
      <div className="flex items-start justify-between gap-2">
        <span className="text-[11px] font-semibold tracking-wide text-slate-500 uppercase">{label}</span>
        {help && (
          <InfoPopover
            title={label}
            description={help.description}
            formula={help.formula}
            benchmark={help.benchmark}
          />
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
