import type { BottleneckClass, ReliabilityGrade, RiskTier, TransportMode } from "../types/api";

export const MODE_META: Record<
  string,
  { label: string; short: string; color: string; bg: string; border: string; text: string }
> = {
  tram: {
    label: "Трамвай",
    short: "Трам",
    color: "#DC2626",
    bg: "bg-red-50",
    border: "border-red-200",
    text: "text-red-700",
  },
  trolley: {
    label: "Троллейбус",
    short: "Трол",
    color: "#0D9488",
    bg: "bg-teal-50",
    border: "border-teal-200",
    text: "text-teal-700",
  },
  bus: {
    label: "Автобус",
    short: "Авт",
    color: "#2563EB",
    bg: "bg-blue-50",
    border: "border-blue-200",
    text: "text-blue-700",
  },
  metro: {
    label: "Метро",
    short: "Метро",
    color: "#7C3AED",
    bg: "bg-violet-50",
    border: "border-violet-200",
    text: "text-violet-700",
  },
  rail: {
    label: "Железная дорога",
    short: "ЖД",
    color: "#4F46E5",
    bg: "bg-indigo-50",
    border: "border-indigo-200",
    text: "text-indigo-700",
  },
  ferry: {
    label: "Водный транспорт",
    short: "Паром",
    color: "#0284C7",
    bg: "bg-sky-50",
    border: "border-sky-200",
    text: "text-sky-700",
  },
  other: {
    label: "Прочее",
    short: "Пр.",
    color: "#64748B",
    bg: "bg-slate-100",
    border: "border-slate-200",
    text: "text-slate-700",
  },
};

export function getModeMeta(mode: TransportMode | string) {
  return MODE_META[mode] ?? MODE_META.other;
}

export const GRADE_STYLE: Record<ReliabilityGrade, { bg: string; text: string; border: string; hex: string }> = {
  A: { bg: "bg-emerald-50", text: "text-emerald-700", border: "border-emerald-200", hex: "#059669" },
  B: { bg: "bg-sky-50", text: "text-sky-700", border: "border-sky-200", hex: "#0284C7" },
  C: { bg: "bg-amber-50", text: "text-amber-700", border: "border-amber-200", hex: "#D97706" },
  D: { bg: "bg-orange-50", text: "text-orange-700", border: "border-orange-200", hex: "#EA580C" },
  F: { bg: "bg-red-50", text: "text-red-700", border: "border-red-200", hex: "#DC2626" },
  "—": { bg: "bg-slate-100", text: "text-slate-500", border: "border-slate-200", hex: "#64748B" },
};

export const BOTTLENECK_CLASS_META: Record<
  BottleneckClass,
  { label: string; bg: string; text: string; border: string; hex: string }
> = {
  chronic_bottleneck: {
    label: "Хронический затор",
    bg: "bg-red-50",
    text: "text-red-700",
    border: "border-red-200",
    hex: "#DC2626",
  },
  erratic_congestion: {
    label: "Нестабильный узел",
    bg: "bg-orange-50",
    text: "text-orange-700",
    border: "border-orange-200",
    hex: "#EA580C",
  },
  moderate_slowdown: {
    label: "Умеренное замедление",
    bg: "bg-amber-50",
    text: "text-amber-700",
    border: "border-amber-200",
    hex: "#D97706",
  },
  free_flow: {
    label: "Свободный поток",
    bg: "bg-emerald-50",
    text: "text-emerald-700",
    border: "border-emerald-200",
    hex: "#059669",
  },
};

export const RISK_TIER_META: Record<RiskTier, { label: string; bg: string; text: string; border: string }> = {
  low: { label: "В норме SLA", bg: "bg-emerald-50", text: "text-emerald-700", border: "border-emerald-200" },
  medium: { label: "Умеренный риск", bg: "bg-amber-50", text: "text-amber-700", border: "border-amber-200" },
  high: { label: "Высокий риск", bg: "bg-orange-50", text: "text-orange-700", border: "border-orange-200" },
  critical: { label: "Критический риск", bg: "bg-red-50", text: "text-red-700", border: "border-red-200" },
};

export function speedToColor(speedKmh: number): string {
  if (speedKmh < 8.5) return "#DC2626";
  if (speedKmh < 12.0) return "#EA580C";
  if (speedKmh < 16.0) return "#D97706";
  if (speedKmh < 20.0) return "#0284C7";
  return "#059669";
}

export function ttiToColor(tti: number): string {
  if (tti >= 2.2) return "#DC2626";
  if (tti >= 1.7) return "#EA580C";
  if (tti >= 1.35) return "#D97706";
  return "#059669";
}

export function btiToColor(bti: number): string {
  if (bti >= 0.55) return "#DC2626";
  if (bti >= 0.4) return "#EA580C";
  if (bti >= 0.25) return "#D97706";
  return "#059669";
}

export function fmtNum(val: number | null | undefined, digits = 1): string {
  if (val === null || val === undefined || Number.isNaN(val)) return "—";
  return val.toFixed(digits);
}

export function fmtPct(val: number | null | undefined, digits = 1): string {
  if (val === null || val === undefined || Number.isNaN(val)) return "—";
  return `${val.toFixed(digits)}%`;
}

export function fmtSpeed(val: number | null | undefined, digits = 1): string {
  if (val === null || val === undefined || Number.isNaN(val)) return "—";
  return `${val.toFixed(digits)} км/ч`;
}

export function formatCorridorLabel(dir: {
  destination_stop_name?: string | null;
  is_circular?: boolean;
  direction_id: number;
}): string {
  const dest = dir.destination_stop_name;
  if (dir.is_circular && dest) return `↻ ${dest} (кольцо)`;
  if (dest) return `→ ${dest}`;
  return fmtDirectionLabel(dir.direction_id);
}

export function ewtColorClass(ewt: number | null | undefined): string {
  if (ewt === null || ewt === undefined || Number.isNaN(ewt)) return "text-slate-400";
  if (ewt >= 2.0) return "text-red-700";
  if (ewt >= 1.1) return "text-amber-700";
  return "text-emerald-700";
}

export function fmtInt(val: number | null | undefined): string {
  if (val === null || val === undefined || Number.isNaN(val)) return "—";
  return new Intl.NumberFormat("ru-RU").format(Math.round(val));
}

export function fmtDec(val: number | null | undefined, digits = 1): string {
  if (val === null || val === undefined || Number.isNaN(val)) return "—";
  return new Intl.NumberFormat("ru-RU", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(val);
}

export function pluralRu(n: number, one: string, few: string, many: string): string {
  const abs = Math.abs(Math.round(n)) % 100;
  const last = abs % 10;
  if (abs >= 11 && abs <= 19) return many;
  if (last === 1) return one;
  if (last >= 2 && last <= 4) return few;
  return many;
}

export function fmtSigned(val: number | null | undefined, digits = 2, suffix = ""): string {
  if (val === null || val === undefined || Number.isNaN(val)) return "—";
  const prefix = val > 0 ? "+" : "";
  return `${prefix}${val.toFixed(digits)}${suffix}`;
}

export function fmtShortDate(iso: string): string {
  const parts = iso.split("-");
  if (parts.length !== 3) return iso;
  return `${parts[2]}.${parts[1]}`;
}

export function fmtDurationSec(sec: number | null | undefined): string {
  if (sec === null || sec === undefined || Number.isNaN(sec)) return "—";
  const rounded = Math.round(sec);
  if (rounded < 90) return `${rounded} сек`;
  return `${(rounded / 60).toFixed(1)} мин`;
}

export function fmtDirectionLabel(directionId: number): string {
  return directionId === 0 ? "Туда" : "Обратно";
}

export function cityDisplayRu(cityId: string, fallback: string): string {
  if (cityId === "spb") return "Санкт-Петербург";
  if (cityId === "tampere") return "Тампере";
  return fallback;
}

export const TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
export const TILE_ATTR = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>';

export function escapeHtml(s: string): string {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

export function wheelchairLabelRu(code: number | null | undefined): string | null {
  if (code === 1) return "Доступна для маломобильных";
  if (code === 2) return "Без пандуса";
  return null;
}
