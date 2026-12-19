import {
  Activity,
  ExternalLink,
  Gauge,
  MapPin,
  Route,
  ShieldCheck,
  X,
} from "lucide-react";
import type { CityInfo, DataSourceMeta } from "../types/api";
import { cityDisplayRu, fmtInt, pluralRu } from "../lib/format";

export type NavSection = "overview" | "routes" | "bottlenecks" | "location" | "carriers";

interface SidebarProps {
  activeSection: NavSection;
  onSelectSection: (s: NavSection) => void;
  cities: CityInfo[];
  activeCityId: string;
  onSelectCity: (cityId: string) => void;
  dataSource: DataSourceMeta | null;
  mobileOpen: boolean;
  onCloseMobile: () => void;
}

const NAV_ITEMS: { id: NavSection; label: string; desc: string; icon: typeof Activity }[] = [
  { id: "overview", label: "Обзор сети", desc: "Ожидание, интервалы и тренды", icon: Activity },
  { id: "routes", label: "Маршруты", desc: "Рейтинг, карты и разбор рейсов", icon: Route },
  { id: "bottlenecks", label: "Узкие перегоны", desc: "Карта пробок и скоростей", icon: Gauge },
  { id: "location", label: "Оценка локации", desc: "Доступность точки на карте", icon: MapPin },
  { id: "carriers", label: "Перевозчики и DWH", desc: "Контракты (SLA) и данные", icon: ShieldCheck },
];

export function Sidebar({
  activeSection,
  onSelectSection,
  cities,
  activeCityId,
  onSelectCity,
  dataSource,
  mobileOpen,
  onCloseMobile,
}: SidebarProps) {
  const catalogLabel =
    dataSource?.catalog && dataSource?.schema_name
      ? `${dataSource.catalog}.${dataSource.schema_name}`
      : "iceberg.dwh";

  const content = (
    <aside className="flex h-full w-64 flex-col border-r border-slate-200 bg-white">
      {/* Brand */}
      <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-blue-600 text-white shadow-xs">
            <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="2.2">
              <path d="M3 12h4l2.5-6 4 12 2.5-6H21" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </div>
          <div>
            <div className="text-sm font-bold tracking-tight text-slate-900">TransitPulse</div>
            <div className="text-[11px] font-medium text-slate-400">Transit Lakehouse BI</div>
          </div>
        </div>
        <button
          type="button"
          onClick={onCloseMobile}
          className="rounded-md p-1 text-slate-400 hover:bg-slate-100 lg:hidden"
          aria-label="Закрыть меню"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* Multi-City Switcher */}
      <div className="border-b border-slate-100 p-4">
        <div className="mb-2 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">
          Агломерация
        </div>
        <div className="grid grid-cols-1 gap-1.5">
          {cities.map((c) => {
            const active = c.city_id === activeCityId;
            return (
              <button
                key={c.city_id}
                type="button"
                onClick={() => {
                  onSelectCity(c.city_id);
                  onCloseMobile();
                }}
                className={`flex items-center justify-between rounded-lg border px-3 py-2 text-left transition-all ${
                  active
                    ? "border-blue-200 bg-blue-50/80 text-blue-900 shadow-2xs"
                    : "border-transparent bg-slate-50/70 text-slate-700 hover:border-slate-200 hover:bg-white"
                }`}
              >
                <div className="min-w-0">
                  <div className="truncate text-xs font-semibold">
                    {cityDisplayRu(c.city_id, c.display_name)}
                  </div>
                  <div className="mt-0.5 text-[11px] text-slate-500">
                    {fmtInt(c.stops_cnt)} активн. ост. · {c.modes.length} {pluralRu(c.modes.length, "вид", "вида", "видов")}
                  </div>
                </div>
                <span
                  className={`font-mono-num rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase ${
                    active ? "bg-blue-600 text-white" : "bg-slate-200/70 text-slate-600"
                  }`}
                >
                  {c.city_id}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Navigation */}
      <nav className="flex-1 space-y-1 overflow-y-auto p-3" aria-label="Разделы аналитики">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const active = activeSection === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => {
                onSelectSection(item.id);
                onCloseMobile();
              }}
              className={`group flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left transition-all ${
                active
                  ? "bg-slate-900 text-white shadow-xs"
                  : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
              }`}
            >
              <Icon
                className={`h-4 w-4 flex-shrink-0 ${
                  active ? "text-blue-400" : "text-slate-400 group-hover:text-slate-600"
                }`}
              />
              <div className="min-w-0">
                <div className="truncate text-xs font-semibold">{item.label}</div>
                <div
                  className={`truncate text-[11px] ${
                    active ? "text-slate-300" : "text-slate-400"
                  }`}
                >
                  {item.desc}
                </div>
              </div>
            </button>
          );
        })}
      </nav>

      {/* Live Trino Data Source & OpenAPI footer */}
      <div className="border-t border-slate-100 p-3.5">
        <div
          className="rounded-lg border border-emerald-200 bg-emerald-50/70 p-2.5 text-[11px] text-emerald-900"
          title={dataSource?.label ?? "Live Lakehouse · Trino Iceberg"}
        >
          <div className="flex items-center gap-1.5 font-semibold">
            <span className="h-2 w-2 animate-pulse rounded-full bg-emerald-500" />
            <span>Live · Trino Iceberg</span>
          </div>
          <p className="mt-1 leading-snug opacity-80">
            Реальные витрины DWH (<span className="font-mono-num">{catalogLabel}</span>)
          </p>
        </div>

        <a
          href="/api/docs"
          target="_blank"
          rel="noreferrer"
          className="mt-2 flex items-center justify-between rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-[11px] font-medium text-slate-600 transition-colors hover:border-slate-300 hover:bg-white hover:text-slate-900"
        >
          <span>OpenAPI / Swagger</span>
          <ExternalLink className="h-3 w-3 text-slate-400" />
        </a>
      </div>
    </aside>
  );

  return (
    <>
      <div className="hidden lg:fixed lg:inset-y-0 lg:left-0 lg:z-30 lg:block">{content}</div>
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-slate-900/40 backdrop-blur-[1px]"
            onClick={onCloseMobile}
            aria-hidden="true"
          />
          <div className="relative z-10 h-full">{content}</div>
        </div>
      )}
    </>
  );
}
