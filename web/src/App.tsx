import { useCallback, useEffect, useState } from "react";
import { Menu } from "lucide-react";
import { api } from "./lib/api";
import { cityDisplayRu, getModeMeta } from "./lib/format";
import type {
  BottleneckSegment,
  CityInfo,
  DataSourceMeta,
  DayType,
  TransportMode,
} from "./types/api";
import { type NavSection, Sidebar } from "./components/Sidebar";
import { OverviewPage } from "./pages/OverviewPage";
import { RoutesPage } from "./pages/RoutesPage";
import { BottlenecksPage } from "./pages/BottlenecksPage";
import { LocationScorePage } from "./pages/LocationScorePage";
import { CarriersHealthPage } from "./pages/CarriersHealthPage";

const SECTION_META: Record<NavSection, { title: string; subtitle: string; showModeFilter: boolean; showDayFilter: boolean }> = {
  overview: {
    title: "Обзор транспортной сети",
    subtitle: "Надёжность интервалов, лишнее время ожидания пассажиров и динамика по часам и дням",
    showModeFilter: true,
    showDayFilter: true,
  },
  routes: {
    title: "Паспорта и надёжность маршрутов",
    subtitle: "Сравнительный рейтинг маршрутов, реальные трассы на карте и деградация графика от старта к финишу",
    showModeFilter: true,
    showDayFilter: false,
  },
  bottlenecks: {
    title: "Узкие перегоны и заторы",
    subtitle: "Карта медленных участков: фактическая скорость, замедление в пробках и непредсказуемость времени проезда",
    showModeFilter: true,
    showDayFilter: false,
  },
  location: {
    title: "Оценка транспортной доступности",
    subtitle: "Анализ любой точки на карте: реальный подвоз vs расписание, пешее время и API для интеграций",
    showModeFilter: false,
    showDayFilter: false,
  },
  carriers: {
    title: "Перевозчики (SLA) и здоровье DWH",
    subtitle: "Выполнение нормативов регулярности перевозчиками, свежесть телеметрии и методика расчётов",
    showModeFilter: true,
    showDayFilter: false,
  },
};

export function App() {
  const [cities, setCities] = useState<CityInfo[]>([]);
  const [activeCityId, setActiveCityId] = useState<string>("spb");
  const [activeSection, setActiveSection] = useState<NavSection>("overview");
  const [mode, setMode] = useState<TransportMode | null>(null);
  const [dayType, setDayType] = useState<DayType | null>(null);
  const [dataSource, setDataSource] = useState<DataSourceMeta | null>(null);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [bootError, setBootError] = useState<string | null>(null);

  // Cross-view deep-link state
  const [selectedRoute, setSelectedRoute] = useState<{ routeId: string; directionId: number } | null>(null);
  const [selectedBottleneck, setSelectedBottleneck] = useState<BottleneckSegment | null>(null);
  const [operatorFilter, setOperatorFilter] = useState<string | null>(null);
  const [carriersTab, setCarriersTab] = useState<"sla" | "health">("sla");

  useEffect(() => {
    const ctrl = new AbortController();
    api
      .getCities(ctrl.signal)
      .then((list) => {
        setCities(list);
        if (list.length > 0 && !list.some((c) => c.city_id === activeCityId)) {
          setActiveCityId(list[0].city_id);
        }
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setBootError(err instanceof Error ? err.message : "API недоступен");
      });
    return () => ctrl.abort();
  }, []);

  const activeCity = cities.find((c) => c.city_id === activeCityId) ?? cities[0] ?? null;

  // Сбрасываем неактуальный mode-фильтр при переключении города (напр., trolley -> Tampere без троллейбусов)
  const handleSelectCity = useCallback(
    (nextCityId: string) => {
      setActiveCityId(nextCityId);
      setSelectedRoute(null);
      setSelectedBottleneck(null);
      setOperatorFilter(null);
      const nextCity = cities.find((c) => c.city_id === nextCityId);
      if (nextCity && mode && !nextCity.modes.includes(mode)) {
        setMode(null);
      }
    },
    [cities, mode],
  );

  const handleOpenRoute = useCallback((routeId: string, directionId: number) => {
    setSelectedRoute({ routeId, directionId });
    setActiveSection("routes");
  }, []);

  const handleOpenBottleneck = useCallback((seg: BottleneckSegment) => {
    setSelectedBottleneck(seg);
    setActiveSection("bottlenecks");
  }, []);

  const handleFilterRoutesByOperator = useCallback((operatorName: string) => {
    setOperatorFilter(operatorName);
    setSelectedRoute(null);
    setActiveSection("routes");
  }, []);

  const handleDataSource = useCallback((meta: DataSourceMeta) => {
    setDataSource((prev) => (prev?.mode === meta.mode && prev?.label === meta.label ? prev : meta));
  }, []);

  const sectionMeta = SECTION_META[activeSection];
  const showModeFilter = sectionMeta.showModeFilter && !(activeSection === "carriers" && carriersTab === "health");

  return (
    <div className="min-h-screen bg-[#F6F8FB] text-slate-900">
      <Sidebar
        activeSection={activeSection}
        onSelectSection={(sec) => {
          if (sec !== "routes") setSelectedRoute(null);
          setActiveSection(sec);
        }}
        cities={cities}
        activeCityId={activeCityId}
        onSelectCity={handleSelectCity}
        dataSource={dataSource}
        mobileOpen={mobileMenuOpen}
        onCloseMobile={() => setMobileMenuOpen(false)}
      />

      <div className="lg:pl-64">
        {/* Top Utility Header */}
        <header className="sticky top-0 z-20 border-b border-slate-200/90 bg-white/90 backdrop-blur-md">
          <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-3 px-4 py-3.5 sm:px-6">
            <div className="flex min-w-0 items-center gap-3">
              <button
                type="button"
                onClick={() => setMobileMenuOpen(true)}
                className="rounded-lg border border-slate-200 p-2 text-slate-600 hover:bg-slate-50 lg:hidden"
                aria-label="Открыть навигацию"
              >
                <Menu className="h-4 w-4" />
              </button>
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <h1 className="truncate text-base font-bold tracking-tight text-slate-900">
                    {sectionMeta.title}
                  </h1>
                  {activeCity && (
                    <span className="hidden rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-600 sm:inline-block">
                      {cityDisplayRu(activeCity.city_id, activeCity.display_name)}
                    </span>
                  )}
                </div>
                <p className="hidden truncate text-xs text-slate-500 sm:block">
                  {sectionMeta.subtitle}
                </p>
              </div>
            </div>

            {/* Contextual Global Filters */}
            <div className="flex flex-wrap items-center gap-2">
              {showModeFilter && activeCity && (
                <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-xs">
                  <button
                    type="button"
                    onClick={() => setMode(null)}
                    className={`rounded-md px-2.5 py-1 font-medium transition-colors ${
                      mode === null ? "bg-white text-slate-900 shadow-2xs" : "text-slate-500 hover:text-slate-800"
                    }`}
                  >
                    Все виды
                  </button>
                  {activeCity.modes.map((m) => (
                    <button
                      key={m}
                      type="button"
                      onClick={() => setMode(mode === m ? null : m)}
                      className={`rounded-md px-2.5 py-1 font-medium transition-colors ${
                        mode === m ? "bg-white text-slate-900 shadow-2xs" : "text-slate-500 hover:text-slate-800"
                      }`}
                    >
                      {getModeMeta(m).label}
                    </button>
                  ))}
                </div>
              )}

              {sectionMeta.showDayFilter && (
                <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-xs">
                  {[
                    { val: null, label: "Все дни" },
                    { val: "weekday" as DayType, label: "Будни" },
                    { val: "weekend" as DayType, label: "Выходные" },
                  ].map((d) => (
                    <button
                      key={d.label}
                      type="button"
                      onClick={() => setDayType(d.val)}
                      className={`rounded-md px-2.5 py-1 font-medium transition-colors ${
                        dayType === d.val ? "bg-white text-slate-900 shadow-2xs" : "text-slate-500 hover:text-slate-800"
                      }`}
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
        <main className="mx-auto max-w-[1440px] px-4 py-5 sm:px-6">
          {bootError ? (
            <div className="rounded-xl border border-red-200 bg-red-50 p-6 text-sm text-red-800">
              <div className="font-semibold">Не удалось подключиться к живому Trino DWH</div>
              <p className="mt-1 text-xs">{bootError}</p>
              <button
                type="button"
                onClick={() => window.location.reload()}
                className="mt-3 rounded-lg bg-red-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-800"
              >
                Повторить подключение
              </button>
            </div>
          ) : !activeCity ? (
            <div className="h-64 animate-pulse rounded-xl border border-slate-200 bg-white" />
          ) : (
            <>
              {activeSection === "overview" && (
                <OverviewPage
                  cityId={activeCity.city_id}
                  mode={mode}
                  dayType={dayType}
                  onDataSource={handleDataSource}
                  onOpenRoute={handleOpenRoute}
                  onOpenBottleneck={handleOpenBottleneck}
                />
              )}
              {activeSection === "routes" && (
                <RoutesPage
                  cityId={activeCity.city_id}
                  mode={mode}
                  initialRoute={selectedRoute}
                  initialOperatorFilter={operatorFilter}
                  onClearOperatorFilter={() => setOperatorFilter(null)}
                  onDataSource={handleDataSource}
                  onOpenBottleneck={handleOpenBottleneck}
                />
              )}
              {activeSection === "bottlenecks" && (
                <BottlenecksPage
                  city={activeCity}
                  mode={mode}
                  initialSegment={selectedBottleneck}
                  onDataSource={handleDataSource}
                  onOpenRoute={handleOpenRoute}
                />
              )}
              {activeSection === "location" && (
                <LocationScorePage city={activeCity} onDataSource={handleDataSource} />
              )}
              {activeSection === "carriers" && (
                <CarriersHealthPage
                  cityId={activeCity.city_id}
                  mode={mode}
                  activeTab={carriersTab}
                  onChangeTab={setCarriersTab}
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
