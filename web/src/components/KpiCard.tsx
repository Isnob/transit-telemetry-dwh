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

const ACCENT_DOT: Record<NonNullable<KpiCardProps["accent"]>, string> = {
  default: "bg-slate-400",
  emerald: "bg-[#0B875B]",
  amber: "bg-[#D97706]",
  red: "bg-[#D93025]",
  blue: "bg-[#1A56DB]",
};

const ACCENT_SURFACE: Record<NonNullable<KpiCardProps["accent"]>, string> = {
  default: "bg-white",
  emerald: "bg-gradient-to-br from-white via-white to-[#ECFBF3]/70",
  amber: "bg-gradient-to-br from-white via-white to-[#FEF6E7]/75",
  red: "bg-gradient-to-br from-white via-white to-[#FDEEEC]/75",
  blue: "bg-gradient-to-br from-white via-white to-[#EDF4FF]/80",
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
    <div
      className={`m3e-card m3e-card-interactive relative flex flex-col justify-between p-5 ${ACCENT_SURFACE[accent]}`}
    >
      <div className="flex items-start justify-between gap-2">
        <span className="inline-flex items-center gap-2 text-[11px] font-semibold tracking-wide text-[#4A5872] uppercase">
          <span className={`h-2 w-2 rounded-full ${ACCENT_DOT[accent]}`} />
          <span>{label}</span>
        </span>
        {help && (
          <InfoPopover
            title={label}
            description={help.description}
            formula={help.formula}
            benchmark={help.benchmark}
          />
        )}
      </div>

      <div className="mt-3 flex items-baseline gap-1.5">
        <span className="font-mono-num text-[28px] leading-none font-bold tracking-tight text-[#0D1626]">
          {value}
        </span>
        {unit && <span className="text-sm font-semibold text-[#5B6B85]">{unit}</span>}
        {badge && <div className="ml-auto">{badge}</div>}
      </div>

      {subtitle && <p className="mt-3 text-xs leading-relaxed text-[#5B6B85]">{subtitle}</p>}
    </div>
  );
}
