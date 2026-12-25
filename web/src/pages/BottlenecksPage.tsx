import { useEffect, useState } from "react";
import { ArrowRight, Search, SlidersHorizontal } from "lucide-react";
import { api } from "../lib/api";
import { fmtDec, fmtDurationSec, fmtInt, fmtNum } from "../lib/format";
import { useDebouncedValue } from "../lib/useDebouncedValue";
import type {
  BottleneckClass,
  BottleneckSegment,
  CityInfo,
  DataSourceMeta,
  TransportMode,
} from "../types/api";
import { BottleneckClassBadge, ModeBadge, RoutePill } from "../components/Badges";
import { type BottleneckColorMetric, BottlenecksMap } from "../components/BottlenecksMap";
import { InfoPopover } from "../components/InfoPopover";
import { WavyProgress } from "../components/WavyProgress";

interface SegmentKey {
  routeId: string;
  directionId: number;
  fromStopId: string;
  toStopId: string;
}

interface BottlenecksPageProps {
  city: CityInfo;
  mode: TransportMode | null;
  bottleneckClass: BottleneckClass | null;
  onChangeBottleneckClass: (cls: BottleneckClass | null) => void;
  searchQuery: string;
  onChangeSearchQuery: (q: string) => void;
  initialSegment: BottleneckSegment | null;
  initialSegmentKey: SegmentKey | null;
  onSelectSegment: (seg: BottleneckSegment | null) => void;
  onDataSource: (meta: DataSourceMeta) => void;
  onOpenRoute: (routeId: string, directionId: number) => void;
  onOpenStop: (stopId: string) => void;
}

function matchesSegmentKey(b: BottleneckSegment, key: SegmentKey): boolean {
  return (
    b.route_id === key.routeId &&
    b.direction_id === key.directionId &&
    b.from_stop_id === key.fromStopId &&
    b.to_stop_id === key.toStopId
  );
}

export function BottlenecksPage({
  city,
  mode,
  bottleneckClass,
  onChangeBottleneckClass,
  searchQuery,
  onChangeSearchQuery,
  initialSegment,
  initialSegmentKey,
  onSelectSegment,
  onDataSource,
  onOpenRoute,
  onOpenStop,
}: BottlenecksPageProps) {
  const [items, setItems] = useState<BottleneckSegment[]>([]);
  const [summaryStats, setSummaryStats] = useState<Record<string, number>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [minTrips, setMinTrips] = useState<number>(10);
  const [colorBy, setColorBy] = useState<BottleneckColorMetric>("speed");
  const debouncedSearch = useDebouncedValue(searchQuery, 250);
  const [selected, setSelected] = useState<BottleneckSegment | null>(
    initialSegment && initialSegment.city_id === city.city_id ? initialSegment : null,
  );

  useEffect(() => {
    if (initialSegment && initialSegment.city_id === city.city_id) {
      setSelected(initialSegment);
    } else if (!initialSegmentKey) {
      setSelected(null);
    }
  }, [city.city_id, initialSegment, initialSegmentKey]);

  useEffect(() => {
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    api
      .getBottlenecks(
        city.city_id,
        {
          mode,
          bottleneckClass,
          minTrips,
          search: debouncedSearch,
          sortBy: "severity_score",
          sortDir: "desc",
          limit: 180,
        },
        ctrl.signal,
      )
      .then((res) => {
        if (ctrl.signal.aborted) return;
        setItems(res.items);
        setSummaryStats(res.summary_stats);
        onDataSource(res.data_source);
        setSelected((prev) => {
          if (initialSegmentKey) {
            const byUrl = res.items.find((it) => matchesSegmentKey(it, initialSegmentKey));
            if (byUrl) return byUrl;
          }
          if (prev && prev.city_id === city.city_id) return prev;
          return res.items[0] ?? null;
        });
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err instanceof Error ? err.message : "Ошибка загрузки перегонов");
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false);
      });
    return () => ctrl.abort();
  }, [city.city_id, mode, bottleneckClass, minTrips, debouncedSearch, initialSegmentKey, onDataSource]);

  const handleSelectSegment = (seg: BottleneckSegment) => {
    setSelected(seg);
    onSelectSegment(seg);
  };

  return (
    <div className="space-y-4">
      {/* Compact Stats + Filter Bar */}
      <div className="grid grid-cols-2 gap-3.5 lg:grid-cols-4">
        <div className="m3e-card px-4 py-3.5">
          <div className="flex items-center justify-between gap-1 text-[11px] font-semibold tracking-wide text-[#4A5872] uppercase">
            <span>Хронические заторы</span>
            <InfoPopover
              title="Хронические заторы"
              description="Участки, где транспорт едет медленно почти всегда: медианная скорость ниже 10 км/ч или время проезда минимум в 1.8 раза дольше свободного потока."
              formula="скорость < 10 км/ч  или  TTI ≥ 1.8×"
            />
          </div>
          <div className="font-mono-num mt-1 text-2xl font-bold text-red-700">
            {fmtInt(summaryStats.chronic_cnt ?? 0)}
          </div>
          <div className="text-[11px] text-[#5B6B84]">Постоянное замедление на участке</div>
        </div>
        <div className="m3e-card px-4 py-3.5">
          <div className="flex items-center justify-between gap-1 text-[11px] font-semibold tracking-wide text-[#4A5872] uppercase">
            <span>Нестабильные участки</span>
            <InfoPopover
              title="Нестабильные участки (высокий BTI)"
              description="Перегоны, где время проезда резко скачет от рейса к рейсу — в 10% худших проездов оно минимум на 45% длиннее обычного, что сбивает интервалы."
              formula="BTI = (P90 − P50) / P50 ≥ 0.45"
            />
          </div>
          <div className="font-mono-num mt-1 text-2xl font-bold text-orange-700">
            {fmtInt(summaryStats.erratic_cnt ?? 0)}
          </div>
          <div className="text-[11px] text-[#5B6B84]">Непредсказуемые скачки времени</div>
        </div>
        <div className="m3e-card px-4 py-3.5">
          <div className="flex items-center justify-between gap-1 text-[11px] font-semibold tracking-wide text-[#4A5872] uppercase">
            <span>Скорость и замедление</span>
            <InfoPopover
              title="Средняя скорость и коэффициент замедления (TTI)"
              description="TTI (Travel Time Index) показывает, во сколько раз обычный проезд перегона дольше свободного движения без пробок (15-й перцентиль)."
              formula="TTI = P50 / P15 (1.0× = без пробок)"
            />
          </div>
          <div className="font-mono-num mt-1 text-2xl font-bold text-[#0D1626]">
            {fmtNum(summaryStats.avg_median_speed_kmh, 1)}{" "}
            <span className="text-xs font-normal text-[#5B6B84]">км/ч · {fmtNum(summaryStats.avg_tti, 2)}×</span>
          </div>
          <div className="text-[11px] text-[#5B6B84]">По отображаемым перегонам</div>
        </div>
        <div className="m3e-card px-4 py-3.5">
          <div className="flex items-center justify-between gap-1 text-[11px] font-semibold tracking-wide text-[#4A5872] uppercase">
            <span>Потери времени в пробках</span>
            <InfoPopover
              title="Суммарные потери времени транспорта"
              description="Сколько лишних часов все автобусы, трамваи и троллейбусы суммарно потеряли на этих перегонах по сравнению со свободным движением."
              formula="Σ (медиана − P15 своб. потока) × число рейсов"
            />
          </div>
          <div className="font-mono-num mt-1 text-2xl font-bold text-[#0D1626]">
            {fmtDec(summaryStats.total_vehicle_delay_hours, 1)}{" "}
            <span className="text-xs font-normal text-[#5B6B84]">ТС-часов</span>
          </div>
          <div className="text-[11px] text-[#5B6B84]">Сверх свободного проезда</div>
        </div>
      </div>

      {/* Controls */}
      <div className="m3e-card flex flex-wrap items-center justify-between gap-2.5 p-3.5">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute top-1/2 left-3 h-3.5 w-3.5 -translate-y-1/2 text-[#6B7A94]" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => onChangeSearchQuery(e.target.value)}
              placeholder="Остановка или №..."
              className="w-40 rounded-full border border-[#0D1626]/10 bg-[#F2F6FC] py-1.5 pr-3 pl-8 text-xs text-[#0D1626] placeholder:text-[#6B7A94] focus:border-[var(--hue-accent)] focus:bg-white focus:outline-hidden"
            />
          </div>

          <div className="m3e-segmented">
            {[
              { val: null, label: "Все" },
              { val: "chronic_bottleneck" as BottleneckClass, label: "Хронические" },
              { val: "erratic_congestion" as BottleneckClass, label: "Нестабильные" },
              { val: "moderate_slowdown" as BottleneckClass, label: "Умеренные" },
            ].map((opt) => (
              <button
                key={opt.label}
                type="button"
                data-active={bottleneckClass === opt.val}
                onClick={() => onChangeBottleneckClass(opt.val)}
                className="m3e-segmented-btn whitespace-nowrap"
              >
                {opt.label}
              </button>
            ))}
          </div>

          <label className="inline-flex items-center gap-1.5 text-xs whitespace-nowrap text-[#4A5872]">
            <SlidersHorizontal className="h-3.5 w-3.5 text-[#6B7A94]" />
            <select
              aria-label="Минимум рейсов"
              value={minTrips}
              onChange={(e) => setMinTrips(Number(e.target.value))}
              className="font-mono-num rounded-full border border-[#0D1626]/10 bg-[#F2F6FC] px-3 py-1.5 text-xs font-semibold text-[#1F2D45]"
            >
              <option value={5}>≥ 5 рейсов</option>
              <option value={10}>≥ 10 рейсов</option>
              <option value={30}>≥ 30 рейсов</option>
              <option value={100}>≥ 100 рейсов</option>
            </select>
          </label>
        </div>

        <div className="m3e-segmented inline-flex items-center gap-0.5 whitespace-nowrap">
          <span className="px-2 text-[11px] font-semibold text-[#5B6B84]">Цвет:</span>
          {[
            { id: "speed" as BottleneckColorMetric, label: "Скорость (км/ч)", hint: "Медианная скорость проезда перегона" },
            { id: "tti" as BottleneckColorMetric, label: "Замедление (TTI)", hint: "Во сколько раз дольше свободного потока (P50 / P15)" },
            { id: "bti" as BottleneckColorMetric, label: "Нестабильность (BTI)", hint: "Запас времени на непредсказуемые пробки: (P90 − P50) / P50" },
          ].map((m) => (
            <button
              key={m.id}
              type="button"
              title={m.hint}
              data-active={colorBy === m.id}
              onClick={() => setColorBy(m.id)}
              className="m3e-segmented-btn"
            >
              {m.label}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div className="m3e-card border-red-200 bg-red-50/90 p-4 text-xs text-red-800">{error}</div>
      )}

      {/* Map + Inspector Split */}
      <div className="grid grid-cols-1 items-stretch gap-5 xl:grid-cols-3">
        <div className="xl:col-span-2">
          <BottlenecksMap
            center={city.center}
            segments={items}
            colorBy={colorBy}
            selectedSegment={selected}
            onSelectSegment={handleSelectSegment}
          />
        </div>

        {/* Selected Segment Engineering Inspector */}
        <div className="m3e-card flex flex-col justify-between p-5">
          {selected ? (
            <div className="space-y-4">
              <div>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <RoutePill shortName={selected.route_short_name} mode={selected.transport_mode} />
                    <ModeBadge mode={selected.transport_mode} compact />
                  </div>
                  <BottleneckClassBadge cls={selected.bottleneck_class} />
                </div>
                <h3 className="mt-3 text-[15px] font-bold tracking-tight text-[#0D1626]">
                  <button
                    type="button"
                    onClick={() => onOpenStop(selected.from_stop_id)}
                    className="text-left underline decoration-[#0D1626]/20 underline-offset-2 transition-colors hover:text-[var(--hue-accent)]"
                    title="Открыть статистику начальной остановки перегона"
                  >
                    {selected.from_stop_name}
                  </button>
                  {" → "}
                  <button
                    type="button"
                    onClick={() => onOpenStop(selected.to_stop_id)}
                    className="text-left underline decoration-[#0D1626]/20 underline-offset-2 transition-colors hover:text-[var(--hue-accent)]"
                    title="Открыть статистику конечной остановки перегона"
                  >
                    {selected.to_stop_name}
                  </button>
                </h3>
                <p className="mt-1 text-xs text-[#4A5872]">
                  {selected.operator_name} · {selected.dist_m} м · {fmtInt(selected.trips_cnt)} проездов
                </p>
              </div>

              {/* Speed Ladder */}
              <div className="m3e-tonal-tile p-3.5">
                <div className="text-[11px] font-semibold tracking-wide text-[#4A5872] uppercase">
                  Профиль скорости (км/ч)
                </div>
                <div className="mt-2.5 space-y-2.5">
                  {[
                    { label: "Свободный поток (P85)", val: selected.free_flow_speed_kmh, color: "#059669" },
                    { label: "Вне пика (медиана)", val: selected.offpeak_median_speed_kmh ?? selected.median_speed_kmh, color: "#0284C7" },
                    { label: "Медиана за сутки", val: selected.median_speed_kmh, color: "#D97706" },
                    { label: "Час пик (07–10, 17–20)", val: selected.peak_median_speed_kmh ?? selected.median_speed_kmh, color: "#DC2626" },
                  ].map((row) => (
                    <div key={row.label} className="space-y-1">
                      <div className="flex justify-between text-[11px]">
                        <span className="text-[#384760]">{row.label}</span>
                        <span className="font-mono-num font-bold text-[#0D1626]">{row.val.toFixed(1)} км/ч</span>
                      </div>
                      <WavyProgress value={(row.val / 35) * 100} color={row.color} />
                    </div>
                  ))}
                </div>
              </div>

              {/* Time & Variability Grid */}
              <div className="grid grid-cols-3 gap-2 text-center">
                <div className="m3e-tonal-tile px-2 py-2.5">
                  <div className="flex items-center justify-center gap-1 text-[10px] font-medium text-[#5B6B84]">
                    <span>Замедление</span>
                    <InfoPopover
                      title="Индекс замедления (TTI)"
                      description="Во сколько раз обычное время проезда (P50) дольше свободного потока (P15). 2.0× означает, что участок едет в 2 раза медленнее нормы."
                      formula="TTI = P50 / P15"
                    />
                  </div>
                  <div className="font-mono-num mt-0.5 text-sm font-bold whitespace-nowrap text-[#0D1626]">
                    {selected.travel_time_index.toFixed(2)}×
                  </div>
                  <div className="text-[10px] text-[#6B7A94]">TTI · P50 / P15</div>
                </div>
                <div className="m3e-tonal-tile px-2 py-2.5">
                  <div className="flex items-center justify-center gap-1 text-[10px] font-medium text-[#5B6B84]">
                    <span>Разброс</span>
                    <InfoPopover
                      title="Индекс нестабильности (BTI)"
                      description="Какой запас времени сверх обычного нужен, чтобы проехать участок в 90% случаев. Высокий BTI (> 0.45) говорит о внезапных заторах."
                      formula="BTI = (P90 − P50) / P50"
                    />
                  </div>
                  <div className="font-mono-num mt-0.5 text-sm font-bold whitespace-nowrap text-[#0D1626]">
                    {selected.buffer_time_index.toFixed(2)}
                  </div>
                  <div className="text-[10px] text-[#6B7A94]">BTI · буфер</div>
                </div>
                <div className="m3e-tonal-tile px-1.5 py-2.5">
                  <div className="text-[10px] font-medium whitespace-nowrap text-[#5B6B84]">Обычно / пик</div>
                  <div className="font-mono-num mt-0.5 text-xs font-bold whitespace-nowrap text-[#0D1626]">
                    {selected.median_travel_sec >= 90 || selected.p90_travel_sec >= 90
                      ? `${(selected.median_travel_sec / 60).toFixed(1)}/${(selected.p90_travel_sec / 60).toFixed(1)} мин`
                      : `${Math.round(selected.median_travel_sec)}/${Math.round(selected.p90_travel_sec)} сек`}
                  </div>
                  <div className="text-[10px] whitespace-nowrap text-red-600">+{fmtDurationSec(selected.delay_sec_per_trip)}</div>
                </div>
              </div>

              {/* Rule-based classification rationale */}
              <div className="m3e-tonal-tile p-3.5 text-xs leading-relaxed text-[#384760]">
                <div className="mb-1 text-[11px] font-semibold tracking-wide text-[#5B6B84] uppercase">
                  Основание классификации
                </div>
                {selected.diagnosis}
              </div>

              <button
                type="button"
                onClick={() => onOpenRoute(selected.route_id, selected.direction_id)}
                className="m3e-chroma-pill flex w-full items-center justify-center gap-1.5 rounded-full bg-[var(--hue-accent)] px-4 py-2.5 text-xs font-bold text-white transition-all hover:brightness-105"
              >
                Открыть паспорт маршрута №{selected.route_short_name}
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
            </div>
          ) : (
            <div className="flex h-full items-center justify-center text-xs text-[#6B7A94]">
              {loading ? "Загрузка перегонов..." : "Выберите перегон на карте или в таблице ниже"}
            </div>
          )}
        </div>
      </div>

      {/* Corridor Table */}
      <div className="m3e-card overflow-hidden">
        <div className="max-h-[340px] overflow-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="sticky top-0 z-10 bg-[#F2F6FC]">
              <tr className="border-b border-[#0D1626]/8 text-[11px] font-semibold tracking-wide text-[#4A5872] uppercase">
                <th className="py-2.5 pr-3 pl-4">Маршрут</th>
                <th className="px-3 py-2.5">Перегон</th>
                <th className="px-3 py-2.5 text-right">Скорость (обычн. / пик)</th>
                <th className="px-3 py-2.5 text-right">Замедление (TTI)</th>
                <th className="px-3 py-2.5 text-right">Разброс (BTI)</th>
                <th className="px-3 py-2.5 text-right">Потеря / рейс</th>
                <th className="px-3 py-2.5 text-right">Рейсы</th>
                <th className="py-2.5 pr-4 pl-3">Статус</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#0D1626]/6">
              {items.slice(0, 60).map((b) => {
                const isSel =
                  selected?.route_id === b.route_id &&
                  selected?.direction_id === b.direction_id &&
                  selected?.from_stop_id === b.from_stop_id &&
                  selected?.to_stop_id === b.to_stop_id;
                return (
                  <tr
                    key={`${b.route_id}:${b.direction_id}:${b.from_stop_id}:${b.to_stop_id}`}
                    onClick={() => handleSelectSegment(b)}
                    className={`cursor-pointer transition-colors ${
                      isSel ? "bg-[var(--hue-container)]/55" : "hover:bg-[#EDF2FA]/75"
                    }`}
                  >
                    <td className="py-2.5 pr-3 pl-4">
                      <RoutePill shortName={b.route_short_name} mode={b.transport_mode} />
                    </td>
                    <td className="max-w-[280px] truncate px-3 py-2.5 font-medium text-[#0D1626]">
                      {b.from_stop_name} → {b.to_stop_name}
                    </td>
                    <td className="font-mono-num px-3 py-2.5 text-right font-semibold text-[#0D1626]">
                      <span className={b.median_speed_kmh < 10 ? "text-red-700" : "text-[#0D1626]"}>
                        {b.median_speed_kmh.toFixed(1)}
                      </span>
                      <span className="mx-1 text-slate-300">/</span>
                      <span className="text-[#5B6B84]">{b.peak_median_speed_kmh?.toFixed(1) ?? "—"}</span>
                    </td>
                    <td className="font-mono-num px-3 py-2.5 text-right text-[#384760]">
                      {b.travel_time_index.toFixed(2)}×
                    </td>
                    <td className="font-mono-num px-3 py-2.5 text-right text-[#384760]">
                      {b.buffer_time_index.toFixed(2)}
                    </td>
                    <td className="font-mono-num px-3 py-2.5 text-right text-red-700">
                      +{fmtDurationSec(b.delay_sec_per_trip)}
                    </td>
                    <td className="font-mono-num px-3 py-2.5 text-right text-[#5B6B84]">
                      {fmtInt(b.trips_cnt)}
                    </td>
                    <td className="py-2.5 pr-4 pl-3">
                      <BottleneckClassBadge cls={b.bottleneck_class} />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
