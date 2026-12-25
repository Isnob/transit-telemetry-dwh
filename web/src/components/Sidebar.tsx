import type { MouseEvent } from "react";
import {
  Activity,
  ExternalLink,
  Gauge,
  MapPin,
  Route,
  ShieldCheck,
  Signpost,
  Sparkles,
  X,
} from "lucide-react";
import type { CityInfo, DataSourceMeta } from "../types/api";
import { cityDisplayRu, fmtInt, pluralRu } from "../lib/format";
import { type AppRouteState, type NavSection, buildUrl } from "../lib/router";

export type { NavSection };

interface SidebarProps {
  routeState: AppRouteState;
  activeSection: NavSection;
  onSelectSection: (s: NavSection) => void;
  cities: CityInfo[];
  activeCityId: string;
  onSelectCity: (cityId: string) => void;
  dataSource: DataSourceMeta | null;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  motionMode: "expressive" | "calm";
  onToggleMotionMode: () => void;
}

const NAV_ITEMS: { id: NavSection; label: string; desc: string; icon: typeof Activity }[] = [
  { id: "overview", label: "Обзор сети", desc: "Ожидание, интервалы и тренды", icon: Activity },
  { id: "routes", label: "Маршруты", desc: "Все маршруты, трассы и разбор", icon: Route },
  { id: "stops", label: "Остановки", desc: "Прибытия в час и направления", icon: Signpost },
  { id: "bottlenecks", label: "Узкие перегоны", desc: "Карта пробок и скоростей", icon: Gauge },
  { id: "location", label: "Оценка локации", desc: "Доступность точки на карте", icon: MapPin },
  { id: "carriers", label: "Перевозчики и DWH", desc: "Контракты (SLA) и данные", icon: ShieldCheck },
];

function isPlainLeftClick(e: MouseEvent<HTMLAnchorElement>): boolean {
  return e.button === 0 && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey;
}

export function Sidebar({
  routeState,
  activeSection,
  onSelectSection,
  cities,
  activeCityId,
  onSelectCity,
  dataSource,
  mobileOpen,
  onCloseMobile,
  motionMode,
  onToggleMotionMode,
}: SidebarProps) {
  const catalogLabel =
    dataSource?.catalog && dataSource?.schema_name
      ? `${dataSource.catalog}.${dataSource.schema_name}`
      : "iceberg.dwh";

  const content = (
    <aside className="flex h-full w-72 flex-col bg-[#EDF2FA] px-3.5 py-4 text-[#0D1626]">
      {/* Brand — Matte Lakehouse Strata Logo */}
      <div className="flex items-center justify-between px-2 pb-4">
        <a
          href={buildUrl({ ...routeState, section: "overview", routeId: null, directionId: null, stopId: null, search: "" })}
          onClick={(e) => {
            if (!isPlainLeftClick(e)) return;
            e.preventDefault();
            onSelectSection("overview");
            onCloseMobile();
          }}
          className="group flex items-center gap-3 rounded-2xl focus:outline-hidden"
        >
          <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-white shadow-[0_2px_8px_rgba(13,22,38,0.06)] transition-transform duration-300 group-hover:scale-105">
            <svg viewBox="0 0 32 32" className="h-7 w-7" aria-hidden="true">
              {/* Matte layered Lakehouse strata: Cobalt -> Electric Blue -> Cyan */}
              <rect x="4" y="20" width="24" height="6.5" rx="3.25" fill="#1A56DB" />
              <rect x="6.5" y="12.5" width="19" height="6.5" rx="3.25" fill="#3186FF" />
              <rect x="9.5" y="5" width="13" height="6.5" rx="3.25" fill="#00A9BB" />
            </svg>
          </div>
          <div>
            <div className="text-[15px] font-bold tracking-tight text-[#0D1626]">TransitPulse</div>
            <div className="text-[11px] font-medium text-[#4A5872]">Transit Lakehouse BI</div>
          </div>
        </a>
        <button
          type="button"
          onClick={onCloseMobile}
          className="rounded-full p-2 text-[#4A5872] transition-colors hover:bg-white/80 lg:hidden"
          aria-label="Закрыть меню"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* Multi-City Switcher (M3E Tonal Cards with Real Links) */}
      <div className="mb-3 rounded-[22px] bg-white/75 p-2.5 shadow-[0_1px_2px_rgba(13,22,38,0.03)]">
        <div className="mb-2 px-2 text-[10.5px] font-semibold tracking-wider text-[#4A5872] uppercase">
          Агломерация
        </div>
        <div className="grid grid-cols-1 gap-1">
          {cities.map((c) => {
            const active = c.city_id === activeCityId;
            const cityHref = buildUrl({
              ...routeState,
              cityId: c.city_id,
              routeId: null,
              directionId: null,
              stopId: null,
              operator: null,
              segmentKey: null,
              search: "",
              lat: null,
              lon: null,
              mode: routeState.mode && c.modes.includes(routeState.mode) ? routeState.mode : null,
            });
            return (
              <a
                key={c.city_id}
                href={cityHref}
                onClick={(e) => {
                  if (!isPlainLeftClick(e)) return;
                  e.preventDefault();
                  onSelectCity(c.city_id);
                  onCloseMobile();
                }}
                className={`flex items-center justify-between rounded-2xl px-3 py-2 text-left transition-all duration-200 active:scale-[0.98] ${
                  active
                    ? "bg-[var(--hue-container)] text-[var(--hue-on-container)] shadow-[0_1px_3px_rgba(13,22,38,0.05)]"
                    : "text-[#293548] hover:bg-[#EDF2FA]/80"
                }`}
              >
                <div className="min-w-0">
                  <div className="truncate text-xs font-bold">
                    {cityDisplayRu(c.city_id, c.display_name)}
                  </div>
                  <div className={`mt-0.5 text-[11px] ${active ? "opacity-80" : "text-[#5B6B85]"}`}>
                    {fmtInt(c.stops_cnt)} активн. ост. · {c.modes.length}{" "}
                    {pluralRu(c.modes.length, "вид", "вида", "видов")}
                  </div>
                </div>
                <span
                  className={`font-mono-num rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
                    active
                      ? "bg-[var(--hue-accent)] text-white"
                      : "bg-[#E3EBF7] text-[#4A5872]"
                  }`}
                >
                  {c.city_id}
                </span>
              </a>
            );
          })}
        </div>
      </div>

      {/* M3 Expressive Navigation Drawer Items (Real <a> Subpages) */}
      <nav className="flex-1 space-y-1 overflow-y-auto py-1" aria-label="Разделы аналитики">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const active = activeSection === item.id;
          const href = buildUrl({
            ...routeState,
            section: item.id,
            routeId: null,
            directionId: null,
            stopId: null,
            search: item.id === activeSection ? routeState.search : "",
            carriersTab: item.id === "carriers" ? routeState.carriersTab : "sla",
          });
          return (
            <a
              key={item.id}
              href={href}
              aria-current={active ? "page" : undefined}
              onClick={(e) => {
                if (!isPlainLeftClick(e)) return;
                e.preventDefault();
                onSelectSection(item.id);
                onCloseMobile();
              }}
              className={`group flex w-full items-center gap-3 rounded-full px-4 py-2.5 text-left transition-all duration-200 active:scale-[0.98] ${
                active
                  ? "bg-[var(--hue-container)] text-[var(--hue-on-container)] shadow-[0_2px_8px_rgba(13,22,38,0.05)]"
                  : "text-[#384760] hover:bg-white/75 hover:text-[#0D1626]"
              }`}
            >
              <Icon
                className={`h-[18px] w-[18px] flex-shrink-0 transition-transform duration-300 group-hover:scale-110 ${
                  active ? "text-[var(--hue-accent)]" : "text-[#64748B] group-hover:text-[#0D1626]"
                }`}
              />
              <div className="min-w-0">
                <div className="truncate text-[13px] font-semibold">{item.label}</div>
                <div
                  className={`truncate text-[11px] ${
                    active ? "opacity-75" : "text-[#64748B]"
                  }`}
                >
                  {item.desc}
                </div>
              </div>
            </a>
          );
        })}
      </nav>

      {/* Footer: Motion Toggle + Live Trino Status + OpenAPI */}
      <div className="mt-3 space-y-2 border-t border-[#0D1626]/8 pt-3">
        <button
          type="button"
          onClick={onToggleMotionMode}
          className="flex w-full items-center justify-between rounded-full bg-white/80 px-3.5 py-2 text-[11px] font-semibold text-[#384760] transition-colors hover:bg-white hover:text-[#0D1626]"
          title="Переключить режим анимаций Material 3 Expressive"
        >
          <span className="inline-flex items-center gap-1.5">
            <Sparkles className="h-3.5 w-3.5 text-[var(--hue-accent)]" />
            <span>Моушн: {motionMode === "expressive" ? "Expressive" : "Спокойный"}</span>
          </span>
          <span
            className={`h-2 w-2 rounded-full ${
              motionMode === "expressive" ? "bg-[var(--hue-accent)]" : "bg-slate-400"
            }`}
          />
        </button>

        <div
          className="rounded-2xl bg-[#DCF6EA] px-3.5 py-2.5 text-[11px] text-[#06422C]"
          title={dataSource?.label ?? "Live Lakehouse · Trino Iceberg"}
        >
          <div className="flex items-center gap-1.5 font-bold">
            <span className="h-2 w-2 animate-pulse rounded-full bg-[#0B875B]" />
            <span>Live · Trino Iceberg</span>
          </div>
          <p className="mt-0.5 leading-snug opacity-80">
            Витрины DWH (<span className="font-mono-num">{catalogLabel}</span>)
          </p>
        </div>

        <a
          href="/api/docs"
          target="_blank"
          rel="noreferrer"
          className="flex items-center justify-between rounded-full bg-white/80 px-3.5 py-2 text-[11px] font-semibold text-[#384760] transition-colors hover:bg-white hover:text-[#0D1626]"
        >
          <span>OpenAPI / Swagger</span>
          <ExternalLink className="h-3 w-3 text-[#64748B]" />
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
            className="fixed inset-0 bg-[#0D1626]/35 backdrop-blur-xs"
            onClick={onCloseMobile}
            aria-hidden="true"
          />
          <div className="relative z-10 h-full shadow-2xl">{content}</div>
        </div>
      )}
    </>
  );
}
