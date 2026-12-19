import { useEffect, useState } from "react";
import { ArrowRight, Search, SlidersHorizontal } from "lucide-react";
import { api } from "../lib/api";
import { fmtDec, fmtDurationSec, fmtInt, fmtNum } from "../lib/format";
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

interface BottlenecksPageProps {
  city: CityInfo;
  mode: TransportMode | null;
  initialSegment: BottleneckSegment | null;
  onDataSource: (meta: DataSourceMeta) => void;
  onOpenRoute: (routeId: string, directionId: number) => void;
}

export function BottlenecksPage({
  city,
  mode,
  initialSegment,
  onDataSource,
  onOpenRoute,
}: BottlenecksPageProps) {
  const [items, setItems] = useState<BottleneckSegment[]>([]);
  const [summaryStats, setSummaryStats] = useState<Record<string, number>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [bclass, setBclass] = useState<BottleneckClass | null>(null);
  const [minTrips, setMinTrips] = useState<number>(10);
  const [search, setSearch] = useState("");
  const [colorBy, setColorBy] = useState<BottleneckColorMetric>("speed");
  const [selected, setSelected] = useState<BottleneckSegment | null>(initialSegment);

  useEffect(() => {
    if (initialSegment && initialSegment.city_id === city.city_id) {
      setSelected(initialSegment);
    } else {
      setSelected(null);
    }
  }, [city.city_id, initialSegment]);

  useEffect(() => {
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    api
      .getBottlenecks(
        city.city_id,
        {
          mode,
          bottleneckClass: bclass,
          minTrips,
          search,
          sortBy: "severity_score",
          sortDir: "desc",
          limit: 180,
        },
        ctrl.signal,
      )
      .then((res) => {
        setItems(res.items);
        setSummaryStats(res.summary_stats);
        onDataSource(res.data_source);
        setSelected((prev) => {
          if (prev && prev.city_id === city.city_id) return prev;
          return res.items[0] ?? null;
        });
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err instanceof Error ? err.message : "Ошибка загрузки перегонов");
      })
      .finally(() => setLoading(false));
    return () => ctrl.abort();
  }, [city.city_id, mode, bclass, minTrips, search, onDataSource]);

  return (
    <div className="space-y-4">
      {/* Compact Stats + Filter Bar */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3">
          <div className="flex items-center justify-between gap-1 text-[11px] font-medium text-slate-500 uppercase">
            <span>Хронические заторы</span>
            <InfoPopover
              title="Хронические заторы"
              description="Участки, где транспорт едет медленно почти всегда: медианная скорость ниже 10 км/ч или время проезда минимум в 1.8 раза дольше свободного потока."
              formula="скорость < 10 км/ч  или  TTI ≥ 1.8×"
            />
          </div>
          <div className="font-mono-num mt-1 text-xl font-bold text-red-700">
            {fmtInt(summaryStats.chronic_cnt ?? 0)}
          </div>
          <div className="text-[11px] text-slate-400">Постоянное замедление на участке</div>
        </div>
        <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3">
          <div className="flex items-center justify-between gap-1 text-[11px] font-medium text-slate-500 uppercase">
            <span>Нестабильные участки</span>
            <InfoPopover
              title="Нестабильные участки (высокий BTI)"
              description="Перегоны, где время проезда резко скачет от рейса к рейсу — в 10% худших проездов оно минимум на 45% длиннее обычного, что сбивает интервалы."
              formula="BTI = (P90 − P50) / P50 ≥ 0.45"
            />
          </div>
          <div className="font-mono-num mt-1 text-xl font-bold text-orange-700">
            {fmtInt(summaryStats.erratic_cnt ?? 0)}
          </div>
          <div className="text-[11px] text-slate-400">Непредсказуемые скачки времени</div>
        </div>
        <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3">
          <div className="flex items-center justify-between gap-1 text-[11px] font-medium text-slate-500 uppercase">
            <span>Скорость и замедление</span>
            <InfoPopover
              title="Средняя скорость и коэффициент замедления (TTI)"
              description="TTI (Travel Time Index) показывает, во сколько раз обычный проезд перегона дольше свободного движения без пробок (15-й перцентиль)."
              formula="TTI = P50 / P15 (1.0× = без пробок)"
            />
          </div>
          <div className="font-mono-num mt-1 text-xl font-bold text-slate-900">
            {fmtNum(summaryStats.avg_median_speed_kmh, 1)}{" "}
            <span className="text-xs font-normal text-slate-500">км/ч · {fmtNum(summaryStats.avg_tti, 2)}×</span>
          </div>
          <div className="text-[11px] text-slate-400">По отображаемым перегонам</div>
        </div>
        <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3">
          <div className="flex items-center justify-between gap-1 text-[11px] font-medium text-slate-500 uppercase">
            <span>Потери времени в пробках</span>
            <InfoPopover
              title="Суммарные потери времени транспорта"
              description="Сколько лишних часов все автобусы, трамваи и троллейбусы суммарно потеряли на этих перегонах по сравнению со свободным движением."
              formula="Σ (медиана − P15 своб. потока) × число рейсов"
            />
          </div>
          <div className="font-mono-num mt-1 text-xl font-bold text-slate-900">
            {fmtDec(summaryStats.total_vehicle_delay_hours, 1)}{" "}
            <span className="text-xs font-normal text-slate-500">ТС-часов</span>
          </div>
          <div className="text-[11px] text-slate-400">Сверх свободного проезда</div>
        </div>
      </div>

      {/* Controls */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-xl border border-slate-200/90 bg-white p-3 shadow-2xs">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Остановка или №..."
              className="w-36 rounded-lg border border-slate-200 bg-slate-50/70 py-1.5 pr-2 pl-7 text-xs text-slate-800 placeholder:text-slate-400 focus:border-blue-500 focus:bg-white focus:outline-hidden"
            />
          </div>

          <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-xs">
            {[
              { val: null, label: "Все" },
              { val: "chronic_bottleneck" as BottleneckClass, label: "Хронические" },
              { val: "erratic_congestion" as BottleneckClass, label: "Нестабильные" },
              { val: "moderate_slowdown" as BottleneckClass, label: "Умеренные" },
            ].map((opt) => (
              <button
                key={opt.label}
                type="button"
                onClick={() => setBclass(opt.val)}
                className={`rounded-md px-2 py-1 font-medium whitespace-nowrap ${
                  bclass === opt.val ? "bg-white text-slate-900 shadow-2xs" : "text-slate-500 hover:text-slate-800"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>

          <label className="inline-flex items-center gap-1.5 text-xs whitespace-nowrap text-slate-600">
            <SlidersHorizontal className="h-3.5 w-3.5 text-slate-400" />
            <select
              aria-label="Минимум рейсов"
              value={minTrips}
              onChange={(e) => setMinTrips(Number(e.target.value))}
              className="font-mono-num rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-xs font-medium text-slate-800"
            >
              <option value={5}>≥ 5 рейсов</option>
              <option value={10}>≥ 10 рейсов</option>
              <option value={30}>≥ 30 рейсов</option>
              <option value={100}>≥ 100 рейсов</option>
            </select>
          </label>
        </div>

        <div className="inline-flex items-center gap-0.5 rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-xs whitespace-nowrap">
          <span className="px-1.5 text-[11px] font-medium text-slate-400">Цвет:</span>
          {[
            { id: "speed" as BottleneckColorMetric, label: "Скорость (км/ч)", hint: "Медианная скорость проезда перегона" },
            { id: "tti" as BottleneckColorMetric, label: "Замедление (TTI)", hint: "Во сколько раз дольше свободного потока (P50 / P15)" },
            { id: "bti" as BottleneckColorMetric, label: "Нестабильность (BTI)", hint: "Запас времени на непредсказуемые пробки: (P90 − P50) / P50" },
          ].map((m) => (
            <button
              key={m.id}
              type="button"
              title={m.hint}
              onClick={() => setColorBy(m.id)}
              className={`rounded-md px-2 py-1 font-medium ${
                colorBy === m.id ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-white"
              }`}
            >
              {m.label}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-xs text-red-700">{error}</div>
      )}

      {/* Map + Inspector Split */}
      <div className="grid grid-cols-1 items-stretch gap-5 xl:grid-cols-3">
        <div className="xl:col-span-2">
          <BottlenecksMap
            center={city.center}
            segments={items}
            colorBy={colorBy}
            selectedSegment={selected}
            onSelectSegment={setSelected}
          />
        </div>

        {/* Selected Segment Engineering Inspector */}
        <div className="flex flex-col justify-between rounded-xl border border-slate-200/90 bg-white p-5 shadow-2xs">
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
                <h3 className="mt-3 text-sm font-bold text-slate-900">
                  {selected.from_stop_name} → {selected.to_stop_name}
                </h3>
                <p className="mt-1 text-xs text-slate-500">
                  {selected.operator_name} · {selected.dist_m} м · {fmtInt(selected.trips_cnt)} проездов
                </p>
              </div>

              {/* Speed Ladder */}
              <div className="rounded-lg border border-slate-100 bg-slate-50/80 p-3">
                <div className="text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
                  Профиль скорости (км/ч)
                </div>
                <div className="mt-2.5 space-y-2">
                  {[
                    { label: "Свободный поток (P85)", val: selected.free_flow_speed_kmh, color: "bg-emerald-500" },
                    { label: "Вне пика (медиана)", val: selected.offpeak_median_speed_kmh ?? selected.median_speed_kmh, color: "bg-sky-500" },
                    { label: "Медиана за сутки", val: selected.median_speed_kmh, color: "bg-amber-500" },
                    { label: "Час пик (07–10, 17–20)", val: selected.peak_median_speed_kmh ?? selected.median_speed_kmh, color: "bg-red-600" },
                  ].map((row) => (
                    <div key={row.label} className="space-y-0.5">
                      <div className="flex justify-between text-[11px]">
                        <span className="text-slate-600">{row.label}</span>
                        <span className="font-mono-num font-semibold text-slate-900">{row.val.toFixed(1)} км/ч</span>
                      </div>
                      <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200/80">
                        <div
                          className={`h-full rounded-full ${row.color}`}
                          style={{ width: `${Math.min(100, (row.val / 35) * 100)}%` }}
                        />
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              {/* Time & Variability Grid */}
              <div className="grid grid-cols-3 gap-2 text-center">
                <div className="rounded-lg border border-slate-100 px-2 py-2.5">
                  <div className="flex items-center justify-center gap-1 text-[10px] font-medium text-slate-500">
                    <span>Замедление</span>
                    <InfoPopover
                      title="Индекс замедления (TTI)"
                      description="Во сколько раз обычное время проезда (P50) дольше свободного потока (P15). 2.0× означает, что участок едет в 2 раза медленнее нормы."
                      formula="TTI = P50 / P15"
                    />
                  </div>
                  <div className="font-mono-num mt-0.5 text-sm font-bold whitespace-nowrap text-slate-900">
                    {selected.travel_time_index.toFixed(2)}×
                  </div>
                  <div className="text-[10px] text-slate-400">TTI · P50 / P15</div>
                </div>
                <div className="rounded-lg border border-slate-100 px-2 py-2.5">
                  <div className="flex items-center justify-center gap-1 text-[10px] font-medium text-slate-500">
                    <span>Разброс</span>
                    <InfoPopover
                      title="Индекс нестабильности (BTI)"
                      description="Какой запас времени сверх обычного нужен, чтобы проехать участок в 90% случаев. Высокий BTI (> 0.45) говорит о внезапных заторах."
                      formula="BTI = (P90 − P50) / P50"
                    />
                  </div>
                  <div className="font-mono-num mt-0.5 text-sm font-bold whitespace-nowrap text-slate-900">
                    {selected.buffer_time_index.toFixed(2)}
                  </div>
                  <div className="text-[10px] text-slate-400">BTI · буфер</div>
                </div>
                <div className="rounded-lg border border-slate-100 px-1.5 py-2.5">
                  <div className="text-[10px] font-medium whitespace-nowrap text-slate-500">Обычно / пик</div>
                  <div className="font-mono-num mt-0.5 text-xs font-bold whitespace-nowrap text-slate-900">
                    {selected.median_travel_sec >= 90 || selected.p90_travel_sec >= 90
                      ? `${(selected.median_travel_sec / 60).toFixed(1)}/${(selected.p90_travel_sec / 60).toFixed(1)} мин`
                      : `${Math.round(selected.median_travel_sec)}/${Math.round(selected.p90_travel_sec)} сек`}
                  </div>
                  <div className="text-[10px] whitespace-nowrap text-red-600">+{fmtDurationSec(selected.delay_sec_per_trip)}</div>
                </div>
              </div>

              {/* Rule-based classification rationale */}
              <div className="rounded-lg border border-slate-200/80 bg-slate-50/70 p-3 text-xs leading-relaxed text-slate-700">
                <div className="mb-1 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
                  Основание классификации
                </div>
                {selected.diagnosis}
              </div>

              <button
                type="button"
                onClick={() => onOpenRoute(selected.route_id, selected.direction_id)}
                className="flex w-full items-center justify-center gap-1.5 rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white transition-colors hover:bg-slate-800"
              >
                Открыть паспорт маршрута №{selected.route_short_name}
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
            </div>
          ) : (
            <div className="flex h-full items-center justify-center text-xs text-slate-400">
              {loading ? "Загрузка перегонов..." : "Выберите перегон на карте или в таблице ниже"}
            </div>
          )}
        </div>
      </div>

      {/* Corridor Table */}
      <div className="overflow-hidden rounded-xl border border-slate-200/90 bg-white shadow-2xs">
        <div className="max-h-[340px] overflow-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="sticky top-0 z-10 bg-slate-50">
              <tr className="border-b border-slate-200 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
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
            <tbody className="divide-y divide-slate-100">
              {items.slice(0, 60).map((b) => {
                const isSel =
                  selected?.route_id === b.route_id &&
                  selected?.from_stop_id === b.from_stop_id &&
                  selected?.to_stop_id === b.to_stop_id;
                return (
                  <tr
                    key={`${b.route_id}:${b.direction_id}:${b.from_stop_id}:${b.to_stop_id}`}
                    onClick={() => setSelected(b)}
                    className={`cursor-pointer transition-colors ${
                      isSel ? "bg-blue-50/70" : "hover:bg-slate-50"
                    }`}
                  >
                    <td className="py-2.5 pr-3 pl-4">
                      <RoutePill shortName={b.route_short_name} mode={b.transport_mode} />
                    </td>
                    <td className="max-w-[280px] truncate px-3 py-2.5 font-medium text-slate-900">
                      {b.from_stop_name} → {b.to_stop_name}
                    </td>
                    <td className="font-mono-num px-3 py-2.5 text-right font-semibold text-slate-900">
                      <span className={b.median_speed_kmh < 10 ? "text-red-700" : "text-slate-900"}>
                        {b.median_speed_kmh.toFixed(1)}
                      </span>
                      <span className="mx-1 text-slate-300">/</span>
                      <span className="text-slate-500">{b.peak_median_speed_kmh?.toFixed(1) ?? "—"}</span>
                    </td>
                    <td className="font-mono-num px-3 py-2.5 text-right text-slate-700">
                      {b.travel_time_index.toFixed(2)}×
                    </td>
                    <td className="font-mono-num px-3 py-2.5 text-right text-slate-700">
                      {b.buffer_time_index.toFixed(2)}
                    </td>
                    <td className="font-mono-num px-3 py-2.5 text-right text-red-700">
                      +{fmtDurationSec(b.delay_sec_per_trip)}
                    </td>
                    <td className="font-mono-num px-3 py-2.5 text-right text-slate-500">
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
