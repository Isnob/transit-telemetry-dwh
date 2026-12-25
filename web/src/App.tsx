import { useCallback, useEffect, useState } from "react";
import { Menu } from "lucide-react";
import { api } from "./lib/api";
import { cityDisplayRu, getModeMeta } from "./lib/format";
import { type CarriersTab, type NavSection, useAppRouter } from "./lib/router";
import type {
  BottleneckClass,
  BottleneckSegment,
  CityInfo,
  DataSourceMeta,
  DayType,
  ReliabilityGrade,
  TransportMode,
} from "./types/api";
import { Sidebar } from "./components/Sidebar";
import { OverviewPage } from "./pages/OverviewPage";
import { RoutesPage } from "./pages/RoutesPage";
import { StopsPage } from "./pages/StopsPage";
import { BottlenecksPage } from "./pages/BottlenecksPage";
import { LocationScorePage } from "./pages/LocationScorePage";
import { CarriersHealthPage } from "./pages/CarriersHealthPage";

const SECTION_META: Record<
  NavSection,
  {
    title: string;
    subtitle: string;
    hue: "blue" | "indigo" | "teal" | "coral" | "emerald" | "violet";
    showModeFilter: boolean;
    showDayFilter: boolean;
  }
> = {
  overview: {
    title: "Обзор транспортной сети",
    subtitle: "Надёжность интервалов, лишнее время ожидания пассажиров и динамика по часам и дням",
    hue: "blue",
    showModeFilter: true,
    showDayFilter: true,
  },
  routes: {
    title: "Паспорта и надёжность маршрутов",
    subtitle: "Все маршруты города, реальные трассы на карте и деградация графика от старта к финишу",
    hue: "indigo",
    showModeFilter: true,
    showDayFilter: false,
  },
  stops: {
    title: "Статистика остановок и направлений",
    subtitle: "Сколько в среднем транспорта приходит на каждую остановку, по каким направлениям и с каким ожиданием",
    hue: "teal",
    showModeFilter: true,
    showDayFilter: false,
  },
  bottlenecks: {
    title: "Узкие перегоны и заторы",
    subtitle: "Карта медленных участков: фактическая скорость, замедление в пробках и непредсказуемость времени проезда",
    hue: "coral",
    showModeFilter: true,
    showDayFilter: false,
  },
  location: {
    title: "Оценка транспортной доступности",
    subtitle: "Анализ любой точки на карте: реальный подвоз vs расписание, пешее время и API для интеграций",
    hue: "emerald",
    showModeFilter: false,
    showDayFilter: false,
  },
  carriers: {
    title: "Перевозчики (SLA) и здоровье DWH",
    subtitle: "Выполнение нормативов регулярности перевозчиками, свежесть телеметрии и методика расчётов",
    hue: "violet",
    showModeFilter: true,
    showDayFilter: false,
  },
};

export function App() {
  const { routeState, navigate } = useAppRouter();
  const [cities, setCities] = useState<CityInfo[]>([]);
  const [dataSource, setDataSource] = useState<DataSourceMeta | null>(null);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [bootError, setBootError] = useState<string | null>(null);
  const [selectedBottleneckObj, setSelectedBottleneckObj] = useState<BottleneckSegment | null>(null);
  const [motionMode, setMotionMode] = useState<"expressive" | "calm">(() => {
    try {
      return window.localStorage.getItem("tp_motion_mode") === "calm" ? "calm" : "expressive";
    } catch {
      return "expressive";
    }
  });

  useEffect(() => {
    document.body.dataset.motion = motionMode;
    try {
      window.localStorage.setItem("tp_motion_mode", motionMode);
    } catch {
      // ignore storage errors
    }
  }, [motionMode]);

  useEffect(() => {
    const ctrl = new AbortController();
    api
      .getCities(ctrl.signal)
      .then((list) => {
        setCities(list);
        if (list.length > 0 && !list.some((c) => c.city_id === routeState.cityId)) {
          navigate({ cityId: list[0].city_id }, { replace: true });
        }
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setBootError(err instanceof Error ? err.message : "API недоступен");
      });
    return () => ctrl.abort();
  }, []);

  const activeCity = cities.find((c) => c.city_id === routeState.cityId) ?? cities[0] ?? null;
  const activeSection = routeState.section;
  const sectionMeta = SECTION_META[activeSection];

  useEffect(() => {
    const cityLabel = activeCity
      ? cityDisplayRu(activeCity.city_id, activeCity.display_name)
      : routeState.cityId.toUpperCase();
    let pageTitle = sectionMeta.title;
    if (activeSection === "routes" && routeState.routeId) {
      pageTitle = `Маршрут ${routeState.routeId}`;
    } else if (activeSection === "stops" && routeState.stopId) {
      pageTitle = `Остановка ${routeState.stopId}`;
    } else if (activeSection === "carriers" && routeState.carriersTab === "health") {
      pageTitle = "Здоровье DWH и формулы";
    }
    document.title = `${pageTitle} — ${cityLabel} · TransitPulse`;
  }, [
    activeCity,
    activeSection,
    routeState.cityId,
    routeState.routeId,
    routeState.stopId,
    routeState.carriersTab,
    sectionMeta.title,
  ]);

  const handleSelectCity = useCallback(
    (nextCityId: string) => {
      const nextCity = cities.find((c) => c.city_id === nextCityId);
      setSelectedBottleneckObj(null);
      navigate((prev) => ({
        ...prev,
        cityId: nextCityId,
        routeId: null,
        directionId: null,
        stopId: null,
        operator: null,
        segmentKey: null,
        search: "",
        lat: null,
        lon: null,
        mode: nextCity && prev.mode && !nextCity.modes.includes(prev.mode) ? null : prev.mode,
      }));
    },
    [cities, navigate],
  );

  const handleSelectSection = useCallback(
    (sec: NavSection) => {
      navigate((prev) => ({
        ...prev,
        section: sec,
        routeId: null,
        directionId: null,
        stopId: null,
        search: prev.section === sec ? prev.search : "",
        carriersTab: sec === "carriers" ? prev.carriersTab : "sla",
      }));
    },
    [navigate],
  );

  const handleOpenRoute = useCallback(
    (routeId: string, directionId: number) => {
      navigate((prev) => ({
        ...prev,
        section: "routes",
        routeId,
        directionId,
        stopId: null,
        search: prev.section === "routes" ? prev.search : "",
      }));
    },
    [navigate],
  );

  const handleCloseRoute = useCallback(() => {
    navigate((prev) => ({
      ...prev,
      section: "routes",
      routeId: null,
      directionId: null,
    }));
  }, [navigate]);

  const handleOpenStop = useCallback(
    (stopId: string) => {
      navigate((prev) => ({
        ...prev,
        section: "stops",
        stopId,
        routeId: null,
        directionId: null,
        search: prev.section === "stops" ? prev.search : "",
      }));
    },
    [navigate],
  );

  const handleCloseStop = useCallback(() => {
    navigate((prev) => ({
      ...prev,
      section: "stops",
      stopId: null,
    }));
  }, [navigate]);

  const handleOpenLocation = useCallback(
    (lat: number, lon: number) => {
      navigate((prev) => ({
        ...prev,
        section: "location",
        routeId: null,
        directionId: null,
        stopId: null,
        lat,
        lon,
        radiusM: prev.radiusM ?? 500,
      }));
    },
    [navigate],
  );

  const handleOpenBottleneck = useCallback(
    (seg: BottleneckSegment) => {
      setSelectedBottleneckObj(seg);
      navigate((prev) => ({
        ...prev,
        section: "bottlenecks",
        segmentKey: {
          routeId: seg.route_id,
          directionId: seg.direction_id,
          fromStopId: seg.from_stop_id,
          toStopId: seg.to_stop_id,
        },
      }));
    },
    [navigate],
  );

  const handleSelectBottleneck = useCallback(
    (seg: BottleneckSegment | null) => {
      setSelectedBottleneckObj(seg);
      navigate(
        (prev) => ({
          ...prev,
          segmentKey: seg
            ? {
                routeId: seg.route_id,
                directionId: seg.direction_id,
                fromStopId: seg.from_stop_id,
                toStopId: seg.to_stop_id,
              }
            : null,
        }),
        { replace: true },
      );
    },
    [navigate],
  );

  const handleFilterRoutesByOperator = useCallback(
    (operatorName: string) => {
      navigate((prev) => ({
        ...prev,
        section: "routes",
        routeId: null,
        directionId: null,
        stopId: null,
        search: "",
        operator: operatorName,
      }));
    },
    [navigate],
  );

  const handleChangeCarriersTab = useCallback(
    (tab: CarriersTab) => {
      navigate((prev) => ({
        ...prev,
        section: "carriers",
        carriersTab: tab,
      }));
    },
    [navigate],
  );

  const handleDataSource = useCallback((meta: DataSourceMeta) => {
    setDataSource((prev) => (prev?.mode === meta.mode && prev?.label === meta.label ? prev : meta));
  }, []);

  const showModeFilter =
    sectionMeta.showModeFilter &&
    !(activeSection === "carriers" && routeState.carriersTab === "health") &&
    !(activeSection === "stops" && routeState.stopId !== null) &&
    !(activeSection === "routes" && routeState.routeId !== null);

  const pageTransitionKey = `${routeState.cityId}:${routeState.section}:${routeState.routeId ?? routeState.stopId ?? "list"}:${routeState.carriersTab}`;

  return (
    <div className="min-h-screen bg-[var(--md-surface)] text-[var(--md-on-surface)]" data-hue={sectionMeta.hue}>
      <Sidebar
        routeState={routeState}
        activeSection={activeSection}
        onSelectSection={handleSelectSection}
        cities={cities}
        activeCityId={routeState.cityId}
        onSelectCity={handleSelectCity}
        dataSource={dataSource}
        mobileOpen={mobileMenuOpen}
        onCloseMobile={() => setMobileMenuOpen(false)}
        motionMode={motionMode}
        onToggleMotionMode={() => setMotionMode((m) => (m === "expressive" ? "calm" : "expressive"))}
      />

      <div className="lg:pl-72">
        {/* M3 Expressive Top App Bar with subtle Horizon Arc ambient light */}
        <header className="sticky top-0 z-20 overflow-hidden border-b border-[#0D1626]/7 bg-[var(--md-surface)]/85 backdrop-blur-xl">
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-x-0 top-0 h-[3px] opacity-90"
            style={{
              background:
                "linear-gradient(90deg, transparent 0%, var(--hue-accent) 28%, var(--hue-accent-2) 68%, transparent 100%)",
            }}
          />

          <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-3 px-4 py-3.5 sm:px-7">
            <div className="flex min-w-0 items-center gap-3">
              <button
                type="button"
                onClick={() => setMobileMenuOpen(true)}
                className="rounded-full bg-[#EDF2FA] p-2.5 text-[#384760] transition-colors hover:bg-[var(--hue-container)] hover:text-[var(--hue-on-container)] lg:hidden"
                aria-label="Открыть навигацию"
              >
                <Menu className="h-4 w-4" />
              </button>
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <h1 className="truncate text-[18px] font-bold tracking-tight text-[#0D1626]">
                    {sectionMeta.title}
                  </h1>
                  {activeCity && (
                    <span className="hidden rounded-full bg-[var(--hue-container)] px-2.5 py-0.5 text-[11px] font-bold text-[var(--hue-on-container)] sm:inline-flex">
                      {cityDisplayRu(activeCity.city_id, activeCity.display_name)}
                    </span>
                  )}
                </div>
                <p className="hidden truncate text-xs text-[#4A5872] sm:block">{sectionMeta.subtitle}</p>
              </div>
            </div>

            {/* Contextual Global Filters — M3 Expressive Segmented Pills */}
            <div className="flex flex-wrap items-center gap-2">
              {showModeFilter && activeCity && (
                <div className="m3e-segmented" role="group" aria-label="Фильтр по виду транспорта">
                  <button
                    type="button"
                    data-active={routeState.mode === null}
                    onClick={() => navigate({ mode: null })}
                    className="m3e-segmented-btn"
                  >
                    Все виды
                  </button>
                  {activeCity.modes.map((m) => (
                    <button
                      key={m}
                      type="button"
                      data-active={routeState.mode === m}
                      onClick={() => navigate({ mode: routeState.mode === m ? null : (m as TransportMode) })}
                      className="m3e-segmented-btn"
                    >
                      {getModeMeta(m).label}
                    </button>
                  ))}
                </div>
              )}

              {sectionMeta.showDayFilter && (
                <div className="m3e-segmented" role="group" aria-label="Фильтр по типу дня">
                  {(
                    [
                      { val: null, label: "Все дни" },
                      { val: "weekday" as DayType, label: "Будни" },
                      { val: "weekend" as DayType, label: "Выходные" },
                    ] as const
                  ).map((d) => (
                    <button
                      key={d.label}
                      type="button"
                      data-active={routeState.dayType === d.val}
                      onClick={() => navigate({ dayType: d.val })}
                      className="m3e-segmented-btn"
                    >
                      {d.label}
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
        </header>

        {/* Main Analytical Workspace */}
        <main key={pageTransitionKey} className="m3e-page-enter mx-auto max-w-[1440px] px-4 py-6 sm:px-7">
          {bootError ? (
            <div className="m3e-card border-red-200 bg-red-50/90 p-6 text-sm text-red-900">
              <div className="font-bold">Не удалось подключиться к живому Trino DWH</div>
              <p className="mt-1 text-xs">{bootError}</p>
              <button
                type="button"
                onClick={() => window.location.reload()}
                className="mt-4 rounded-full bg-red-700 px-4 py-2 text-xs font-bold text-white transition-colors hover:bg-red-800"
              >
                Повторить подключение
              </button>
            </div>
          ) : !activeCity ? (
            <div className="m3e-card h-64 animate-pulse" />
          ) : (
            <>
              {activeSection === "overview" && (
                <OverviewPage
                  cityId={activeCity.city_id}
                  mode={routeState.mode}
                  dayType={routeState.dayType}
                  onDataSource={handleDataSource}
                  onOpenRoute={handleOpenRoute}
                  onOpenBottleneck={handleOpenBottleneck}
                />
              )}
              {activeSection === "routes" && (
                <RoutesPage
                  cityId={activeCity.city_id}
                  mode={routeState.mode}
                  selectedRoute={
                    routeState.routeId
                      ? { routeId: routeState.routeId, directionId: routeState.directionId ?? 0 }
                      : null
                  }
                  onSelectRoute={handleOpenRoute}
                  onCloseRoute={handleCloseRoute}
                  gradeFilter={routeState.grade}
                  onChangeGradeFilter={(g: ReliabilityGrade | null) => navigate({ grade: g })}
                  searchQuery={routeState.search}
                  onChangeSearchQuery={(q: string) => navigate({ search: q }, { replace: true })}
                  includeUnobserved={routeState.includeUnobserved}
                  onToggleIncludeUnobserved={(next: boolean) => navigate({ includeUnobserved: next })}
                  initialOperatorFilter={routeState.operator}
                  onClearOperatorFilter={() => navigate({ operator: null })}
                  onDataSource={handleDataSource}
                  onOpenBottleneck={handleOpenBottleneck}
                  onOpenStop={handleOpenStop}
                />
              )}
              {activeSection === "stops" && (
                <StopsPage
                  cityId={activeCity.city_id}
                  mode={routeState.mode}
                  selectedStopId={routeState.stopId}
                  onSelectStop={handleOpenStop}
                  onCloseStop={handleCloseStop}
                  searchQuery={routeState.search}
                  onChangeSearchQuery={(q: string) => navigate({ search: q }, { replace: true })}
                  includeUnobserved={routeState.includeUnobserved}
                  onToggleIncludeUnobserved={(next: boolean) => navigate({ includeUnobserved: next })}
                  onOpenRoute={handleOpenRoute}
                  onOpenLocation={handleOpenLocation}
                  onDataSource={handleDataSource}
                />
              )}
              {activeSection === "bottlenecks" && (
                <BottlenecksPage
                  city={activeCity}
                  mode={routeState.mode}
                  bottleneckClass={routeState.bottleneckClass}
                  onChangeBottleneckClass={(cls: BottleneckClass | null) => navigate({ bottleneckClass: cls })}
                  searchQuery={routeState.search}
                  onChangeSearchQuery={(q: string) => navigate({ search: q }, { replace: true })}
                  initialSegment={selectedBottleneckObj}
                  initialSegmentKey={routeState.segmentKey}
                  onSelectSegment={handleSelectBottleneck}
                  onDataSource={handleDataSource}
                  onOpenRoute={handleOpenRoute}
                  onOpenStop={handleOpenStop}
                />
              )}
              {activeSection === "location" && (
                <LocationScorePage
                  city={activeCity}
                  urlLat={routeState.lat}
                  urlLon={routeState.lon}
                  urlRadiusM={routeState.radiusM}
                  onChangeLocation={(lat, lon, radiusM, replace) =>
                    navigate({ lat, lon, radiusM }, { replace })
                  }
                  onOpenStop={handleOpenStop}
                  onDataSource={handleDataSource}
                />
              )}
              {activeSection === "carriers" && (
                <CarriersHealthPage
                  cityId={activeCity.city_id}
                  mode={routeState.mode}
                  activeTab={routeState.carriersTab}
                  onChangeTab={handleChangeCarriersTab}
                  onDataSource={handleDataSource}
                  onFilterRoutesByOperator={handleFilterRoutesByOperator}
                />
              )}
            </>
          )}
        </main>
      </div>
    </div>
  );
}
export default App;
