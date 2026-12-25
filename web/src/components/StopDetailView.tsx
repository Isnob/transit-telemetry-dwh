import { useEffect, useMemo, useState } from "react";
import {
  Area,
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  Accessibility,
  ArrowLeft,
  ArrowRight,
  Compass,
  Info,
  Layers,
  MapPin,
  Radar,
  Search,
  Signpost,
} from "lucide-react";
import {
  ewtColorClass,
  fmtDirectionLabel,
  fmtInt,
  fmtNum,
  fmtPct,
  fmtSigned,
  formatCorridorLabel,
  getModeMeta,
  pluralRu,
  wheelchairLabelRu,
} from "../lib/format";
import type { StopDetailResponse, StopRouteDirectionStat } from "../types/api";
import { ModeBadge, RoutePill } from "./Badges";
import { InfoPopover } from "./InfoPopover";
import { StopMap } from "./StopMap";
import { WavyProgress } from "./WavyProgress";

interface StopDetailViewProps {
  detail: StopDetailResponse | null;
  loading: boolean;
  error: string | null;
  onClose: () => void;
  onSelectStop: (stopId: string) => void;
  onOpenRoute: (routeId: string, directionId: number) => void;
  onOpenLocation: (lat: number, lon: number) => void;
}

export function StopDetailView({
  detail,
  loading,
  error,
  onClose,
  onSelectStop,
  onOpenRoute,
  onOpenLocation,
}: StopDetailViewProps) {
  const [hourlyView, setHourlyView] = useState<"arrivals" | "wait">("arrivals");
  const [dirSearch, setDirSearch] = useState("");
  const [selectedCorridor, setSelectedCorridor] = useState<string | null>(null);

  useEffect(() => {
    setDirSearch("");
    setSelectedCorridor(null);
  }, [detail?.summary.stop_id]);

  const corridorDirectionsMap = useMemo(() => {
    const map = new Map<string, StopRouteDirectionStat[]>();
    if (!detail) return map;
    for (const d of detail.directions) {
      const lbl = formatCorridorLabel(d);
      const list = map.get(lbl);
      if (list) list.push(d);
      else map.set(lbl, [d]);
    }
    return map;
  }, [detail]);

  const filteredDirections = useMemo(() => {
    if (!detail) return [];
    const q = dirSearch.trim().toLowerCase();
    return detail.directions.filter((d) => {
      if (selectedCorridor && formatCorridorLabel(d) !== selectedCorridor) {
        return false;
      }
      if (!q) return true;
      return (
        d.route_short_name.toLowerCase().includes(q) ||
        d.route_long_name.toLowerCase().includes(q) ||
        (d.destination_stop_name ?? "").toLowerCase().includes(q) ||
        (d.origin_stop_name ?? "").toLowerCase().includes(q) ||
        d.operator_name.toLowerCase().includes(q)
      );
    });
  }, [detail, dirSearch, selectedCorridor]);

  const peakHourPoint = useMemo(() => {
    if (!detail) return null;
    let best = detail.hourly_profile[0] ?? null;
    for (const pt of detail.hourly_profile) {
      if (best && pt.avg_arrivals_cnt > best.avg_arrivals_cnt) best = pt;
    }
    return best && best.avg_arrivals_cnt > 0 ? best : null;
  }, [detail]);

  const backButton = (
    <button
      type="button"
      onClick={onClose}
      className="inline-flex items-center gap-1.5 rounded-full bg-white px-4 py-2 text-xs font-semibold text-[#1F2D45] shadow-2xs ring-1 ring-[#0D1626]/8 transition-colors hover:bg-[#EDF2FA]"
    >
      <ArrowLeft className="h-3.5 w-3.5" /> Все остановки
    </button>
  );

  if (loading || (!detail && !error)) {
    return (
      <div className="space-y-4">
        {backButton}
        <div className="m3e-card h-96 animate-pulse" />
      </div>
    );
  }

  if (error || !detail) {
    return (
      <div className="space-y-4">
        {backButton}
        <div className="m3e-card border-red-200 bg-red-50/90 p-5 text-xs text-red-800">
          {error ?? "Не удалось загрузить статистику остановки"}
        </div>
      </div>
    );
  }

  const s = detail.summary;
  const sameNamePlatforms = detail.nearby_platforms.filter((p) => p.is_same_name);
  const peakRate =
    s.actual_departures_per_hour_peak > 0
      ? s.actual_departures_per_hour_peak
      : s.scheduled_departures_per_hour_peak;
  const jointWaitMin = peakRate > 0 ? 60.0 / peakRate : null;
  const maxCorridorRate = Math.max(
    1,
    ...detail.corridors.map((c) => Math.max(c.actual_vehicles_per_hour_peak, c.scheduled_vehicles_per_hour_peak)),
  );
  const wheelchairText = wheelchairLabelRu(s.wheelchair_boarding);
  const hasTelemetry = s.valid_headways_cnt > 0 || s.total_arrivals_cnt > 0;

  return (
    <div className="space-y-5">
      {/* Back + Opposite Platform Quick Switcher */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        {backButton}

        {sameNamePlatforms.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-xs font-medium text-[#5B6B84]">Другие платформы этой остановки:</span>
            {sameNamePlatforms.slice(0, 3).map((p) => (
              <button
                key={p.stop_id}
                type="button"
                onClick={() => onSelectStop(p.stop_id)}
                className="inline-flex items-center gap-1.5 rounded-full bg-[var(--hue-container)] px-3 py-1.5 text-xs font-semibold text-[var(--hue-on-container)] transition-transform hover:brightness-98 active:scale-97"
              >
                <MapPin className="h-3 w-3" />
                <span>
                  ID {p.stop_id} ({p.distance_m} м · {p.actual_departures_per_hour_peak.toFixed(1)} ТС/ч)
                </span>
              </button>
            ))}
          </div>
        )}
      </div>

      {!hasTelemetry && (
        <div className="m3e-card flex items-start gap-3 border-amber-200 bg-amber-50/85 p-4 text-xs text-amber-950">
          <Info className="mt-0.5 h-4 w-4 flex-shrink-0 text-amber-600" />
          <div>
            <span className="font-semibold">По этой платформе пока нет накопленных GPS-прибытий.</span>{" "}
            Отображены маршруты, направления и плановая частота подвоза из справочника GTFS Static.
          </div>
        </div>
      )}

      {/* Stop Passport Header */}
      <div className="m3e-card p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              {s.modes.map((m) => (
                <ModeBadge key={m} mode={m} />
              ))}
              {s.stop_code && (
                <span className="font-mono-num rounded-full bg-[#EDF2FA] px-2.5 py-0.5 text-xs font-semibold text-[#384760]">
                  Код {s.stop_code}
                </span>
              )}
              <span className="font-mono-num text-xs text-[#6B7A94]">ID: {s.stop_id}</span>
              {wheelchairText && (
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-800">
                  <Accessibility className="h-3 w-3" />
                  {wheelchairText}
                </span>
              )}
            </div>
            <h2 className="text-xl font-bold tracking-tight text-[#0D1626]">{s.stop_name}</h2>
            <p className="text-xs text-[#4A5872]">
              Обслуживает <b className="font-mono-num text-[#0D1626]">{s.routes_cnt}</b>{" "}
              {pluralRu(s.routes_cnt, "маршрут", "маршрута", "маршрутов")} (
              <b className="font-mono-num text-[#0D1626]">{s.directions_cnt}</b>{" "}
              {pluralRu(s.directions_cnt, "направление", "направления", "направлений")}) · Координаты{" "}
              <span className="font-mono-num">
                {s.stop_lat.toFixed(5)}, {s.stop_lon.toFixed(5)}
              </span>{" "}
              · Зафиксировано <b className="font-mono-num text-[#0D1626]">{fmtInt(s.total_arrivals_cnt)}</b> прибытий за{" "}
              <b className="font-mono-num text-[#0D1626]">{fmtInt(s.observed_days_cnt)}</b>{" "}
              {pluralRu(s.observed_days_cnt, "день", "дня", "дней")}
            </p>
          </div>

          <button
            type="button"
            onClick={() => onOpenLocation(s.stop_lat, s.stop_lon)}
            className="inline-flex items-center gap-1.5 rounded-full bg-[var(--hue-container)] px-3.5 py-2 text-xs font-semibold text-[var(--hue-on-container)] transition-all hover:brightness-97 active:scale-98"
            title="Открыть /location-score в радиусе 500 м от этой остановки"
          >
            <Radar className="h-3.5 w-3.5" />
            <span>Оценка доступности района</span>
            <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>

        {/* 4 Key Stop Arrival & Reliability Metrics */}
        <div className="mt-5 grid grid-cols-1 gap-3.5 border-t border-[#0D1626]/7 pt-4 sm:grid-cols-2 xl:grid-cols-4">
          <div className="m3e-tonal-tile p-3.5">
            <div className="flex items-center justify-between text-[11px] font-semibold text-[#4A5872] uppercase">
              <span>Прибытий в час пик</span>
              <InfoPopover
                title="Среднее число ТС/ч в час пик"
                description="Сколько автобусов, троллейбусов и трамваев суммарно приходит на эту платформу за час в утренний и вечерний пик (07–10 и 17–20) по факту GPS и по расписанию."
              />
            </div>
            <div className="mt-1.5 flex items-baseline gap-1.5">
              <span className="font-mono-num text-2xl font-bold text-[#0D1626]">
                {s.actual_departures_per_hour_peak.toFixed(1)}
              </span>
              <span className="text-xs font-semibold text-[#5B6B85]">
                ТС/ч · план {s.scheduled_departures_per_hour_peak.toFixed(1)}
              </span>
            </div>
            <div className="mt-1.5 text-[11px] text-[#5B6B84]">
              {jointWaitMin !== null ? (
                s.actual_departures_per_hour_peak > 0 ? (
                  <>
                    Транспорт подходит в среднем <b>~каждые {jointWaitMin.toFixed(1)} мин</b>
                    {s.supply_delivery_pct !== null ? ` (${s.supply_delivery_pct.toFixed(0)}% плана)` : ""}
                  </>
                ) : (
                  <>
                    По расписанию <b>~каждые {jointWaitMin.toFixed(1)} мин</b> (нет GPS-интервалов)
                  </>
                )
              ) : (
                "Нет активных рейсов"
              )}
            </div>
          </div>

          <div className="m3e-tonal-tile p-3.5">
            <div className="flex items-center justify-between text-[11px] font-semibold text-[#4A5872] uppercase">
              <span>Днём (07–22) / Среднее</span>
              <InfoPopover
                title="Дневная и среднечасовая интенсивность"
                description="Среднее число прибывающих машин в час в дневное окно (07:00–22:00) и в среднем по всем часам работы маршрутов на остановке."
              />
            </div>
            <div className="mt-1.5 flex items-baseline gap-1.5">
              <span className="font-mono-num text-2xl font-bold text-[#0D1626]">
                {s.actual_departures_per_hour_day.toFixed(1)}
              </span>
              <span className="text-xs font-semibold text-[#5B6B85]">
                ТС/ч днём · {s.actual_departures_per_hour_avg.toFixed(1)} средн.
              </span>
            </div>
            <div className="mt-1.5 text-[11px] text-[#5B6B84]">
              По расписанию: {s.scheduled_departures_per_hour_day.toFixed(1)} днём /{" "}
              {s.scheduled_departures_per_hour_avg.toFixed(1)} средн. ТС/ч
            </div>
          </div>

          <div className="m3e-tonal-tile p-3.5">
            <div className="flex items-center justify-between text-[11px] font-semibold text-[#4A5872] uppercase">
              <span>Ожидание маршрута (EWT)</span>
              <InfoPopover
                title="Среднее и лишнее ожидание на остановке"
                description="Сколько лишних минут пассажир ждёт свой маршрут сверх расписания из-за сбоев интервалов (взвешено по наблюдениям каждого маршрута без смешивания разных маршрутов)."
              />
            </div>
            <div className="mt-1.5 flex items-baseline gap-1.5">
              <span className={`font-mono-num text-2xl font-bold ${ewtColorClass(s.stop_ewt_min)}`}>
                {fmtSigned(s.stop_ewt_min, 2)}
              </span>
              {s.stop_ewt_min !== null && <span className="text-xs font-semibold text-[#5B6B85]">мин сверх плана</span>}
            </div>
            <div className="mt-1.5 text-[11px] text-[#5B6B84]">
              Факт AWT: <b>{s.stop_awt_min !== null ? `${fmtNum(s.stop_awt_min, 2)} мин` : "—"}</b> · План SWT:{" "}
              {s.stop_swt_min !== null ? `${fmtNum(s.stop_swt_min, 2)} мин` : "—"}
            </div>
          </div>

          <div className="m3e-tonal-tile p-3.5">
            <div className="flex items-center justify-between text-[11px] font-semibold text-[#4A5872] uppercase">
              <span>Дисциплина интервалов</span>
              <InfoPopover
                title="Соблюдение графика и аномалии"
                description="Доля прибытий в целевом коридоре ±25% (±90 сек) от планового интервала, а также частота «паровозиков» (<0.5× плана) и разрывов (>1.5× плана)."
              />
            </div>
            <div className="mt-1.5 flex items-baseline gap-1.5">
              <span className="font-mono-num text-2xl font-bold text-[#0D1626]">{fmtPct(s.stop_adherence_pct)}</span>
              {s.stop_adherence_pct !== null && <span className="text-xs font-semibold text-[#5B6B85]">по графику</span>}
            </div>
            <div className="mt-1.5 text-[11px] text-[#5B6B84]">
              Пачки: <span className="font-semibold text-red-700">{fmtPct(s.stop_bunching_rate_pct)}</span> · Разрывы:{" "}
              <span className="font-semibold text-amber-700">{fmtPct(s.stop_gap_rate_pct)}</span> (
              {fmtInt(s.valid_headways_cnt)} инт.)
            </div>
          </div>
        </div>
      </div>

      {/* Direction Corridors Breakdown */}
      <div className="m3e-card p-5">
        <div className="mb-3.5 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Compass className="h-4 w-4 text-[var(--hue-accent)]" />
            <div>
              <h3 className="text-[15px] font-bold tracking-tight text-[#0D1626]">
                Поток транспорта по направлениям (конечным пунктам)
              </h3>
              <p className="text-xs text-[#4A5872]">
                Сколько в среднем машин в час приходит в сторону каждого конечного узла · клик фильтрует таблицу ниже
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {selectedCorridor && (
              <button
                type="button"
                onClick={() => setSelectedCorridor(null)}
                className="rounded-full bg-[#EDF2FA] px-2.5 py-1 text-[11px] font-semibold text-[#1F2D45] hover:bg-[#E2E8F0]"
              >
                Сбросить фильтр направления
              </button>
            )}
            <span className="rounded-full bg-[var(--hue-container)] px-2.5 py-0.5 text-[11px] font-bold text-[var(--hue-on-container)]">
              {detail.corridors.length}{" "}
              {pluralRu(detail.corridors.length, "направление", "направления", "направлений")}
            </span>
          </div>
        </div>

        {detail.corridors.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-[#0D1626]/12 p-6 text-center text-xs text-[#6B7A94]">
            Нет привязанных направлений маршрутов в справочнике
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
            {detail.corridors.map((c) => {
              const displayRate =
                c.actual_vehicles_per_hour_peak > 0
                  ? c.actual_vehicles_per_hour_peak
                  : c.scheduled_vehicles_per_hour_peak;
              const isSelected = selectedCorridor === c.destination_label;
              const corridorDirs = corridorDirectionsMap.get(c.destination_label) ?? [];
              const toggleCorridor = () => setSelectedCorridor(isSelected ? null : c.destination_label);
              return (
                <div
                  key={c.destination_label}
                  role="button"
                  tabIndex={0}
                  aria-pressed={isSelected}
                  onClick={toggleCorridor}
                  onKeyDown={(e) => {
                    if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) {
                      e.preventDefault();
                      toggleCorridor();
                    }
                  }}
                  className={`m3e-tonal-tile flex cursor-pointer flex-col justify-between p-4 transition-all focus-visible:outline-2 focus-visible:outline-[var(--hue-accent)] ${
                    isSelected
                      ? "ring-2 ring-[var(--hue-accent)] bg-[var(--hue-container)]/35"
                      : "hover:bg-[#E7EEF9]/70"
                  }`}
                >
                  <div>
                    <div className="flex items-start justify-between gap-2">
                      <div className="text-xs font-bold text-[#0D1626]">{c.destination_label}</div>
                      <span className="font-mono-num whitespace-nowrap text-sm font-bold text-[var(--hue-accent)]">
                        {c.actual_vehicles_per_hour_peak.toFixed(1)}{" "}
                        <span className="text-[11px] font-normal text-[#5B6B84]">ТС/ч</span>
                      </span>
                    </div>

                    <div className="mt-1 flex flex-wrap items-center justify-between gap-2 text-[11px] text-[#5B6B84]">
                      <span>
                        Средн.: <b className="font-mono-num text-[#1F2D45]">{c.actual_vehicles_per_hour_avg.toFixed(1)} ТС/ч</b>{" "}
                        (план пик {c.scheduled_vehicles_per_hour_peak.toFixed(1)})
                      </span>
                      {c.combined_headway_min !== null && (
                        <span className="font-mono-num rounded-full bg-white px-2 py-0.5 font-semibold text-[#0D1626]">
                          ~каждые {c.combined_headway_min.toFixed(1)} мин
                        </span>
                      )}
                    </div>

                    <div className="mt-2.5">
                      <WavyProgress value={(displayRate / maxCorridorRate) * 100} color="var(--hue-accent)" />
                    </div>
                  </div>

                  <div className="mt-3 flex flex-wrap items-center gap-1.5 pt-1">
                    {c.modes.map((m) => (
                      <ModeBadge key={m} mode={m} compact />
                    ))}
                    {corridorDirs.length > 0
                      ? corridorDirs.slice(0, 8).map((dir) => (
                          <button
                            key={`${dir.route_id}:${dir.direction_id}`}
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              onOpenRoute(dir.route_id, dir.direction_id);
                            }}
                            className="font-mono-num rounded-full bg-white px-2 py-0.5 text-[11px] font-bold text-[#0D1626] ring-1 ring-[#0D1626]/10 transition-colors hover:bg-[var(--hue-accent)] hover:text-white"
                            title={`Открыть паспорт: ${getModeMeta(dir.transport_mode).label} №${dir.route_short_name}`}
                          >
                            {dir.route_short_name}
                          </button>
                        ))
                      : c.routes.slice(0, 8).map((rShort) => (
                          <span key={rShort} className="font-mono-num text-[11px] font-semibold text-[#0D1626]">
                            {rShort}
                          </span>
                        ))}
                    {Math.max(corridorDirs.length, c.routes.length) > 8 && (
                      <span className="text-[11px] text-[#5B6B84]">
                        +{Math.max(corridorDirs.length, c.routes.length) - 8}
                      </span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Map & Nearby Platforms + Mode Breakdown & Hourly Chart */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
        <div className="m3e-card flex flex-col justify-between p-5">
          <div>
            <h3 className="text-[15px] font-bold tracking-tight text-[#0D1626]">
              Платформа на карте и пересадки (≤ 220 м)
            </h3>
            <p className="mt-0.5 mb-3 text-xs text-[#4A5872]">
              Кликните на соседнюю или противоположную платформу для просмотра её направлений
            </p>
            <StopMap stop={s} nearbyPlatforms={detail.nearby_platforms} onSelectStop={onSelectStop} />
          </div>

          {detail.nearby_platforms.length > 0 && (
            <div className="mt-3.5 space-y-1.5">
              <div className="text-[11px] font-semibold tracking-wide text-[#5B6B84] uppercase">
                Соседние платформы узла ({detail.nearby_platforms.length})
              </div>
              <div className="max-h-[155px] space-y-1 overflow-y-auto pr-1">
                {detail.nearby_platforms.map((p) => (
                  <button
                    key={p.stop_id}
                    type="button"
                    onClick={() => onSelectStop(p.stop_id)}
                    className="flex w-full items-center justify-between gap-2 rounded-2xl bg-[#F4F7FC] px-3 py-2 text-left text-xs transition-colors hover:bg-[var(--hue-container)]/60"
                  >
                    <div className="min-w-0">
                      <div className="truncate font-semibold text-[#0D1626]">
                        {p.stop_name}{" "}
                        {p.is_same_name && (
                          <span className="text-[10.5px] font-semibold text-[var(--hue-accent)]">· напротив</span>
                        )}
                      </div>
                      <div className="truncate text-[11px] text-[#5B6B84]">
                        {p.distance_m} м · {p.routes.length > 0 ? `№ ${p.routes.slice(0, 6).join(", ")}` : `ID ${p.stop_id}`}
                      </div>
                    </div>
                    <span className="font-mono-num flex-shrink-0 font-bold text-[#1F2D45]">
                      {p.actual_departures_per_hour_peak.toFixed(1)} ТС/ч
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* 24-Hour Stop Arrival & Wait Chart + Mode Breakdown */}
        <div className="m3e-card flex flex-col justify-between p-5 xl:col-span-2">
          <div>
            <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-[15px] font-bold tracking-tight text-[#0D1626]">
                    Почасовой профиль остановки (00:00–23:59)
                  </h3>
                  {peakHourPoint && (
                    <span className="font-mono-num rounded-full bg-[var(--hue-container)] px-2.5 py-0.5 text-[11px] font-bold text-[var(--hue-on-container)]">
                      Пик {String(peakHourPoint.local_hour).padStart(2, "0")}:00 · {peakHourPoint.avg_arrivals_cnt.toFixed(1)} ТС/ч
                    </span>
                  )}
                </div>
                <p className="mt-0.5 text-xs text-[#4A5872]">
                  {hourlyView === "arrivals"
                    ? "Сколько в среднем машин за час фактически приходит на эту платформу в течение суток"
                    : "Среднее фактическое (AWT), плановое (SWT) и лишнее ожидание (EWT) на остановке по часам"}
                </p>
              </div>
              <div className="m3e-segmented">
                <button
                  type="button"
                  data-active={hourlyView === "arrivals"}
                  onClick={() => setHourlyView("arrivals")}
                  className="m3e-segmented-btn"
                >
                  Прибытий в час (ТС/ч)
                </button>
                <button
                  type="button"
                  data-active={hourlyView === "wait"}
                  onClick={() => setHourlyView("wait")}
                  className="m3e-segmented-btn"
                >
                  Ожидание (мин)
                </button>
              </div>
            </div>

            {hourlyView === "arrivals" && !detail.hourly_profile.some((h) => h.total_arrivals_cnt > 0) ? (
              <div className="flex h-[260px] items-center justify-center rounded-2xl border border-dashed border-[#0D1626]/12 text-xs text-[#6B7A94]">
                По данной платформе пока нет зафиксированных GPS-прибытий по часам
              </div>
            ) : hourlyView === "wait" && !detail.hourly_profile.some((h) => h.awt_min !== null) ? (
              <div className="flex h-[260px] items-center justify-center rounded-2xl border border-dashed border-[#0D1626]/12 text-xs text-[#6B7A94]">
                Для расчёта почасового времени ожидания пока недостаточно накопленных интервалов
              </div>
            ) : (
              <div className="h-[260px] w-full">
                <ResponsiveContainer width="100%" height="100%">
                  {hourlyView === "arrivals" ? (
                    <ComposedChart data={detail.hourly_profile} margin={{ top: 8, right: 12, left: -8, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                      <XAxis
                        dataKey="local_hour"
                        tickFormatter={(h: number) => `${String(h).padStart(2, "0")}:00`}
                        tick={{ fontSize: 11, fill: "#64748B" }}
                        axisLine={{ stroke: "#CBD5E1" }}
                        tickLine={false}
                      />
                      <YAxis
                        tick={{ fontSize: 11, fill: "#64748B" }}
                        axisLine={false}
                        tickLine={false}
                        unit=" ТС"
                        width={52}
                      />
                      <Tooltip
                        contentStyle={{ borderRadius: "14px", border: "1px solid #E2E8F0", fontSize: "12px" }}
                        labelFormatter={(h) => `${String(h).padStart(2, "0")}:00 – ${String(h).padStart(2, "0")}:59`}
                        formatter={(val: number, _name, item) => [
                          `${val.toFixed(1)} ТС/ч (всего ${fmtInt(item.payload.total_arrivals_cnt)} приб.)`,
                          "Средний поток",
                        ]}
                      />
                      <Bar
                        dataKey="avg_arrivals_cnt"
                        fill="#0C8599"
                        radius={[5, 5, 0, 0]}
                        barSize={18}
                        isAnimationActive={false}
                      />
                    </ComposedChart>
                  ) : (
                    <ComposedChart data={detail.hourly_profile} margin={{ top: 8, right: 12, left: -6, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                      <XAxis
                        dataKey="local_hour"
                        tickFormatter={(h: number) => `${String(h).padStart(2, "0")}:00`}
                        tick={{ fontSize: 11, fill: "#64748B" }}
                        axisLine={{ stroke: "#CBD5E1" }}
                        tickLine={false}
                      />
                      <YAxis
                        tick={{ fontSize: 11, fill: "#64748B" }}
                        axisLine={false}
                        tickLine={false}
                        unit=" мин"
                        width={54}
                      />
                      <Tooltip
                        contentStyle={{ borderRadius: "14px", border: "1px solid #E2E8F0", fontSize: "12px" }}
                        labelFormatter={(h) => `${String(h).padStart(2, "0")}:00 – ${String(h).padStart(2, "0")}:59`}
                        formatter={(val: number, name: string) => {
                          const labels: Record<string, string> = {
                            awt_min: "Факт. ожидание (AWT)",
                            swt_min: "План. ожидание (SWT)",
                            ewt_min: "Лишнее ожидание (EWT)",
                          };
                          return [
                            name === "ewt_min"
                              ? fmtSigned(val, 2, " мин")
                              : val !== null && val !== undefined
                                ? `${fmtNum(val, 2)} мин`
                                : "—",
                            labels[name] ?? name,
                          ];
                        }}
                      />
                      <Area
                        type="monotone"
                        dataKey="awt_min"
                        connectNulls={false}
                        stroke="#0C8599"
                        fill="#C5F6FA"
                        strokeWidth={2.2}
                        isAnimationActive={false}
                      />
                      <Line
                        type="monotone"
                        dataKey="swt_min"
                        connectNulls={false}
                        stroke="#64748B"
                        strokeWidth={1.7}
                        strokeDasharray="4 4"
                        dot={false}
                        isAnimationActive={false}
                      />
                      <Bar
                        dataKey="ewt_min"
                        fill="#F59E0B"
                        opacity={0.8}
                        barSize={10}
                        radius={[3, 3, 0, 0]}
                        isAnimationActive={false}
                      />
                    </ComposedChart>
                  )}
                </ResponsiveContainer>
              </div>
            )}
          </div>

          {detail.mode_breakdown.length > 0 && (
            <div className="mt-4 border-t border-[#0D1626]/7 pt-3.5">
              <div className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold tracking-wide text-[#5B6B84] uppercase">
                <Layers className="h-3.5 w-3.5 text-[var(--hue-accent)]" />
                <span>Разбивка потока по видам транспорта на этой остановке</span>
              </div>
              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                {detail.mode_breakdown.map((mb) => {
                  const meta = getModeMeta(mb.transport_mode);
                  return (
                    <div key={mb.transport_mode} className="m3e-tonal-tile flex items-center justify-between px-3.5 py-2.5">
                      <div>
                        <ModeBadge mode={mb.transport_mode} compact />
                        <div className="mt-1 text-[11px] text-[#5B6B84]">
                          {mb.routes_cnt} маршр. · {mb.directions_cnt} напр.
                        </div>
                      </div>
                      <div className="text-right">
                        <div className="font-mono-num text-sm font-bold" style={{ color: meta.color }}>
                          {mb.actual_vehicles_per_hour_peak.toFixed(1)} ТС/ч
                        </div>
                        <div className="font-mono-num text-[11px] text-[#5B6B84]">
                          средн. {mb.actual_vehicles_per_hour_avg.toFixed(1)} · план {mb.scheduled_vehicles_per_hour_peak.toFixed(1)}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Detailed Per-Route & Per-Direction Table */}
      <div className="m3e-card overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#0D1626]/7 px-5 py-3.5">
          <div className="flex items-center gap-2">
            <Signpost className="h-4 w-4 text-[var(--hue-accent)]" />
            <div>
              <h3 className="text-[15px] font-bold tracking-tight text-[#0D1626]">
                Все маршруты и направления через остановку ({filteredDirections.length}
                {filteredDirections.length !== detail.directions.length ? ` из ${detail.directions.length}` : ""})
              </h3>
              <p className="text-xs text-[#4A5872]">
                Нажмите на любую строку, чтобы перейти в полный паспорт маршрута и карту его трассы
              </p>
            </div>
          </div>

          {detail.directions.length > 6 && (
            <div className="relative">
              <Search className="pointer-events-none absolute top-1/2 left-3 h-3.5 w-3.5 -translate-y-1/2 text-[#6B7A94]" />
              <input
                type="text"
                value={dirSearch}
                onChange={(e) => setDirSearch(e.target.value)}
                placeholder="Фильтр маршрутов остановки..."
                className="w-56 rounded-full border border-[#0D1626]/10 bg-[#F2F6FC] py-1.5 pr-3 pl-8 text-xs text-[#0D1626] placeholder:text-[#6B7A94] focus:border-[var(--hue-accent)] focus:bg-white focus:outline-hidden"
              />
            </div>
          )}
        </div>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-[#0D1626]/8 bg-[#F2F6FC] text-[10.5px] font-semibold tracking-wide text-[#4A5872] uppercase">
                <th className="py-3 pr-2 pl-4">Маршрут</th>
                <th className="px-2 py-3">Направление (куда идёт)</th>
                <th className="px-2 py-3 text-right">ТС/ч в пик (факт / план)</th>
                <th className="px-2 py-3 text-right">ТС/ч средн. (факт / план)</th>
                <th className="px-2 py-3 text-right">Интервал (мин)</th>
                <th className="px-2 py-3 text-right">Лишн. ож.</th>
                <th className="px-2 py-3 text-right">В графике</th>
                <th className="px-2 py-3 text-right">Пачки / Разр.</th>
                <th className="py-3 pr-4 pl-2 text-right">Прибытий</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#0D1626]/6">
              {filteredDirections.length === 0 ? (
                <tr>
                  <td colSpan={9} className="py-8 text-center text-[#6B7A94]">
                    По текущему фильтру маршруты не найдены.{" "}
                    {(dirSearch || selectedCorridor) && (
                      <button
                        type="button"
                        onClick={() => {
                          setDirSearch("");
                          setSelectedCorridor(null);
                        }}
                        className="ml-1 font-semibold text-[var(--hue-accent)] underline underline-offset-2"
                      >
                        Сбросить фильтр
                      </button>
                    )}
                  </td>
                </tr>
              ) : (
                filteredDirections.map((d) => {
                const destText = d.destination_stop_name
                  ? d.is_circular
                    ? `↻ ${d.destination_stop_name} (кольцо)`
                    : `${d.origin_stop_name ? `${d.origin_stop_name} → ` : "→ "}${d.destination_stop_name}`
                  : `${d.route_long_name} (${fmtDirectionLabel(d.direction_id)})`;
                return (
                  <tr
                    key={`${d.route_id}:${d.direction_id}`}
                    onClick={() => onOpenRoute(d.route_id, d.direction_id)}
                    className="group cursor-pointer transition-colors hover:bg-[#EDF2FA]/75"
                  >
                    <td className="py-2.5 pr-2 pl-4 whitespace-nowrap">
                      <div className="flex items-center gap-2">
                        <RoutePill shortName={d.route_short_name} mode={d.transport_mode} color={d.route_color} />
                        <ModeBadge mode={d.transport_mode} compact />
                      </div>
                    </td>
                    <td className="max-w-[270px] px-2 py-2.5">
                      <div className="truncate font-semibold text-[#0D1626] group-hover:text-[var(--hue-accent)]" title={destText}>
                        {destText}
                      </div>
                      <div className="mt-0.5 truncate text-[11px] text-[#6B7A94]">
                        {d.operator_name}
                        {d.stop_order !== null ? ` · ост. #${d.stop_order}` : ""}
                        {d.stop_pos !== null ? ` (${Math.round(d.stop_pos * 100)}% трассы)` : ""}
                      </div>
                    </td>
                    <td className="font-mono-num px-2 py-2.5 text-right whitespace-nowrap">
                      <b className="text-[#0D1626]">{d.actual_vehicles_per_hour_peak.toFixed(1)}</b>
                      <span className="mx-1 text-slate-300">/</span>
                      <span className="text-[#5B6B84]">{d.scheduled_vehicles_per_hour_peak.toFixed(1)}</span>
                    </td>
                    <td className="font-mono-num px-2 py-2.5 text-right whitespace-nowrap">
                      <span className="font-semibold text-[#1F2D45]">{d.actual_vehicles_per_hour_avg.toFixed(1)}</span>
                      <span className="mx-1 text-slate-300">/</span>
                      <span className="text-[#5B6B84]">{d.scheduled_vehicles_per_hour_avg.toFixed(1)}</span>
                    </td>
                    <td className="font-mono-num px-2 py-2.5 text-right whitespace-nowrap text-[#384760]">
                      {fmtNum(d.avg_actual_headway_min, 1)} / {fmtNum(d.avg_scheduled_headway_min, 1)}
                    </td>
                    <td className="font-mono-num px-2 py-2.5 text-right whitespace-nowrap font-semibold">
                      <span className={ewtColorClass(d.ewt_min)}>{fmtSigned(d.ewt_min, 2, " мин")}</span>
                    </td>
                    <td className="font-mono-num px-2 py-2.5 text-right whitespace-nowrap text-[#384760]">
                      {fmtPct(d.headway_adherence_pct)}
                    </td>
                    <td className="font-mono-num px-2 py-2.5 text-right whitespace-nowrap text-[#4A5872]">
                      <span className="text-red-700">{fmtPct(d.bunching_rate_pct)}</span>
                      <span className="mx-0.5 text-slate-300">/</span>
                      <span className="text-amber-700">{fmtPct(d.gap_rate_pct)}</span>
                    </td>
                    <td className="font-mono-num py-2.5 pr-4 pl-2 text-right whitespace-nowrap text-[#4A5872]">
                      <div className="inline-flex items-center gap-1">
                        <span>{fmtInt(d.arrivals_cnt)}</span>
                        <ArrowRight className="h-3.5 w-3.5 text-slate-300 transition-transform group-hover:translate-x-0.5 group-hover:text-[var(--hue-accent)]" />
                      </div>
                    </td>
                  </tr>
                );
              })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
