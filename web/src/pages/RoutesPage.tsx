import { useEffect, useState } from "react";
import { ArrowUpDown, ChevronRight, Search, X } from "lucide-react";
import { api } from "../lib/api";
import { ewtColorClass, fmtDirectionLabel, fmtInt, fmtNum, fmtPct, fmtSigned, fmtSpeed } from "../lib/format";
import { useDebouncedValue } from "../lib/useDebouncedValue";
import type {
  BottleneckSegment,
  DataSourceMeta,
  ReliabilityGrade,
  RouteDetailResponse,
  RouteSummary,
  TransportMode,
} from "../types/api";
import { ConfidenceDot, GradeBadge, RoutePill } from "../components/Badges";
import { PaginationBar } from "../components/PaginationBar";
import { RouteDetailView } from "../components/RouteDetailView";

interface RoutesPageProps {
  cityId: string;
  mode: TransportMode | null;
  selectedRoute: { routeId: string; directionId: number } | null;
  onSelectRoute: (routeId: string, directionId: number) => void;
  onCloseRoute: () => void;
  gradeFilter: ReliabilityGrade | null;
  onChangeGradeFilter: (g: ReliabilityGrade | null) => void;
  searchQuery: string;
  onChangeSearchQuery: (q: string) => void;
  includeUnobserved: boolean;
  onToggleIncludeUnobserved: (next: boolean) => void;
  initialOperatorFilter: string | null;
  onClearOperatorFilter: () => void;
  onDataSource: (meta: DataSourceMeta) => void;
  onOpenBottleneck: (seg: BottleneckSegment) => void;
  onOpenStop: (stopId: string) => void;
}

const PAGE_SIZE = 120;

export function RoutesPage({
  cityId,
  mode,
  selectedRoute,
  onSelectRoute,
  onCloseRoute,
  gradeFilter,
  onChangeGradeFilter,
  searchQuery,
  onChangeSearchQuery,
  includeUnobserved,
  onToggleIncludeUnobserved,
  initialOperatorFilter,
  onClearOperatorFilter,
  onDataSource,
  onOpenBottleneck,
  onOpenStop,
}: RoutesPageProps) {
  const [routes, setRoutes] = useState<RouteSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [sortBy, setSortBy] = useState<string>("reliability_score");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");

  const [detail, setDetail] = useState<RouteDetailResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  const debouncedSearch = useDebouncedValue(searchQuery, 250);
  const filterKey = `${cityId}|${mode ?? ""}|${gradeFilter ?? ""}|${initialOperatorFilter ?? ""}|${debouncedSearch}|${includeUnobserved ? 1 : 0}|${sortBy}|${sortDir}`;
  const [paging, setPaging] = useState<{ key: string; offset: number }>({ key: filterKey, offset: 0 });
  const offset = paging.key === filterKey ? paging.offset : 0;
  const setOffset = (nextOffset: number) => setPaging({ key: filterKey, offset: nextOffset });

  useEffect(() => {
    if (selectedRoute) return;
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    api
      .getRoutes(
        cityId,
        {
          mode,
          grade: gradeFilter,
          operator: initialOperatorFilter,
          search: debouncedSearch,
          includeUnobserved,
          sortBy,
          sortDir,
          limit: PAGE_SIZE,
          offset,
        },
        ctrl.signal,
      )
      .then((res) => {
        if (ctrl.signal.aborted) return;
        setRoutes(res.items);
        setTotal(res.total);
        onDataSource(res.data_source);
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err instanceof Error ? err.message : "Ошибка загрузки маршрутов");
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false);
      });
    return () => ctrl.abort();
  }, [
    cityId,
    mode,
    gradeFilter,
    initialOperatorFilter,
    debouncedSearch,
    includeUnobserved,
    sortBy,
    sortDir,
    offset,
    selectedRoute,
    onDataSource,
  ]);

  useEffect(() => {
    if (!selectedRoute) {
      setDetail(null);
      setDetailError(null);
      return;
    }
    const ctrl = new AbortController();
    setDetailLoading(true);
    setDetailError(null);
    api
      .getRouteDetail(cityId, selectedRoute.routeId, selectedRoute.directionId, ctrl.signal)
      .then((res) => {
        if (ctrl.signal.aborted) return;
        setDetail(res);
        onDataSource(res.data_source);
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setDetail(null);
        setDetailError(err instanceof Error ? err.message : "Маршрут не найден");
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setDetailLoading(false);
      });
    return () => ctrl.abort();
  }, [cityId, selectedRoute?.routeId, selectedRoute?.directionId, onDataSource]);

  const toggleSort = (col: string, defaultDir: "asc" | "desc" = "desc") => {
    if (sortBy === col) {
      setSortDir((prev) => (prev === "asc" ? "desc" : "asc"));
    } else {
      setSortBy(col);
      setSortDir(defaultDir);
    }
  };

  if (selectedRoute) {
    return (
      <RouteDetailView
        detail={detail}
        loading={detailLoading}
        error={detailError}
        onClose={onCloseRoute}
        onSelectDirection={onSelectRoute}
        onOpenBottleneck={onOpenBottleneck}
        onOpenStop={onOpenStop}
      />
    );
  }

  return (
    <div className="space-y-4">
      {/* Search + Grade filters */}
      <div className="m3e-card flex flex-wrap items-center justify-between gap-3 p-3.5">
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="relative">
            <Search className="pointer-events-none absolute top-1/2 left-3.5 h-3.5 w-3.5 -translate-y-1/2 text-[#6B7A94]" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => onChangeSearchQuery(e.target.value)}
              placeholder="Номер, название или перевозчик..."
              className="w-64 rounded-full border border-[#0D1626]/10 bg-[#F2F6FC] py-1.5 pr-3.5 pl-9 text-xs text-[#0D1626] placeholder:text-[#6B7A94] focus:border-[var(--hue-accent)] focus:bg-white focus:outline-hidden"
            />
          </div>

          <div className="m3e-segmented">
            <button
              type="button"
              data-active={gradeFilter === null}
              onClick={() => onChangeGradeFilter(null)}
              className="m3e-segmented-btn"
            >
              Все классы
            </button>
            {(["A", "B", "C", "D", "F"] as ReliabilityGrade[]).map((g) => (
              <button
                key={g}
                type="button"
                data-active={gradeFilter === g}
                onClick={() => onChangeGradeFilter(gradeFilter === g ? null : g)}
                className="m3e-segmented-btn font-mono-num"
              >
                {g}
              </button>
            ))}
          </div>

          <div className="m3e-segmented" role="group" aria-label="Покрытие маршрутов">
            <button
              type="button"
              data-active={!includeUnobserved}
              onClick={() => onToggleIncludeUnobserved(false)}
              className="m3e-segmented-btn"
            >
              С GPS-интервалами
            </button>
            <button
              type="button"
              data-active={includeUnobserved}
              onClick={() => onToggleIncludeUnobserved(true)}
              className="m3e-segmented-btn"
            >
              Все маршруты GTFS
            </button>
          </div>

          {initialOperatorFilter && (
            <span className="inline-flex items-center gap-1.5 rounded-full bg-[var(--hue-container)] px-3 py-1 text-xs font-semibold text-[var(--hue-on-container)]">
              Перевозчик: {initialOperatorFilter}
              <button type="button" onClick={onClearOperatorFilter} aria-label="Сбросить фильтр перевозчика">
                <X className="h-3.5 w-3.5" />
              </button>
            </span>
          )}
        </div>

        <span className="text-xs text-[#4A5872]">
          Найдено: <span className="font-mono-num font-bold text-[#0D1626]">{fmtInt(total)}</span> направлений
        </span>
      </div>

      {error && (
        <div className="m3e-card border-red-200 bg-red-50/90 p-4 text-xs text-red-800">{error}</div>
      )}

      {/* Scorecard Table */}
      <div className="m3e-card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-[#0D1626]/8 bg-[#F2F6FC] text-[10.5px] font-semibold tracking-wide text-[#4A5872] uppercase">
                <th className="py-3 pr-2 pl-4 whitespace-nowrap">
                  <button
                    type="button"
                    onClick={() => toggleSort("route_short_name", "asc")}
                    className="inline-flex items-center gap-1 uppercase hover:text-[#0D1626]"
                  >
                    Маршрут <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="px-1.5 py-3 whitespace-nowrap">Перевозчик</th>
                <th className="px-1.5 py-3 text-right whitespace-nowrap">
                  <button
                    type="button"
                    onClick={() => toggleSort("reliability_score", "asc")}
                    className="inline-flex items-center gap-1 uppercase hover:text-[#0D1626]"
                  >
                    Надёжн. <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="px-1.5 py-3 text-right whitespace-nowrap">
                  <button
                    type="button"
                    onClick={() => toggleSort("ewt_min", "desc")}
                    className="inline-flex items-center gap-1 uppercase hover:text-[#0D1626]"
                    title="Excess Wait Time — лишнее время ожидания сверх расписания"
                  >
                    Лишн. ож. <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="px-1.5 py-3 text-right whitespace-nowrap">
                  <button
                    type="button"
                    onClick={() => toggleSort("headway_adherence_pct", "asc")}
                    className="inline-flex items-center gap-1 uppercase hover:text-[#0D1626]"
                    title="Доля прибытий в допуске ±25% (или ±90 сек)"
                  >
                    В графике <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="px-1.5 py-3 text-right whitespace-nowrap">
                  <button
                    type="button"
                    onClick={() => toggleSort("bunching_rate_pct", "desc")}
                    className="inline-flex items-center gap-1 uppercase hover:text-[#0D1626]"
                    title="Доля «паровозиков» (<0.5×) и разрывов (>1.5×)"
                  >
                    Пачки / Разр. <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="px-1.5 py-3 text-right whitespace-nowrap">Интервал (мин)</th>
                <th className="px-1.5 py-3 text-right whitespace-nowrap">
                  <button
                    type="button"
                    onClick={() => toggleSort("commercial_speed_kmh", "asc")}
                    className="inline-flex items-center gap-1 uppercase hover:text-[#0D1626]"
                  >
                    Скорость <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="py-3 pr-4 pl-1.5 text-right whitespace-nowrap">Рейсы</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#0D1626]/6">
              {loading && routes.length === 0 ? (
                <tr>
                  <td colSpan={9} className="py-10 text-center text-[#6B7A94]">
                    Загрузка паспортов маршрутов...
                  </td>
                </tr>
              ) : routes.length === 0 ? (
                <tr>
                  <td colSpan={9} className="py-10 text-center text-[#6B7A94]">
                    По заданным фильтрам маршруты не найдены.
                  </td>
                </tr>
              ) : (
                routes.map((r) => (
                  <tr
                    key={`${r.route_id}:${r.direction_id}`}
                    onClick={() => onSelectRoute(r.route_id, r.direction_id)}
                    className="group cursor-pointer transition-colors hover:bg-[#EDF2FA]/75"
                  >
                    <td className="py-2.5 pr-2 pl-4">
                      <div className="flex items-center gap-2">
                        <RoutePill shortName={r.route_short_name} mode={r.transport_mode} color={r.route_color} />
                        <div className="min-w-0 max-w-[162px]">
                          <div
                            className="truncate font-semibold text-[#0D1626] group-hover:text-[var(--hue-accent)]"
                            title={r.route_long_name}
                          >
                            {r.route_long_name}
                          </div>
                          <div className="mt-0.5 flex items-center gap-1.5 text-[11px] text-[#6B7A94]">
                            <span>{fmtDirectionLabel(r.direction_id)}</span>
                            {r.is_circular && (
                              <>
                                <span>·</span>
                                <span className="font-semibold text-[var(--hue-accent)]">Кольцо</span>
                              </>
                            )}
                            {r.is_night && (
                              <>
                                <span>·</span>
                                <span className="font-semibold text-slate-700">Ночной</span>
                              </>
                            )}
                            <span>·</span>
                            <span>{fmtNum(r.track_length_km, 1)} км</span>
                            <span>·</span>
                            <span>{r.stops_cnt} ост.</span>
                            <ConfidenceDot level={r.confidence_level} />
                          </div>
                        </div>
                      </div>
                    </td>
                    <td className="max-w-[116px] truncate px-1.5 py-2.5 text-[#384760]" title={r.operator_name}>
                      {r.operator_name}
                    </td>
                    <td className="px-1.5 py-2.5 text-right whitespace-nowrap">
                      <GradeBadge
                        grade={r.reliability_grade}
                        score={r.valid_headways_cnt > 0 ? r.reliability_score : undefined}
                      />
                    </td>
                    <td className="font-mono-num px-1.5 py-2.5 text-right font-semibold whitespace-nowrap">
                      <span className={ewtColorClass(r.ewt_min)}>{fmtSigned(r.ewt_min, 2, " мин")}</span>
                    </td>
                    <td className="font-mono-num px-1.5 py-2.5 text-right whitespace-nowrap text-[#384760]">
                      {fmtPct(r.headway_adherence_pct)}
                    </td>
                    <td className="font-mono-num px-1.5 py-2.5 text-right whitespace-nowrap text-[#4A5872]">
                      <span className="text-red-700">{fmtPct(r.bunching_rate_pct)}</span>
                      <span className="mx-0.5 text-slate-300">/</span>
                      <span className="text-amber-700">{fmtPct(r.gap_rate_pct)}</span>
                    </td>
                    <td
                      className="font-mono-num px-1.5 py-2.5 text-right whitespace-nowrap text-[#4A5872]"
                      title="Фактический / плановый интервал (мин)"
                    >
                      {fmtNum(r.avg_actual_headway_min, 1)} / {fmtNum(r.avg_scheduled_headway_min, 1)}
                    </td>
                    <td className="font-mono-num px-1.5 py-2.5 text-right whitespace-nowrap text-[#384760]">
                      {fmtSpeed(r.commercial_speed_kmh)}
                    </td>
                    <td className="font-mono-num py-2.5 pr-4 pl-1.5 text-right whitespace-nowrap text-[#4A5872]">
                      <div className="inline-flex items-center gap-1">
                        <span>{fmtInt(r.completed_trips_cnt)}</span>
                        <ChevronRight className="h-3.5 w-3.5 text-[#8A97AE] group-hover:text-[var(--hue-accent)]" />
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
        <PaginationBar
          total={total}
          limit={PAGE_SIZE}
          offset={offset}
          onChangeOffset={setOffset}
          itemLabel="направлений маршрутов"
        />
      </div>
    </div>
  );
}
