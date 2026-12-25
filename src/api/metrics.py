"""Pure transit engineering & reliability math shared between DWH verification and FastAPI."""

from __future__ import annotations

import math
import re
from collections.abc import Sequence

from src.utils import haversine_m

_LEADING_INT_RE = re.compile(r"^(\d+)(.*)$")


def natural_route_key(short_name: str) -> tuple[int, int, str]:
    """Ключ естественной сортировки номеров маршрутов: 1, 2, 3, 3А, 10, 24, 191."""
    s = short_name.strip()
    m = _LEADING_INT_RE.match(s)
    return (0, int(m.group(1)), m.group(2)) if m else (1, 0, s)

# Пешеходные константы транспортного планирования:
# Коэффициент непрямолинейности уличной сети (Manhattan / street-grid detour) и скорость ходьбы 4.5 км/ч (75 м/мин)
PEDESTRIAN_DETOUR_FACTOR = 1.25
WALK_SPEED_M_PER_MIN = 75.0


def clamp(value: float, low: float, high: float) -> float:
    """Ограничивает число заданным диапазоном [low, high]."""
    return max(low, min(high, value))


def compute_renewal_wait_sec(headways_sec: Sequence[float]) -> float | None:
    """Оценивает среднее время ожидания случайного пассажира (AWT/SWT) по теории восстановления: sum(h^2)/(2*sum(h))."""
    valid = [float(h) for h in headways_sec if h is not None and h > 0]
    total = sum(valid)
    if total <= 0:
        return None
    return sum(h * h for h in valid) / (2.0 * total)


def compute_ewt_min(
    actual_headways_sec: Sequence[float],
    scheduled_headways_sec: Sequence[float | None],
) -> tuple[float | None, float | None, float | None]:
    """Вычисляет AWT, SWT и Excess Wait Time (EWT = AWT_matched - SWT) в минутах строго apples-to-apples."""
    awt_all = compute_renewal_wait_sec(actual_headways_sec)
    paired_act: list[float] = []
    paired_sched: list[float] = []
    for act, sched in zip(actual_headways_sec, scheduled_headways_sec, strict=True):
        if act is not None and act > 0 and sched is not None and sched > 0:
            paired_act.append(float(act))
            paired_sched.append(float(sched))

    awt_matched = compute_renewal_wait_sec(paired_act)
    swt = compute_renewal_wait_sec(paired_sched)
    ewt = (awt_matched - swt) / 60.0 if (awt_matched is not None and swt is not None) else None
    return (
        round(awt_all / 60.0, 2) if awt_all is not None else None,
        round(swt / 60.0, 2) if swt is not None else None,
        round(ewt, 2) if ewt is not None else None,
    )


def compute_reliability_breakdown(
    adherence_pct: float | None,
    bunching_rate_pct: float,
    gap_rate_pct: float,
    ewt_min: float | None,
    swt_min: float | None,
    headway_cv: float | None = None,
) -> dict[str, float | str]:
    """Считает прозрачный 4-компонентный Reliability Score (0–100) и буквенную оценку (A–F).

    Формула синхронизирована с dbt-моделью `mart_route_reliability.sql`:
      - 40% Regularity / Headway Adherence (или 1 - CV при отсутствии расписания)
      - 25% Anti-Bunching (30%+ пачек -> 0 баллов)
      - 20% Anti-Gap (25%+ разрывов -> 0 баллов)
      - 15% Wait Time Efficiency (EWT относительно max(3.0, SWT))
    """
    if adherence_pct is not None:
        adherence_comp = clamp(adherence_pct, 0.0, 100.0)
    else:
        cv = headway_cv if headway_cv is not None else 0.5
        adherence_comp = clamp(100.0 * (1.0 - cv), 0.0, 100.0)

    bunching_comp = clamp(100.0 * (1.0 - bunching_rate_pct / 30.0), 0.0, 100.0)
    gap_comp = clamp(100.0 * (1.0 - gap_rate_pct / 25.0), 0.0, 100.0)
    swt_denom = max(3.0, swt_min if swt_min is not None else 5.0)
    ewt_val = max(0.0, ewt_min if ewt_min is not None else 0.0)
    ewt_comp = clamp(100.0 * (1.0 - ewt_val / swt_denom), 0.0, 100.0)

    score = round(0.40 * adherence_comp + 0.25 * bunching_comp + 0.20 * gap_comp + 0.15 * ewt_comp, 1)
    if score >= 85.0:
        grade = "A"
    elif score >= 72.0:
        grade = "B"
    elif score >= 58.0:
        grade = "C"
    elif score >= 42.0:
        grade = "D"
    else:
        grade = "F"

    return {
        "reliability_score": score,
        "reliability_grade": grade,
        "score_adherence_component": round(adherence_comp, 1),
        "score_bunching_component": round(bunching_comp, 1),
        "score_gap_component": round(gap_comp, 1),
        "score_ewt_component": round(ewt_comp, 1),
    }


def compute_bottleneck_severity(median_speed_kmh: float, tti: float, bti: float) -> float:
    """Вычисляет индекс критичности перегона [0..100] (синхронизировано с mart_bottleneck_segments.sql)."""
    speed_part = 45.0 * clamp((22.0 - median_speed_kmh) / 16.0, 0.0, 1.0)
    tti_part = 35.0 * clamp((tti - 1.0) / 1.5, 0.0, 1.0)
    bti_part = 20.0 * clamp(bti / 0.8, 0.0, 1.0)
    return round(clamp(speed_part + tti_part + bti_part, 0.0, 100.0), 1)


def classify_bottleneck(median_speed_kmh: float, tti: float, bti: float) -> str:
    """Классифицирует характер затруднения на перегоне."""
    if median_speed_kmh < 10.0 or tti >= 1.8:
        return "chronic_bottleneck"
    if bti >= 0.45:
        return "erratic_congestion"
    if median_speed_kmh < 15.0 or tti >= 1.35:
        return "moderate_slowdown"
    return "free_flow"


def diagnose_bottleneck(
    bottleneck_class: str,
    median_speed_kmh: float,
    tti: float,
    bti: float,
    peak_speed_kmh: float | None,
    offpeak_speed_kmh: float | None,
) -> str:
    """Формирует фактическое пояснение пороговых правил классификации перегона (без догадок о причинах)."""
    peak_note = ""
    if peak_speed_kmh is not None and offpeak_speed_kmh is not None:
        drop = round(offpeak_speed_kmh - peak_speed_kmh, 1)
        if drop > 0:
            peak_note = f" Просадка в час пик: −{drop:.1f} км/ч относительно внепика."

    if bottleneck_class == "chronic_bottleneck":
        return (
            f"Правило: медиана < 10 км/ч или TTI ≥ 1.8× "
            f"(факт: {median_speed_kmh:.1f} км/ч, TTI {tti:.2f}×, BTI {bti:.2f}).{peak_note}"
        )
    if bottleneck_class == "erratic_congestion":
        return (
            f"Правило: BTI ≥ 0.45 — высокий разброс между медианой и P90 "
            f"(факт: BTI {bti:.2f}, TTI {tti:.2f}×, {median_speed_kmh:.1f} км/ч).{peak_note}"
        )
    if bottleneck_class == "moderate_slowdown":
        return (
            f"Правило: медиана 10–15 км/ч или TTI 1.35–1.8× "
            f"(факт: {median_speed_kmh:.1f} км/ч, TTI {tti:.2f}×, BTI {bti:.2f}).{peak_note}"
        )
    return (
        f"Правило: медиана ≥ 15 км/ч, TTI < 1.35× и BTI < 0.45 "
        f"(факт: {median_speed_kmh:.1f} км/ч, TTI {tti:.2f}×, BTI {bti:.2f})."
    )


def compute_sla_risk_tier(regularity_pct: float, target_pct: float = 85.0) -> str:
    """Классифицирует риск штрафов по брутто-контракту относительно целевого порога SLA."""
    gap = target_pct - regularity_pct
    if gap <= 0.0:
        return "low"
    if gap <= 7.0:
        return "medium"
    if gap <= 15.0:
        return "high"
    return "critical"


def pedestrian_distance_weight(distance_m: float, radius_m: float) -> float:
    """Затухание пешеходной привлекательности остановки по расстоянию: w(d) = max(0, 1 - (d/R)^1.5)."""
    if radius_m <= 0 or distance_m >= radius_m:
        return 0.0
    return max(0.0, 1.0 - (max(0.0, distance_m) / radius_m) ** 1.5)


def parse_encoded_route_supply(encoded: str | None) -> list[dict[str, float | int | str]]:
    """Разбирает компактную строку `mode|route_id|short_name|dir|act_peak|sched_peak;...` из mart_stop_accessibility."""
    if not encoded:
        return []
    parsed: list[dict[str, float | int | str]] = []
    for raw_item in encoded.split(";"):
        parts = raw_item.strip().split("|")
        if len(parts) < 6:
            continue
        try:
            parsed.append(
                {
                    "transport_mode": parts[0].strip() or "bus",
                    "route_id": parts[1].strip(),
                    "route_short_name": parts[2].strip(),
                    "direction_id": int(parts[3]),
                    "act_peak": float(parts[4]),
                    "sched_peak": float(parts[5]),
                }
            )
        except ValueError:
            continue
    return parsed


def compute_location_score(
    lat: float,
    lon: float,
    radius_m: int,
    stops: Sequence[dict],
) -> dict:
    """Оценивает транспортную доступность произвольной точки с защитой от двойного учёта маршрутов.

    Методика:
      1. Геодезический радиус (Haversine) + коэффициент непрямолинейности уличной сети 1.25 (4.5 км/ч).
      2. Дедупликация вклада маршрутов: если 2 остановки одного маршрута попали в радиус, маршрут учитывается
         по максимальному весу ближайшей остановки (без искусственного удвоения частоты).
      3. Сравнение планового и фактического предложения («Paper Transit Gap»).
      4. Прозрачный скор 0–100: 50% эффективная фактическая частота + 25% разнообразие сети и рельсовый бонус + 25% надёжность.
    """
    nearby: list[dict] = []
    # Дедупликация по уникальному маршруту (mode + route_id): храним лучший (ближайший) вклад маршрута
    route_best_actual: dict[str, float] = {}
    route_best_sched: dict[str, float] = {}
    route_modes: dict[str, str] = {}
    modes_seen: set[str] = set()

    weighted_adherence_num = 0.0
    weighted_adherence_den = 0.0
    weighted_ewt_num = 0.0
    weighted_ewt_den = 0.0

    for s in stops:
        dist_m = haversine_m(lon, lat, float(s["stop_lon"]), float(s["stop_lat"]))
        if dist_m > radius_m:
            continue

        walk_m = dist_m * PEDESTRIAN_DETOUR_FACTOR
        walk_min = round(walk_m / WALK_SPEED_M_PER_MIN, 1)
        weight = pedestrian_distance_weight(dist_m, float(radius_m))

        modes = [m.strip() for m in str(s.get("modes_csv") or "").split(",") if m.strip()]
        routes = sorted(
            {r.strip() for r in str(s.get("routes_csv") or "").split(",") if r.strip()},
            key=natural_route_key,
        )
        for m in modes:
            modes_seen.add(m)

        act_peak = float(s.get("actual_departures_per_hour_peak") or 0.0)
        sched_peak = float(s.get("scheduled_departures_per_hour_peak") or 0.0)
        act_day = float(s.get("actual_departures_per_hour_day") or 0.0)
        ewt = s.get("stop_ewt_min")
        adh = s.get("stop_adherence_pct")
        bunch = s.get("stop_bunching_rate_pct")

        encoded_routes = parse_encoded_route_supply(s.get("route_supply_encoded"))
        if encoded_routes:
            # Точная дедупликация по (transport_mode, route_id): если оба направления делят одну платформу,
            # берём максимум по направлению, чтобы одноплатформенная и двухплатформенная остановки были эквивалентны.
            per_stop_route_act: dict[str, float] = {}
            per_stop_route_sched: dict[str, float] = {}
            per_stop_route_mode: dict[str, str] = {}
            for item in encoded_routes:
                rmode = str(item["transport_mode"])
                rid = str(item["route_id"])
                modes_seen.add(rmode)
                key = f"{rmode}:{rid}"
                per_stop_route_mode[key] = rmode
                per_stop_route_act[key] = max(per_stop_route_act.get(key, 0.0), float(item["act_peak"]) * weight)
                per_stop_route_sched[key] = max(per_stop_route_sched.get(key, 0.0), float(item["sched_peak"]) * weight)

            for key, rmode in per_stop_route_mode.items():
                if per_stop_route_act[key] > route_best_actual.get(key, 0.0):
                    route_best_actual[key] = per_stop_route_act[key]
                if per_stop_route_sched[key] > route_best_sched.get(key, 0.0):
                    route_best_sched[key] = per_stop_route_sched[key]
                route_modes[key] = rmode
        else:
            # Fallback для агрегированных строк без детальной разбивки по маршрутам
            route_count = max(1, len(routes))
            per_route_act = (act_peak / route_count) * weight
            per_route_sched = (sched_peak / route_count) * weight
            primary_mode = modes[0] if modes else "bus"

            for rname in routes or [f"stop:{s['stop_id']}"]:
                key = f"{primary_mode}:{rname}"
                if per_route_act > route_best_actual.get(key, 0.0):
                    route_best_actual[key] = per_route_act
                if per_route_sched > route_best_sched.get(key, 0.0):
                    route_best_sched[key] = per_route_sched
                route_modes[key] = primary_mode

        supply_w = weight * max(1.0, act_peak)
        if adh is not None:
            weighted_adherence_num += float(adh) * supply_w
            weighted_adherence_den += supply_w
        if ewt is not None:
            weighted_ewt_num += float(ewt) * supply_w
            weighted_ewt_den += supply_w

        nearby.append(
            {
                "stop_id": str(s["stop_id"]),
                "stop_name": str(s["stop_name"]),
                "stop_lat": float(s["stop_lat"]),
                "stop_lon": float(s["stop_lon"]),
                "distance_m": round(dist_m),
                "walk_distance_m": round(walk_m),
                "walk_time_min": walk_min,
                "distance_weight": round(weight, 3),
                "routes_cnt": int(s.get("routes_cnt") or len(routes)),
                "modes": modes,
                "routes": routes,
                "actual_departures_per_hour_peak": round(act_peak, 1),
                "scheduled_departures_per_hour_peak": round(sched_peak, 1),
                "actual_departures_per_hour_day": round(act_day, 1),
                "stop_ewt_min": round(float(ewt), 2) if ewt is not None else None,
                "stop_adherence_pct": round(float(adh), 1) if adh is not None else None,
                "stop_bunching_rate_pct": round(float(bunch), 1) if bunch is not None else None,
            }
        )

    nearby.sort(key=lambda item: (item["distance_m"], -item["actual_departures_per_hour_peak"]))

    eff_actual_veh_hr = round(sum(route_best_actual.values()), 1)
    eff_sched_veh_hr = round(sum(route_best_sched.values()), 1)
    unique_routes_cnt = len(route_best_actual)

    mode_supply: dict[str, float] = {}
    mode_routes: dict[str, int] = {}
    for key, val in route_best_actual.items():
        m = route_modes[key]
        mode_supply[m] = round(mode_supply.get(m, 0.0) + val, 1)
        mode_routes[m] = mode_routes.get(m, 0) + 1

    avg_adherence = round(weighted_adherence_num / weighted_adherence_den, 1) if weighted_adherence_den > 0 else None
    avg_ewt = round(weighted_ewt_num / weighted_ewt_den, 2) if weighted_ewt_den > 0 else None

    if eff_sched_veh_hr > 0:
        supply_delivery_pct = round(clamp(100.0 * eff_actual_veh_hr / eff_sched_veh_hr, 0.0, 150.0), 1)
    else:
        supply_delivery_pct = None

    if not nearby:
        return {
            "score": 0.0,
            "tier": "Transit Desert",
            "score_supply_component": 0.0,
            "score_diversity_component": 0.0,
            "score_reliability_component": 0.0,
            "stops_in_radius": 0,
            "unique_routes_cnt": 0,
            "modes_available": [],
            "effective_actual_veh_per_hour": 0.0,
            "effective_scheduled_veh_per_hour": 0.0,
            "supply_delivery_pct": None,
            "avg_ewt_min": None,
            "avg_adherence_pct": None,
            "nearest_stop_walk_min": None,
            "mode_breakdown": [],
            "stops": [],
        }

    # 1. Supply component (50%): плавное экспоненциальное насыщение (эффективный поток дедуплицированных маршрутов)
    supply_comp = round(100.0 * (1.0 - math.exp(-eff_actual_veh_hr / 24.0)), 1)
    # 2. Diversity & rapid transit bonus (25%): уникальные маршруты + бонус за трамвай/метро/ж/д
    has_rail_or_tram = bool({"tram", "metro", "rail"} & modes_seen)
    diversity_base = min(85.0, (unique_routes_cnt / 12.0) * 85.0)
    diversity_comp = round(clamp(diversity_base + (15.0 if has_rail_or_tram else 0.0), 0.0, 100.0), 1)
    # 3. Reliability component (25%): фактическая регулярность и низкий EWT (штрафует "бумажный" транспорт)
    adh_part = clamp(avg_adherence if avg_adherence is not None else 70.0, 0.0, 100.0)
    ewt_penalty = clamp((avg_ewt if avg_ewt is not None and avg_ewt > 0 else 0.0) * 8.0, 0.0, 40.0)
    reliability_comp = round(clamp(adh_part - ewt_penalty * 0.5, 0.0, 100.0), 1)

    total_score = round(0.50 * supply_comp + 0.25 * diversity_comp + 0.25 * reliability_comp, 1)
    if total_score >= 82.0:
        tier = "Prime Transit Hub"
    elif total_score >= 65.0:
        tier = "High Accessibility"
    elif total_score >= 45.0:
        tier = "Moderate Access"
    elif total_score >= 22.0:
        tier = "Limited Access"
    else:
        tier = "Transit Desert"

    mode_breakdown = [
        {
            "transport_mode": m,
            "unique_routes_cnt": mode_routes[m],
            "effective_actual_veh_per_hour": mode_supply[m],
        }
        for m in sorted(mode_supply.keys(), key=lambda k: -mode_supply[k])
    ]

    return {
        "score": total_score,
        "tier": tier,
        "score_supply_component": supply_comp,
        "score_diversity_component": diversity_comp,
        "score_reliability_component": reliability_comp,
        "stops_in_radius": len(nearby),
        "unique_routes_cnt": unique_routes_cnt,
        "modes_available": sorted(modes_seen),
        "effective_actual_veh_per_hour": eff_actual_veh_hr,
        "effective_scheduled_veh_per_hour": eff_sched_veh_hr,
        "supply_delivery_pct": supply_delivery_pct,
        "avg_ewt_min": avg_ewt,
        "avg_adherence_pct": avg_adherence,
        "nearest_stop_walk_min": nearby[0]["walk_time_min"],
        "mode_breakdown": mode_breakdown,
        "stops": nearby[:40],
    }
