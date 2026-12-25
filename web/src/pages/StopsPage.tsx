import { useEffect, useState } from "react";
import { ArrowUpDown, ChevronRight, Search } from "lucide-react";
import { api } from "../lib/api";
import { ewtColorClass, fmtInt, fmtNum, fmtPct, fmtSigned } from "../lib/format";
import { useDebouncedValue } from "../lib/useDebouncedValue";
import type {
  DataSourceMeta,
  StopDetailResponse,
  StopSummary,
  StopsListResponse,
  TransportMode,
} from "../types/api";
import { ModeBadge } from "../components/Badges";
import { KpiCard } from "../components/KpiCard";
import { PaginationBar } from "../components/PaginationBar";
import { StopDetailView } from "../components/StopDetailView";

interface StopsPageProps {
  cityId: string;
  mode: TransportMode | null;
  selectedStopId: string | null;
  onSelectStop: (stopId: string) => void;
  onCloseStop: () => void;
  searchQuery: string;
  onChangeSearchQuery: (q: string) => void;
  includeUnobserved: boolean;
  onToggleIncludeUnobserved: (next: boolean) => void;
  onOpenRoute: (routeId: string, directionId: number) => void;
  onOpenLocation: (lat: number, lon: number) => void;
  onDataSource: (meta: DataSourceMeta) => void;
}

const PAGE_SIZE = 100;

export function StopsPage({
  cityId,
  mode,
  selectedStopId,
  onSelectStop,
  onCloseStop,
  searchQuery,
  onChangeSearchQuery,
  includeUnobserved,
  onToggleIncludeUnobserved,
  onOpenRoute,
  onOpenLocation,
  onDataSource,
}: StopsPageProps) {
  const [stops, setStops] = useState<StopSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [summaryStats, setSummaryStats] = useState<StopsListResponse["summary_stats"]>({
    active_stops_cnt: 0,
    multimodal_stops_cnt: 0,
    avg_peak_veh_per_hour: 0,
    avg_ewt_min: 0,
    avg_adherence_pct: 0,
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [sortBy, setSortBy] = useState<string>("actual_departures_per_hour_peak");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");

  const [detail, setDetail] = useState<StopDetailResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  const debouncedSearch = useDebouncedValue(searchQuery, 250);
  const filterKey = `${cityId}|${mode ?? ""}|${debouncedSearch}|${includeUnobserved ? 1 : 0}|${sortBy}|${sortDir}`;
  const [paging, setPaging] = useState<{ key: string; offset: number }>({ key: filterKey, offset: 0 });
  const offset = paging.key === filterKey ? paging.offset : 0;
  const setOffset = (nextOffset: number) => setPaging({ key: filterKey, offset: nextOffset });

  useEffect(() => {
    if (selectedStopId) return;
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    api
      .getStops(
        cityId,
        {
          mode,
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
        setStops(res.items);
        setTotal(res.total);
        setSummaryStats(res.summary_stats);
        onDataSource(res.data_source);
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err instanceof Error ? err.message : "Ошибка загрузки остановок");
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false);
      });
    return () => ctrl.abort();
  }, [cityId, mode, debouncedSearch, includeUnobserved, sortBy, sortDir, offset, selectedStopId, onDataSource]);

  useEffect(() => {
    if (!selectedStopId) {
      setDetail(null);
      setDetailError(null);
      return;
    }
    const ctrl = new AbortController();
    setDetailLoading(true);
    setDetailError(null);
    api
      .getStopDetail(cityId, selectedStopId, ctrl.signal)
      .then((res) => {
        if (ctrl.signal.aborted) return;
        setDetail(res);
        onDataSource(res.data_source);
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setDetail(null);
        setDetailError(err instanceof Error ? err.message : "Остановка не найдена");
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setDetailLoading(false);
      });
    return () => ctrl.abort();
  }, [cityId, selectedStopId, onDataSource]);

  const toggleSort = (col: string, defaultDir: "asc" | "desc" = "desc") => {
    if (sortBy === col) {
      setSortDir((prev) => (prev === "asc" ? "desc" : "asc"));
    } else {
      setSortBy(col);
      setSortDir(defaultDir);
    }
  };

  if (selectedStopId) {
    return (
      <StopDetailView
        detail={detail}
        loading={detailLoading}
        error={detailError}
        onClose={onCloseStop}
        onSelectStop={onSelectStop}
        onOpenRoute={onOpenRoute}
        onOpenLocation={onOpenLocation}
      />
    );
  }

  const hasActiveStops = summaryStats.active_stops_cnt > 0;

  return (
    <div className="space-y-4">
      {/* KPI Summary Strip */}
      <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard
          label="Остановок в выборке"
          value={fmtInt(total)}
          accent="blue"
          subtitle={`Активных с GPS-интервалами: ${fmtInt(summaryStats.active_stops_cnt)}`}
          help={{
            description:
              "Общее число остановочных платформ города по текущему фильтру. Переключатель «Все остановки GTFS» добавляет платформы, где ещё накапливаются GPS-наблюдения.",
          }}
        />
        <KpiCard
          label="Средний поток в час пик"
          value={hasActiveStops ? fmtNum(summaryStats.avg_peak_veh_per_hour, 1) : "—"}
          unit={hasActiveStops ? "ТС/ч" : undefined}
          accent={hasActiveStops ? "emerald" : "default"}
          subtitle="Средняя интенсивность прибытий на активную платформу"
          help={{
            description:
              "Сколько транспортных средств в среднем приходит за час на одну активную остановочную платформу в часы пик (07–10 и 17–20).",
          }}
        />
        <KpiCard
          label="Мультимодальные узлы"
          value={fmtInt(summaryStats.multimodal_stops_cnt)}
          accent="default"
          subtitle="Совмещённые платформы ≥ 2 видов транспорта"
          help={{
            description:
              "Остановочные пункты, где на одной платформе пересекаются сразу несколько видов наземного транспорта (например, автобус + троллейбус или трамвай).",
          }}
        />
        <KpiCard
          label="Лишнее ожидание / график"
          value={hasActiveStops ? fmtSigned(summaryStats.avg_ewt_min, 2) : "—"}
          unit={hasActiveStops ? "мин" : undefined}
          accent={
            !hasActiveStops
              ? "default"
              : summaryStats.avg_ewt_min <= 1.0
                ? "emerald"
                : summaryStats.avg_ewt_min <= 1.8
                  ? "amber"
                  : "red"
          }
          subtitle={
            hasActiveStops
              ? `Средняя регулярность по остановкам: ${fmtPct(summaryStats.avg_adherence_pct)}`
              : "Нет накопленных интервалов"
          }
          help={{
            description:
              "Среднее лишнее время ожидания (EWT) и процент соблюдения плановых интервалов на остановках выбранного среза.",
          }}
        />
      </div>

      {/* Search + Unobserved Toggle */}
      <div className="m3e-card flex flex-wrap items-center justify-between gap-3 p-3.5">
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="relative">
            <Search className="pointer-events-none absolute top-1/2 left-3.5 h-3.5 w-3.5 -translate-y-1/2 text-[#6B7A94]" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => onChangeSearchQuery(e.target.value)}
              placeholder="Название остановки, код, ID или № маршрута..."
              className="w-72 rounded-full border border-[#0D1626]/10 bg-[#F2F6FC] py-1.5 pr-3.5 pl-9 text-xs text-[#0D1626] placeholder:text-[#6B7A94] focus:border-[var(--hue-accent)] focus:bg-white focus:outline-hidden"
            />
          </div>

          <div className="m3e-segmented" role="group" aria-label="Покрытие остановок">
            <button
              type="button"
              data-active={!includeUnobserved}
              onClick={() => onToggleIncludeUnobserved(false)}
              className="m3e-segmented-btn"
            >
              С GPS-статистикой
            </button>
            <button
              type="button"
              data-active={includeUnobserved}
              onClick={() => onToggleIncludeUnobserved(true)}
              className="m3e-segmented-btn"
            >
              Все остановки GTFS
            </button>
          </div>
        </div>

        <span className="text-xs text-[#4A5872]">
          Найдено: <span className="font-mono-num font-bold text-[#0D1626]">{fmtInt(total)}</span> платформ
        </span>
      </div>

      {error && (
        <div className="m3e-card border-red-200 bg-red-50/90 p-4 text-xs text-red-800">{error}</div>
      )}

      {/* Stops Table */}
      <div className="m3e-card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-[#0D1626]/8 bg-[#F2F6FC] text-[10.5px] font-semibold tracking-wide text-[#4A5872] uppercase">
                <th className="py-3 pr-2 pl-4 whitespace-nowrap">
                  <button
                    type="button"
                    onClick={() => toggleSort("stop_name", "asc")}
                    className="inline-flex items-center gap-1 uppercase hover:text-[#0D1626]"
                  >
                    Остановка <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="px-2 py-3 whitespace-nowrap">Транспорт</th>
                <th className="px-2 py-3 whitespace-nowrap">
                  <button
                    type="button"
                    onClick={() => toggleSort("directions_cnt", "desc")}
                    className="inline-flex items-center gap-1 uppercase hover:text-[#0D1626]"
                  >
                    Маршруты и напр. <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="px-2 py-3 text-right whitespace-nowrap">
                  <button
                    type="button"
                    onClick={() => toggleSort("actual_departures_per_hour_peak", "desc")}
                    className="inline-flex items-center gap-1 uppercase hover:text-[#0D1626]"
                    title="Фактическое и плановое число прибытий ТС/ч в часы пик"
                  >
                    ТС/ч в пик (факт / план) <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="px-2 py-3 text-right whitespace-nowrap">
                  <button
                    type="button"
                    onClick={() => toggleSort("actual_departures_per_hour_avg", "desc")}
                    className="inline-flex items-center gap-1 uppercase hover:text-[#0D1626]"
                  >
                    ТС/ч средн. <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="px-2 py-3 text-right whitespace-nowrap">
                  <button
                    type="button"
                    onClick={() => toggleSort("stop_ewt_min", "asc")}
                    className="inline-flex items-center gap-1 uppercase hover:text-[#0D1626]"
                  >
                    Лишн. ож. <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="py-3 pr-4 pl-2 text-right whitespace-nowrap">
                  <button
                    type="button"
                    onClick={() => toggleSort("stop_adherence_pct", "desc")}
                    className="inline-flex items-center gap-1 uppercase hover:text-[#0D1626]"
                  >
                    В графике <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#0D1626]/6">
              {loading && stops.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-10 text-center text-[#6B7A94]">
                    Загрузка статистики остановок...
                  </td>
                </tr>
              ) : stops.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-10 text-center text-[#6B7A94]">
                    По заданным фильтрам остановки не найдены.
                  </td>
                </tr>
              ) : (
                stops.map((st) => (
                  <tr
                    key={st.stop_id}
                    onClick={() => onSelectStop(st.stop_id)}
                    className="group cursor-pointer transition-colors hover:bg-[#EDF2FA]/75"
                  >
                    <td className="py-2.5 pr-2 pl-4">
                      <div className="max-w-[230px]">
                        <div
                          className="truncate font-semibold text-[#0D1626] group-hover:text-[var(--hue-accent)]"
                          title={st.stop_name}
                        >
                          {st.stop_name}
                        </div>
                        <div className="mt-0.5 flex items-center gap-1.5 text-[11px] text-[#6B7A94]">
                          <span className="font-mono-num">
                            {st.stop_code ? `Код ${st.stop_code}` : `ID ${st.stop_id}`}
                          </span>
                          {st.valid_headways_cnt > 0 && (
                            <>
                              <span>·</span>
                              <span className="font-mono-num">{fmtInt(st.valid_headways_cnt)} инт.</span>
                            </>
                          )}
                        </div>
                      </div>
                    </td>
                    <td className="px-2 py-2.5">
                      <div className="flex flex-wrap gap-1">
                        {st.modes.map((m) => (
                          <ModeBadge key={m} mode={m} compact />
                        ))}
                      </div>
                    </td>
                    <td className="max-w-[240px] px-2 py-2.5">
                      <div className="text-[11px] font-semibold text-[#1F2D45]">
                        {st.routes_cnt} маршр. · {st.directions_cnt} напр.
                      </div>
                      <div className="truncate text-[11px] text-[#5B6B84]" title={st.routes.join(", ")}>
                        {st.routes.slice(0, 9).join(", ")}
                        {st.routes.length > 9 ? ` +${st.routes.length - 9}` : ""}
                      </div>
                    </td>
                    <td className="font-mono-num px-2 py-2.5 text-right whitespace-nowrap">
                      <b className="text-[#0D1626]">{st.actual_departures_per_hour_peak.toFixed(1)}</b>
                      <span className="mx-1 text-slate-300">/</span>
                      <span className="text-[#5B6B84]">{st.scheduled_departures_per_hour_peak.toFixed(1)}</span>
                    </td>
                    <td className="font-mono-num px-2 py-2.5 text-right whitespace-nowrap text-[#384760]">
                      {st.actual_departures_per_hour_avg.toFixed(1)}
                    </td>
                    <td className="font-mono-num px-2 py-2.5 text-right whitespace-nowrap font-semibold">
                      <span className={ewtColorClass(st.stop_ewt_min)}>{fmtSigned(st.stop_ewt_min, 2, " мин")}</span>
                    </td>
                    <td className="font-mono-num py-2.5 pr-4 pl-2 text-right whitespace-nowrap text-[#384760]">
                      <div className="inline-flex items-center gap-1">
                        <span>{fmtPct(st.stop_adherence_pct)}</span>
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
          itemLabel="остановок"
        />
      </div>
    </div>
  );
}
