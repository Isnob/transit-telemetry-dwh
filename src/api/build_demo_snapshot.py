"""Builds a compact, deterministic demo snapshot from real SPb & Tampere GTFS Static topology.

Reads real routes, stops, shapes, operators, and scheduled headways from `data/gtfs_spb` and
`data/gtfs_tampere`, synthesizes physics-consistent telemetry using the exact formulas from
`src/api/metrics.py`, and writes `src/api/demo_snapshot.json.gz`.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import itertools
import json
import random
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from statistics import median

from src.api.metrics import (
    clamp,
    classify_bottleneck,
    compute_bottleneck_severity,
    compute_reliability_breakdown,
    compute_sla_risk_tier,
    diagnose_bottleneck,
)
from src.config import BASE_DIR
from src.utils import (
    build_track_line,
    haversine_m,
    is_closed_loop,
    linestring_length_m,
    project_point,
)

OUTPUT_PATH = Path(__file__).resolve().parent / "demo_snapshot.json.gz"

# Подборка знаковых маршрутов обоих городов, охватывающих все виды транспорта и всех крупных перевозчиков
SPB_TARGET_SHORT_NAMES = {
    "bus": [
        "3", "7", "22", "24", "27", "46", "74", "91", "100", "123",
        "141", "181", "191", "200", "204Э", "211", "225", "239", "246", "285",
    ],
    "tram": ["3", "6", "8", "16", "25", "40", "55", "60", "64", "100"],
    "trolley": ["1", "5", "7", "10", "11", "22", "31", "46"],
}

TAMPERE_TARGET_SHORT_NAMES = {
    "tram": ["1", "3"],
    "bus": [
        "2", "4", "5", "6", "7", "8", "9", "10", "11", "12",
        "13", "14", "15", "20", "26", "28", "30", "32", "40", "50", "70", "80",
    ],
}

# Реальные центральные зоны повышенной дорожной нагрузки (для реалистичной географии заторов)
CONGESTION_HOTSPOTS: dict[str, list[tuple[float, float, float, float]]] = {
    "spb": [
        (59.9310, 30.3600, 1400.0, 0.44),  # пл. Восстания / Лиговский / Невский
        (59.9355, 30.3250, 1200.0, 0.36),  # Невский / Садовая / Адмиралтейский
        (59.9425, 30.2785, 1100.0, 0.32),  # Василеостровская / Средний пр.
        (59.9270, 30.3180, 1000.0, 0.34),  # Сенная пл. / Садовая
        (59.9560, 30.3185, 1000.0, 0.28),  # Каменноостровский / Горьковская
        (59.9080, 30.3200, 1100.0, 0.26),  # Московский пр. / Обводный
        (59.9910, 30.3180, 1200.0, 0.25),  # Пионерская / Коломяжский
    ],
    "tampere": [
        (61.4980, 23.7610, 850.0, 0.34),   # Keskustori / Hämeenkatu
        (61.4986, 23.7736, 800.0, 0.30),   # Rautatieasema / Itsenäisyydenkatu
        (61.4935, 23.7660, 700.0, 0.24),   # Ratina / Hatanpään valtatie
        (61.4510, 23.8500, 800.0, 0.18),   # Hervanta Valtaväylä
    ],
}


def _rng_for(*parts: str) -> random.Random:
    seed_bytes = hashlib.blake2b(":".join(parts).encode("utf-8"), digest_size=8).digest()
    return random.Random(int.from_bytes(seed_bytes, "big"))


def _normalize_mode(row: dict) -> str:
    tt = (row.get("transport_type") or "").strip().lower()
    if tt in ("bus", "tram", "trolley", "metro", "rail", "ferry"):
        return tt
    rt = str(row.get("route_type") or "").strip()
    return {"0": "tram", "1": "metro", "2": "rail", "3": "bus", "4": "ferry", "11": "trolley"}.get(rt, "other")


def _parse_hhmmss(raw: str) -> int | None:
    s = (raw or "").strip()
    parts = s.split(":")
    if len(parts) != 3:
        return None
    try:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
    except ValueError:
        return None


def _simplify_coords(coords: list[tuple[float, float]], max_pts: int = 58) -> list[list[float]]:
    """Равномерно прореживает полилинию, сохраняя начало и конец, и возвращает [[lat, lon], ...]."""
    if len(coords) <= max_pts:
        return [[round(lat, 5), round(lon, 5)] for lon, lat in coords]
    step = (len(coords) - 1) / (max_pts - 1)
    picked = [coords[round(i * step)] for i in range(max_pts)]
    return [[round(lat, 5), round(lon, 5)] for lon, lat in picked]


def _hotspot_factor(city_id: str, lat: float, lon: float) -> float:
    """Возвращает фактор городской загруженности [0.0..0.55] в данной точке."""
    factor = 0.0
    for h_lat, h_lon, radius_m, intensity in CONGESTION_HOTSPOTS.get(city_id, []):
        dist = haversine_m(lon, lat, h_lon, h_lat)
        if dist < radius_m:
            factor = max(factor, intensity * (1.0 - dist / radius_m))
    return factor


def _load_city_gtfs(city_id: str, gtfs_dir: Path) -> dict:
    """Читает реальный GTFS Static города и выбирает знаковые маршруты + полную сеть остановок."""
    with (gtfs_dir / "agencies.csv" if (gtfs_dir / "agencies.csv").exists() else gtfs_dir / "agency.csv").open(
        encoding="utf-8-sig"
    ) as f:
        agencies = {r["agency_id"]: (r.get("agency_name") or "Municipal Transit").strip() for r in csv.DictReader(f)}

    route_operators: dict[str, str] = {}
    op_file = gtfs_dir / "operators.csv"
    op_rel_file = gtfs_dir / "operator_routes.csv"
    if op_file.exists() and op_rel_file.exists():
        with op_file.open(encoding="utf-8-sig") as f:
            ops = {r["operator_id"]: r["operator_name"].strip() for r in csv.DictReader(f)}
        by_route: dict[str, set[str]] = defaultdict(set)
        with op_rel_file.open(encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                name = ops.get(r["operator_id"])
                if name:
                    by_route[r["route_id"]].add(name)
        route_operators = {rid: " / ".join(sorted(names)) for rid, names in by_route.items()}

    with (gtfs_dir / "routes.csv").open(encoding="utf-8-sig") as f:
        all_routes = list(csv.DictReader(f))

    targets = SPB_TARGET_SHORT_NAMES if city_id == "spb" else TAMPERE_TARGET_SHORT_NAMES
    selected_routes: dict[str, dict] = {}
    seen_mode_short: set[tuple[str, str]] = set()
    for r in all_routes:
        mode = _normalize_mode(r)
        short = (r.get("route_short_name") or "").strip()
        if short in targets.get(mode, []) and (mode, short) not in seen_mode_short:
            seen_mode_short.add((mode, short))
            selected_routes[r["route_id"]] = {
                "route_id": r["route_id"],
                "route_short_name": short or r["route_id"],
                "route_long_name": (r.get("route_long_name") or short).strip(),
                "transport_mode": mode,
                "operator_name": route_operators.get(
                    r["route_id"], agencies.get(r.get("agency_id", ""), "Municipal Transit")
                ),
                "is_circular": str(r.get("circular") or "0") == "1",
                "is_night": str(r.get("night") or "0") == "1",
                "route_color": (r.get("route_color") or "").strip() or None,
            }

    # Добрать по несколько реальных маршрутов для всех крупных операторов брутто-контрактов СПб
    if city_id == "spb":
        op_counts: dict[str, int] = defaultdict(int)
        for r in selected_routes.values():
            op_counts[r["operator_name"]] += 1
        for r in all_routes:
            op = route_operators.get(r["route_id"])
            if not op or r["route_id"] in selected_routes:
                continue
            target_min = 4 if any(k in op for k in ("Третий парк", "ВЕСТ-СЕРВИС", "ДОМТРАНСАВТО", "ПТК")) else 1
            if op_counts[op] < target_min:
                mode = _normalize_mode(r)
                selected_routes[r["route_id"]] = {
                    "route_id": r["route_id"],
                    "route_short_name": (r.get("route_short_name") or r["route_id"]).strip(),
                    "route_long_name": (r.get("route_long_name") or "").strip(),
                    "transport_mode": mode,
                    "operator_name": op,
                    "is_circular": str(r.get("circular") or "0") == "1",
                    "is_night": str(r.get("night") or "0") == "1",
                    "route_color": (r.get("route_color") or "").strip() or None,
                }
                op_counts[op] += 1

    selected_route_ids = set(selected_routes.keys())

    # Читаем trips для выбранных маршрутов и для оценки общей сети остановок
    route_dir_shapes: dict[tuple[str, int], dict[str, str]] = defaultdict(dict)  # (route, dir) -> {shape_id: sample_trip_id}
    trip_to_route_dir: dict[str, tuple[str, int, str]] = {}
    all_trip_to_route: dict[str, str] = {}
    all_route_meta: dict[str, tuple[str, str]] = {
        r["route_id"]: ((r.get("route_short_name") or r["route_id"]).strip(), _normalize_mode(r))
        for r in all_routes
    }

    with (gtfs_dir / "trips.csv").open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            rid = row["route_id"]
            tid = row["trip_id"]
            all_trip_to_route[tid] = rid
            if rid not in selected_route_ids:
                continue
            d_id = int(row.get("direction_id") or 0)
            shape_id = (row.get("shape_id") or "").strip()
            trip_to_route_dir[tid] = (rid, d_id, row.get("service_id", ""))
            if shape_id and shape_id not in route_dir_shapes[(rid, d_id)]:
                route_dir_shapes[(rid, d_id)][shape_id] = tid

    # Плановые интервалы из frequencies.csv (если есть)
    scheduled_hw_sec: dict[tuple[str, int], list[int]] = defaultdict(list)
    freq_path = gtfs_dir / "frequencies.csv"
    if freq_path.exists():
        with freq_path.open(encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                tid = row["trip_id"]
                if tid in trip_to_route_dir:
                    rid, d_id, _ = trip_to_route_dir[tid]
                    hw = int(row["headway_secs"])
                    if 120 <= hw <= 3600:
                        scheduled_hw_sec[(rid, d_id)].append(hw)

    # Читаем shapes только для shape_id выбранных маршрутов
    needed_shapes = {sid for smap in route_dir_shapes.values() for sid in smap}
    shape_points: dict[str, list[tuple[int, float, float]]] = defaultdict(list)
    with (gtfs_dir / "shapes.csv").open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            sid = (row.get("shape_id") or "").strip()
            if sid in needed_shapes:
                shape_points[sid].append(
                    (int(row["shape_pt_sequence"]), float(row["shape_pt_lon"]), float(row["shape_pt_lat"]))
                )

    # Для каждого (route_id, direction_id) выбираем канонический (самый длинный) shape
    main_tracks: dict[tuple[str, int], dict] = {}
    sample_trip_to_key: dict[str, tuple[str, int]] = {}
    for (rid, d_id), smap in route_dir_shapes.items():
        best_sid = None
        best_len = -1.0
        best_coords: list[tuple[float, float]] = []
        for sid in sorted(smap.keys()):
            pts = shape_points.get(sid, [])
            if len(pts) < 2:
                continue
            pts.sort(key=lambda x: x[0])
            coords = [(lon, lat) for _, lon, lat in pts]
            length = linestring_length_m(coords)
            if length > best_len:
                best_len = length
                best_sid = sid
                best_coords = coords
        if best_sid and best_len >= 500.0:
            line = build_track_line(best_coords)
            main_tracks[(rid, d_id)] = {
                "shape_id": best_sid,
                "length_m": best_len,
                "coords": best_coords,
                "line": line,
                "is_circular": selected_routes[rid]["is_circular"] or is_closed_loop(line),
            }
            sample_trip_to_key[smap[best_sid]] = (rid, d_id)

    # Читаем все stops
    stops_meta: dict[str, dict] = {}
    with (gtfs_dir / "stops.csv").open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            try:
                lat = float(row["stop_lat"])
                lon = float(row["stop_lon"])
            except (TypeError, ValueError):
                continue
            stops_meta[row["stop_id"]] = {
                "stop_id": row["stop_id"],
                "stop_name": (row.get("stop_name") or row["stop_id"]).strip(),
                "stop_lat": lat,
                "stop_lon": lon,
            }

    # Проходим stop_times один раз:
    # 1) собираем упорядоченные остановки sample_trip для каждого выбранного маршрута
    # 2) собираем первые отправления для расчёта плановых интервалов (там, где нет frequencies)
    # 3) привязываем все остановки города к маршрутам для богатого /location-score
    route_dir_stops_raw: dict[tuple[str, int], list[tuple[int, str]]] = defaultdict(list)
    trip_first_dep: dict[str, int] = {}
    stop_routes_all: dict[str, set[str]] = defaultdict(set)
    stop_modes_all: dict[str, set[str]] = defaultdict(set)
    seen_trip_stop_sample: set[str] = set()

    with (gtfs_dir / "stop_times.csv").open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            tid = row["trip_id"]
            sid = row["stop_id"]

            # 1) Остановки выбранного шаблона
            if tid in sample_trip_to_key:
                seq = int(row["stop_sequence"])
                route_dir_stops_raw[sample_trip_to_key[tid]].append((seq, sid))

            # 2) Первое отправление рейса для выбранных маршрутов без frequencies
            if tid in trip_to_route_dir:
                dep = _parse_hhmmss(row.get("departure_time") or row.get("arrival_time") or "")
                if dep is not None and (tid not in trip_first_dep or dep < trip_first_dep[tid]):
                    trip_first_dep[tid] = dep

            # 3) Привязка остановок города к маршрутам (берём по 1 рейсу на маршрут, чтобы было молниеносно)
            rid = all_trip_to_route.get(tid)
            if rid and sid in stops_meta:
                short, mode = all_route_meta[rid]
                if len(stop_routes_all[sid]) < 24:
                    stop_routes_all[sid].add(short)
                    stop_modes_all[sid].add(mode)
                seen_trip_stop_sample.add(rid)

    # Извлекаем плановые интервалы из stop_times там, где нет frequencies
    deps_by_route_service: dict[tuple[str, int, str], list[int]] = defaultdict(list)
    for tid, dep_sec in trip_first_dep.items():
        rid, d_id, svc = trip_to_route_dir[tid]
        if (rid, d_id) not in scheduled_hw_sec:
            deps_by_route_service[(rid, d_id, svc)].append(dep_sec)

    for (rid, d_id, _svc), deps in deps_by_route_service.items():
        if len(deps) < 4:
            continue
        deps.sort()
        diffs = [b - a for a, b in itertools.pairwise(deps) if 180 <= (b - a) <= 3600]
        if diffs:
            scheduled_hw_sec[(rid, d_id)].extend(diffs)

    # Формируем итоговые плановые интервалы (медиана в минутах)
    base_sched_min: dict[tuple[str, int], float] = {}
    for key in main_tracks:
        hws = scheduled_hw_sec.get(key)
        if hws:
            base_sched_min[key] = round(clamp(median(hws) / 60.0, 4.0, 25.0), 1)
        else:
            mode = selected_routes[key[0]]["transport_mode"]
            base_sched_min[key] = 7.5 if mode == "tram" else (9.5 if mode == "trolley" else 11.0)

    return {
        "total_gtfs_routes": len(all_routes),
        "total_gtfs_stops": len(stops_meta),
        "selected_routes": selected_routes,
        "main_tracks": main_tracks,
        "route_dir_stops_raw": route_dir_stops_raw,
        "base_sched_min": base_sched_min,
        "stops_meta": stops_meta,
        "stop_routes_all": stop_routes_all,
        "stop_modes_all": stop_modes_all,
    }


def _synthesize_city_snapshot(city_id: str, gtfs: dict) -> dict:
    """Генерирует математически согласованные Gold-витрины на базе реальной топологии GTFS."""
    routes_summary: list[dict] = []
    route_details: dict[str, dict] = {}
    all_bottlenecks: list[dict] = []
    hourly_rows: list[dict] = []

    stop_route_stats: dict[str, list[dict]] = defaultdict(list)

    # Режимы движения: трамваи на обособленных путях (особенно Чижик и Ratikka) заметно стабильнее и быстрее
    mode_profile = {
        "tram": {"base_speed": 18.8, "base_adh": 83.0, "base_bunch": 6.2, "base_gap": 5.0},
        "trolley": {"base_speed": 15.6, "base_adh": 75.5, "base_bunch": 9.8, "base_gap": 7.6},
        "bus": {"base_speed": 16.4, "base_adh": 74.0, "base_bunch": 10.6, "base_gap": 8.4},
    }

    for (rid, d_id), track in sorted(gtfs["main_tracks"].items()):
        rmeta = gtfs["selected_routes"][rid]
        raw_stops = gtfs["route_dir_stops_raw"].get((rid, d_id), [])
        if len(raw_stops) < 4:
            continue

        raw_stops.sort(key=lambda x: x[0])
        line = track["line"]
        length_m = track["length_m"]

        # Проецируем остановки на 1D-линейку [0.0..1.0] и убираем дубли
        projected_stops: list[dict] = []
        seen_sids: set[str] = set()
        for _seq, sid in raw_stops:
            if sid in seen_sids or sid not in gtfs["stops_meta"]:
                continue
            seen_sids.add(sid)
            sm = gtfs["stops_meta"][sid]
            pos = project_point(line, sm["stop_lon"], sm["stop_lat"], max_dist_deg=180.0)
            if pos is None:
                continue
            projected_stops.append(
                {
                    "stop_id": sid,
                    "stop_name": sm["stop_name"],
                    "stop_lat": sm["stop_lat"],
                    "stop_lon": sm["stop_lon"],
                    "stop_pos": round(pos, 4),
                }
            )
        projected_stops.sort(key=lambda x: (x["stop_pos"], x["stop_id"]))
        if len(projected_stops) < 4:
            continue

        rng = _rng_for(city_id, rid, str(d_id))
        mode = rmeta["transport_mode"]
        op = rmeta["operator_name"]
        mp = mode_profile.get(mode, mode_profile["bus"])

        # Операторские и инфраструктурные особенности (реальный доменный профиль)
        infra_bonus = 0.0
        if city_id == "tampere" and mode == "tram":
            infra_bonus = 11.5  # Tampere Ratikka — современный обособленный трамвай
        elif city_id == "tampere":
            infra_bonus = 5.5
        elif "КОНЦЕССИОННАЯ" in op.upper() or (city_id == "spb" and mode == "tram" and rmeta["route_short_name"] in ("8", "64")):
            infra_bonus = 12.0  # ЛРТ «Чижик» (приоритет светофоров, обособленка)
        elif "Пассажиравтотранс" in op:
            infra_bonus = 2.0
        elif "Третий парк" in op:
            infra_bonus = -2.5
        elif "ДОМТРАНСАВТО" in op or "ВЕСТ-СЕРВИС" in op:
            infra_bonus = -1.2

        # Оцениваем среднюю загруженность трассы по реальным координатам остановок
        avg_hotspot = sum(_hotspot_factor(city_id, s["stop_lat"], s["stop_lon"]) for s in projected_stops) / len(projected_stops)
        corridor_drag = avg_hotspot * (0.42 if mode == "tram" else 1.0)

        sched_hw_min = gtfs["base_sched_min"][(rid, d_id)]
        swt_min = round(sched_hw_min / 2.0, 2)

        # Реалистичная дисперсия между маршрутами (включая проблемные центральные коридоры класса D)
        route_jitter = rng.uniform(-14.0, 8.5)
        adherence_pct = round(clamp(mp["base_adh"] + infra_bonus - corridor_drag * 48.0 + route_jitter, 36.0, 96.2), 1)
        bunching_pct = round(clamp(mp["base_bunch"] - infra_bonus * 0.35 + corridor_drag * 30.0 - route_jitter * 0.45, 1.2, 28.5), 1)
        gap_pct = round(clamp(mp["base_gap"] - infra_bonus * 0.28 + corridor_drag * 22.0 - route_jitter * 0.38, 1.0, 23.0), 1)
        if bunching_pct + gap_pct + adherence_pct > 99.0:
            adherence_pct = round(max(30.0, 98.5 - bunching_pct - gap_pct), 1)

        # Headway CV и EWT связаны по формуле теории восстановления: EWT ≈ (H_act/2)*(1+CV^2) - H_sched/2
        headway_cv = round(clamp(0.16 + (bunching_pct + gap_pct) * 0.0145 + rng.uniform(-0.03, 0.04), 0.14, 0.78), 3)
        delivery_ratio = clamp(1.0 + (gap_pct - bunching_pct) * 0.006 + corridor_drag * 0.14 + rng.uniform(-0.04, 0.06), 0.94, 1.24)
        avg_actual_hw_min = round(sched_hw_min * delivery_ratio, 1)
        median_actual_hw_min = round(avg_actual_hw_min * clamp(1.0 - 0.12 * headway_cv, 0.82, 0.99), 1)
        p90_actual_hw_min = round(avg_actual_hw_min * (1.0 + 1.15 * headway_cv), 1)

        awt_min = round((avg_actual_hw_min / 2.0) * (1.0 + headway_cv * headway_cv), 2)
        ewt_min = round(awt_min - swt_min, 2)

        # Объём наблюдений за 14 дней
        daily_trips = max(14, round((17 * 60) / max(5.0, avg_actual_hw_min)))
        completed_trips_cnt = int(daily_trips * 14 * rng.uniform(0.84, 0.96))
        valid_headways_cnt = int(completed_trips_cnt * len(projected_stops) * rng.uniform(0.76, 0.92))

        # Сегменты между соседними остановками (и коммерческая скорость из реальной суммы перегонов!)
        route_segments: list[dict] = []
        total_median_travel_sec = 0.0
        total_p90_travel_sec = 0.0

        for idx in range(len(projected_stops) - 1):
            s_from = projected_stops[idx]
            s_to = projected_stops[idx + 1]
            dist_m = max(
                65.0,
                round(max((s_to["stop_pos"] - s_from["stop_pos"]) * length_m, haversine_m(s_from["stop_lon"], s_from["stop_lat"], s_to["stop_lon"], s_to["stop_lat"])), 0),
            )
            mid_lat = (s_from["stop_lat"] + s_to["stop_lat"]) / 2.0
            mid_lon = (s_from["stop_lon"] + s_to["stop_lon"]) / 2.0
            seg_hot = _hotspot_factor(city_id, mid_lat, mid_lon) * (0.48 if mode == "tram" else 1.0)

            seg_rng = _rng_for(city_id, rid, str(d_id), s_from["stop_id"], s_to["stop_id"])
            free_flow_kmh = round(
                clamp(
                    (25.5 if mode == "tram" else 23.0) + (2.5 if dist_m > 550 else -2.2) + seg_rng.uniform(-2.5, 3.5),
                    15.5,
                    36.0,
                ),
                1,
            )
            # Локальные узкие горлышки (перекрёстки / развязки) даже вне самого центра
            local_pinch = seg_rng.uniform(0.18, 0.44) if seg_rng.random() < (0.11 if mode != "tram" else 0.05) else 0.0
            congestion_intensity = clamp(seg_hot * 1.45 + local_pinch + seg_rng.uniform(0.03, 0.14), 0.04, 0.72)

            median_kmh = round(clamp(free_flow_kmh * (1.0 - congestion_intensity), 5.6, free_flow_kmh - 0.6), 1)
            peak_kmh = round(clamp(median_kmh * (1.0 - clamp(congestion_intensity * 0.42, 0.05, 0.34)), 4.4, median_kmh), 1)
            offpeak_kmh = round(clamp(median_kmh * (1.0 + clamp(congestion_intensity * 0.32, 0.04, 0.24)), median_kmh, free_flow_kmh), 1)

            free_flow_sec = max(12.0, round(dist_m / (free_flow_kmh / 3.6)))
            median_sec = max(free_flow_sec, round(dist_m / (median_kmh / 3.6)))
            bti_raw = clamp(0.10 + congestion_intensity * 0.62 + (0.20 if local_pinch > 0.25 else 0.0) + seg_rng.uniform(-0.04, 0.09), 0.08, 0.82)
            p90_sec = max(median_sec, round(median_sec * (1.0 + bti_raw)))

            tti = round(median_sec / free_flow_sec, 2)
            bti = round((p90_sec - median_sec) / median_sec, 2)
            delay_sec = round(max(0.0, median_sec - free_flow_sec), 0)
            sev = compute_bottleneck_severity(median_kmh, tti, bti)
            bclass = classify_bottleneck(median_kmh, tti, bti)
            seg_trips = max(8, int(completed_trips_cnt * seg_rng.uniform(0.82, 0.98)))

            total_median_travel_sec += median_sec
            total_p90_travel_sec += p90_sec

            seg_obj = {
                "city_id": city_id,
                "route_id": rid,
                "route_short_name": rmeta["route_short_name"],
                "transport_mode": mode,
                "operator_name": op,
                "direction_id": d_id,
                "from_stop_id": s_from["stop_id"],
                "from_stop_name": s_from["stop_name"],
                "from_lat": round(s_from["stop_lat"], 6),
                "from_lon": round(s_from["stop_lon"], 6),
                "from_stop_pos": s_from["stop_pos"],
                "to_stop_id": s_to["stop_id"],
                "to_stop_name": s_to["stop_name"],
                "to_lat": round(s_to["stop_lat"], 6),
                "to_lon": round(s_to["stop_lon"], 6),
                "to_stop_pos": s_to["stop_pos"],
                "trips_cnt": seg_trips,
                "dist_m": dist_m,
                "free_flow_travel_sec": free_flow_sec,
                "median_travel_sec": median_sec,
                "p90_travel_sec": p90_sec,
                "free_flow_speed_kmh": free_flow_kmh,
                "median_speed_kmh": median_kmh,
                "peak_median_speed_kmh": peak_kmh,
                "offpeak_median_speed_kmh": offpeak_kmh,
                "delay_sec_per_trip": delay_sec,
                "travel_time_index": tti,
                "buffer_time_index": bti,
                "severity_score": sev,
                "bottleneck_class": bclass,
                "is_statistically_reliable": seg_trips >= 5,
                "diagnosis": diagnose_bottleneck(bclass, median_kmh, tti, bti, peak_kmh, offpeak_kmh),
            }
            route_segments.append(seg_obj)

        median_trip_min = round(max(8.0, total_median_travel_sec / 60.0), 1)
        p90_trip_min = round(max(median_trip_min + 1.5, (total_median_travel_sec * 1.18 + (total_p90_travel_sec - total_median_travel_sec) * 0.35) / 60.0), 1)
        commercial_speed_kmh = round((length_m / (median_trip_min * 60.0)) * 3.6, 1)
        active_vehicles_cnt = max(2, round((2.15 * median_trip_min) / max(4.0, avg_actual_hw_min)))

        breakdown = compute_reliability_breakdown(
            adherence_pct=adherence_pct,
            bunching_rate_pct=bunching_pct,
            gap_rate_pct=gap_pct,
            ewt_min=ewt_min,
            swt_min=swt_min,
            headway_cv=headway_cv,
        )

        # 1D-профиль по остановкам (0.0 -> 1.0): эффект «снежного кома» пачек (Newell-Potts instability)
        stop_profile: list[dict] = []
        n_stops = len(projected_stops)
        for idx, s in enumerate(projected_stops):
            progress = s["stop_pos"]
            # Для ЛРТ/трамваев рост пачек по длине маршрута умеренный, для автобусов в потоке — выраженный
            snowball = (0.45 + 1.05 * progress) if mode != "tram" else (0.72 + 0.52 * progress)
            s_ewt = round(max(-0.15, ewt_min * snowball + rng.uniform(-0.12, 0.14)), 2)
            s_bunch = round(clamp(bunching_pct * snowball + rng.uniform(-0.8, 0.9), 0.5, 42.0), 1)
            s_gap = round(clamp(gap_pct * (0.65 + 0.70 * progress) + rng.uniform(-0.6, 0.7), 0.5, 35.0), 1)
            s_adh = round(clamp(adherence_pct * (1.12 - 0.24 * progress) + rng.uniform(-1.5, 1.5), 25.0, 98.0), 1)
            s_hw = round(avg_actual_hw_min * (0.96 + 0.08 * progress), 1)
            stop_obs = max(12, int(valid_headways_cnt / max(1, n_stops)))
            stop_profile.append(
                {
                    "stop_id": s["stop_id"],
                    "stop_order": idx + 1,
                    "stop_pos": s["stop_pos"],
                    "stop_name": s["stop_name"],
                    "stop_lat": round(s["stop_lat"], 6),
                    "stop_lon": round(s["stop_lon"], 6),
                    "valid_headways_cnt": stop_obs,
                    "avg_actual_headway_min": s_hw,
                    "avg_scheduled_headway_min": sched_hw_min,
                    "ewt_min": s_ewt,
                    "bunching_rate_pct": s_bunch,
                    "gap_rate_pct": s_gap,
                    "headway_adherence_pct": s_adh,
                }
            )
            # Регистрируем вклад маршрута в таблицу доступности остановок
            peak_sched_hw = max(3.5, sched_hw_min * 0.78)
            peak_act_hw = max(3.5, s_hw * 0.84)
            stop_route_stats[s["stop_id"]].append(
                {
                    "route_short_name": rmeta["route_short_name"],
                    "transport_mode": mode,
                    "peak_act_vph": 60.0 / max(3.0, peak_act_hw),
                    "peak_sched_vph": 60.0 / max(3.0, peak_sched_hw),
                    "day_act_vph": 60.0 / max(3.0, s_hw),
                    "ewt_min": s_ewt,
                    "bunching_rate_pct": s_bunch,
                    "adherence_pct": s_adh,
                }
            )

        # Почасовой профиль маршрута (05:00..23:00, weekday & weekend)
        route_hourly: list[dict] = []
        for day_type in ("weekday", "weekend"):
            is_wknd = day_type == "weekend"
            for hr in range(5, 24):
                if 7 <= hr <= 9:
                    band, hw_mult, stress = "morning_peak", (0.78 if not is_wknd else 1.15), (1.38 if not is_wknd else 0.72)
                elif 17 <= hr <= 19:
                    band, hw_mult, stress = "evening_peak", (0.80 if not is_wknd else 1.12), (1.52 if not is_wknd else 0.78)
                elif 10 <= hr <= 16:
                    band, hw_mult, stress = "midday", (1.06 if not is_wknd else 1.18), (0.88 if not is_wknd else 0.75)
                elif 20 <= hr <= 23:
                    band, hw_mult, stress = "evening", (1.35 if not is_wknd else 1.45), 0.76
                else:
                    band, hw_mult, stress = "night", 1.40, 0.68

                h_sched = round(clamp(sched_hw_min * hw_mult, 3.5, 32.0), 1)
                wknd_cv_scale = 0.68 if is_wknd else 1.0
                h_cv = clamp(headway_cv * wknd_cv_scale * (0.72 + 0.30 * stress), 0.10, 0.88)
                h_act = round(h_sched * clamp(1.0 + (delivery_ratio - 1.0) * stress * (0.65 if is_wknd else 1.0), 0.94, 1.32), 1)
                h_swt = round(h_sched / 2.0, 2)
                h_awt = round((h_act / 2.0) * (1.0 + h_cv * h_cv), 2)
                h_ewt = round(h_awt - h_swt, 2)
                h_bunch = round(clamp(bunching_pct * stress, 0.6, 42.0), 1)
                h_gap = round(clamp(gap_pct * stress, 0.5, 35.0), 1)
                h_adh = round(clamp(adherence_pct / (0.86 + 0.16 * stress), 28.0, 97.5), 1)
                h_cnt = max(4, int((valid_headways_cnt / (19 * 2)) * (1.45 / hw_mult) * (0.45 if is_wknd else 1.0)))

                hrow = {
                    "city_id": city_id,
                    "route_id": rid,
                    "route_short_name": rmeta["route_short_name"],
                    "transport_mode": mode,
                    "direction_id": d_id,
                    "day_type": day_type,
                    "local_hour": hr,
                    "time_band": band,
                    "valid_headways_cnt": h_cnt,
                    "avg_actual_headway_min": h_act,
                    "avg_scheduled_headway_min": h_sched,
                    "awt_min": h_awt,
                    "swt_min": h_swt,
                    "ewt_min": h_ewt,
                    "headway_adherence_pct": h_adh,
                    "bunching_rate_pct": h_bunch,
                    "gap_rate_pct": h_gap,
                }
                hourly_rows.append(hrow)
                if day_type == "weekday":
                    route_hourly.append(hrow)

        # Гистограмма отношения actual / scheduled (5 аналитических корзин)
        rem = max(0.0, 100.0 - bunching_pct - adherence_pct - gap_pct)
        early_pct = round(rem * 0.48, 1)
        late_pct = round(max(0.0, 100.0 - bunching_pct - early_pct - adherence_pct - gap_pct), 1)
        histogram = [
            {"bucket": "<0.5x", "label": "Пачка (<0.5×)", "status": "bunched", "share_pct": bunching_pct, "count": round(valid_headways_cnt * bunching_pct / 100)},
            {"bucket": "0.5-0.75x", "label": "Раньше (0.5–0.75×)", "status": "early", "share_pct": early_pct, "count": round(valid_headways_cnt * early_pct / 100)},
            {"bucket": "0.75-1.25x", "label": "В норме (0.75–1.25×)", "status": "on_target", "share_pct": adherence_pct, "count": round(valid_headways_cnt * adherence_pct / 100)},
            {"bucket": "1.25-1.5x", "label": "Опоздание (1.25–1.5×)", "status": "late", "share_pct": late_pct, "count": round(valid_headways_cnt * late_pct / 100)},
            {"bucket": ">1.5x", "label": "Разрыв (>1.5×)", "status": "gap", "share_pct": gap_pct, "count": round(valid_headways_cnt * gap_pct / 100)},
        ]

        summary_obj = {
            "city_id": city_id,
            "route_id": rid,
            "direction_id": d_id,
            "route_short_name": rmeta["route_short_name"],
            "route_long_name": rmeta["route_long_name"],
            "transport_mode": mode,
            "operator_name": op,
            "is_circular": track["is_circular"],
            "is_night": rmeta["is_night"],
            "route_color": rmeta["route_color"],
            "track_length_km": round(length_m / 1000.0, 2),
            "stops_cnt": len(projected_stops),
            "completed_trips_cnt": completed_trips_cnt,
            "active_vehicles_cnt": active_vehicles_cnt,
            "valid_headways_cnt": valid_headways_cnt,
            "avg_actual_headway_min": avg_actual_hw_min,
            "median_actual_headway_min": median_actual_hw_min,
            "p90_actual_headway_min": p90_actual_hw_min,
            "avg_scheduled_headway_min": sched_hw_min,
            "headway_cv": headway_cv,
            "awt_min": awt_min,
            "swt_min": swt_min,
            "ewt_min": ewt_min,
            "headway_adherence_pct": adherence_pct,
            "bunching_rate_pct": bunching_pct,
            "gap_rate_pct": gap_pct,
            "schedule_match_pct": round(rng.uniform(93.5, 99.4), 1),
            "median_trip_duration_min": median_trip_min,
            "p90_trip_duration_min": p90_trip_min,
            "commercial_speed_kmh": commercial_speed_kmh,
            "confidence_level": "high" if valid_headways_cnt >= 50 else ("medium" if valid_headways_cnt >= 15 else "low"),
            **breakdown,
        }
        routes_summary.append(summary_obj)
        route_details[f"{rid}:{d_id}"] = {
            "track_coords": _simplify_coords(track["coords"], max_pts=64),
            "stop_profile": stop_profile,
            "hourly_profile": route_hourly,
            "segments": route_segments,
            "headway_distribution": histogram,
        }
        all_bottlenecks.extend(route_segments)

    # Агрегация почасовых данных города (по mode + day_type + local_hour) для быстрых графиков Overview
    city_hourly_agg: list[dict] = []
    grouped_h: dict[tuple[str, str, int, str], list[dict]] = defaultdict(list)
    for row in hourly_rows:
        grouped_h[(row["transport_mode"], row["day_type"], row["local_hour"], row["time_band"])].append(row)
    for (mode, day_type, hr, band), items in sorted(grouped_h.items()):
        w_tot = sum(x["valid_headways_cnt"] for x in items) or 1
        city_hourly_agg.append(
            {
                "transport_mode": mode,
                "day_type": day_type,
                "local_hour": hr,
                "time_band": band,
                "valid_headways_cnt": w_tot,
                "avg_actual_headway_min": round(sum(x["avg_actual_headway_min"] * x["valid_headways_cnt"] for x in items) / w_tot, 1),
                "avg_scheduled_headway_min": round(sum(x["avg_scheduled_headway_min"] * x["valid_headways_cnt"] for x in items) / w_tot, 1),
                "awt_min": round(sum(x["awt_min"] * x["valid_headways_cnt"] for x in items) / w_tot, 2),
                "swt_min": round(sum(x["swt_min"] * x["valid_headways_cnt"] for x in items) / w_tot, 2),
                "ewt_min": round(sum(x["ewt_min"] * x["valid_headways_cnt"] for x in items) / w_tot, 2),
                "headway_adherence_pct": round(sum(x["headway_adherence_pct"] * x["valid_headways_cnt"] for x in items) / w_tot, 1),
                "bunching_rate_pct": round(sum(x["bunching_rate_pct"] * x["valid_headways_cnt"] for x in items) / w_tot, 1),
                "gap_rate_pct": round(sum(x["gap_rate_pct"] * x["valid_headways_cnt"] for x in items) / w_tot, 1),
            }
        )

    # 14-дневная динамика KPI (по mode и service_date)
    daily_kpis: list[dict] = []
    today = date(2026, 12, 19)
    by_mode: dict[str, list[dict]] = defaultdict(list)
    for r in routes_summary:
        by_mode[r["transport_mode"]].append(r)

    for mode, mroutes in sorted(by_mode.items()):
        w_tot = sum(r["valid_headways_cnt"] for r in mroutes) or 1
        base_adh = sum(r["headway_adherence_pct"] * r["valid_headways_cnt"] for r in mroutes) / w_tot
        base_bunch = sum(r["bunching_rate_pct"] * r["valid_headways_cnt"] for r in mroutes) / w_tot
        base_gap = sum(r["gap_rate_pct"] * r["valid_headways_cnt"] for r in mroutes) / w_tot
        base_ewt = sum(r["ewt_min"] * r["valid_headways_cnt"] for r in mroutes) / w_tot
        base_swt = sum(r["swt_min"] * r["valid_headways_cnt"] for r in mroutes) / w_tot
        base_speed = sum(r["commercial_speed_kmh"] * r["completed_trips_cnt"] for r in mroutes) / (sum(r["completed_trips_cnt"] for r in mroutes) or 1)
        base_daily_trips = sum(r["completed_trips_cnt"] for r in mroutes) / 14.0

        for offset in range(13, -1, -1):
            d = today - timedelta(days=offset)
            d_str = d.isoformat()
            is_wknd = d.weekday() >= 5
            drng = _rng_for(city_id, mode, d_str)
            # Пятница и плохая погода (2 дня в окне) слегка просаживают надёжность; выходные стабильнее
            weather_dip = -4.2 if offset in (4, 9) and not is_wknd else 0.0
            wknd_lift = 4.8 if is_wknd else (-1.4 if d.weekday() == 4 else 0.0)
            adh = round(clamp(base_adh + wknd_lift + weather_dip + drng.uniform(-1.8, 1.8), 40.0, 97.0), 1)
            bunch = round(clamp(base_bunch * (0.78 if is_wknd else 1.05) - weather_dip * 0.45 + drng.uniform(-0.8, 0.8), 1.0, 28.0), 1)
            gap = round(clamp(base_gap * (0.82 if is_wknd else 1.04) - weather_dip * 0.35 + drng.uniform(-0.7, 0.7), 1.0, 24.0), 1)
            ewt = round(max(0.15, base_ewt * (0.76 if is_wknd else 1.04) - weather_dip * 0.14 + drng.uniform(-0.12, 0.12)), 2)
            spd = round(base_speed * (1.09 if is_wknd else 0.98) + weather_dip * 0.25 + drng.uniform(-0.4, 0.4), 1)
            trips_cnt = round(base_daily_trips * (0.74 if is_wknd else 1.08) * drng.uniform(0.95, 1.05))
            sc = compute_reliability_breakdown(adh, bunch, gap, ewt, base_swt)["reliability_score"]

            daily_kpis.append(
                {
                    "city_id": city_id,
                    "service_date": d_str,
                    "day_type": "weekend" if is_wknd else "weekday",
                    "transport_mode": mode,
                    "completed_trips_cnt": trips_cnt,
                    "reliability_score": sc,
                    "ewt_min": ewt,
                    "headway_adherence_pct": adh,
                    "bunching_rate_pct": bunch,
                    "gap_rate_pct": gap,
                    "commercial_speed_kmh": spd,
                }
            )

    # Аудит перевозчиков (строго агрегируется из маршрутов)
    op_groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in routes_summary:
        op_groups[(r["operator_name"], r["transport_mode"])].append(r)

    operators: list[dict] = []
    for (op_name, mode), items in sorted(op_groups.items()):
        w_tot = sum(x["valid_headways_cnt"] for x in items) or 1
        reg = round(sum(x["headway_adherence_pct"] * x["valid_headways_cnt"] for x in items) / w_tot, 1)
        bunch = round(sum(x["bunching_rate_pct"] * x["valid_headways_cnt"] for x in items) / w_tot, 1)
        gap = round(sum(x["gap_rate_pct"] * x["valid_headways_cnt"] for x in items) / w_tot, 1)
        no_anom = round(clamp(100.0 - bunch - gap, 0.0, 100.0), 1)
        awt = round(sum(x["awt_min"] * x["valid_headways_cnt"] for x in items) / w_tot, 2)
        swt = round(sum(x["swt_min"] * x["valid_headways_cnt"] for x in items) / w_tot, 2)
        ewt = round(sum(x["ewt_min"] * x["valid_headways_cnt"] for x in items) / w_tot, 2)
        unique_route_ids = {x["route_id"] for x in items}
        failing_85 = {x["route_id"] for x in items if x["headway_adherence_pct"] < 85.0}
        operators.append(
            {
                "city_id": city_id,
                "operator_name": op_name,
                "transport_mode": mode,
                "routes_cnt": len(unique_route_ids),
                "completed_trips_cnt": sum(x["completed_trips_cnt"] for x in items),
                "active_vehicles_cnt": sum(x["active_vehicles_cnt"] for x in items) // 2 or 2,
                "valid_headways_cnt": w_tot,
                "regularity_pct": reg,
                "no_anomaly_rate_pct": no_anom,
                "bunching_rate_pct": bunch,
                "gap_rate_pct": gap,
                "awt_min": awt,
                "swt_min": swt,
                "ewt_min": ewt,
                "avg_commercial_speed_kmh": round(sum(x["commercial_speed_kmh"] for x in items) / len(items), 1),
                "avg_reliability_score": round(sum(x["reliability_score"] for x in items) / len(items), 1),
                "routes_failing_sla_cnt": len(failing_85),
                "sla_gap_pp": round(reg - 85.0, 1),
                "penalty_risk_tier": compute_sla_risk_tier(reg, 85.0),
                "route_adherence_values": [
                    {"route_id": rid_u, "adherence_pct": round(sum(x["headway_adherence_pct"] for x in items if x["route_id"] == rid_u) / sum(1 for x in items if x["route_id"] == rid_u), 1)}
                    for rid_u in sorted(unique_route_ids)
                ],
            }
        )

    # Покрытие остановок для /api/v1/location-score:
    # 1) Все остановки наших детально смоделированных маршрутов с точными метриками
    # 2) Плюс реальные городские остановки из GTFS (с реальными маршрутами и координатами), чтобы клик в ЛЮБОМ районе работал!
    stops_accessibility: list[dict] = []
    for sid, sm in gtfs["stops_meta"].items():
        all_r = sorted(gtfs["stop_routes_all"].get(sid, set()))
        all_m = sorted(gtfs["stop_modes_all"].get(sid, set()))
        if not all_r:
            continue

        detailed = stop_route_stats.get(sid)
        if detailed:
            # Если на остановке ходят ещё и немоделированные маршруты GTFS, добавляем их реалистичный вклад
            known_names = {x["route_short_name"] for x in detailed}
            extra_routes = [r for r in all_r if r not in known_names]
            act_peak = sum(x["peak_act_vph"] for x in detailed) + len(extra_routes) * 4.2
            sched_peak = sum(x["peak_sched_vph"] for x in detailed) + len(extra_routes) * 4.8
            act_day = sum(x["day_act_vph"] for x in detailed) + len(extra_routes) * 3.2
            ewt_s = round(sum(x["ewt_min"] for x in detailed) / len(detailed), 2)
            bunch_s = round(sum(x["bunching_rate_pct"] for x in detailed) / len(detailed), 1)
            adh_s = round(sum(x["adherence_pct"] for x in detailed) / len(detailed), 1)
        else:
            srng = _rng_for(city_id, "stop", sid)
            hot = _hotspot_factor(city_id, sm["stop_lat"], sm["stop_lon"])
            has_tram = "tram" in all_m
            per_route_sched = (7.2 if has_tram else 5.2) + hot * 4.0 + srng.uniform(-0.8, 1.2)
            sched_peak = len(all_r) * max(2.2, per_route_sched)
            delivery = clamp((0.92 if city_id == "tampere" else 0.87) - hot * 0.22 + srng.uniform(-0.06, 0.05), 0.68, 1.02)
            act_peak = sched_peak * delivery
            act_day = act_peak * 0.72
            ewt_s = round(clamp((0.85 if city_id == "tampere" else 1.45) + hot * 2.4 + srng.uniform(-0.35, 0.55), 0.2, 4.8), 2)
            bunch_s = round(clamp((5.8 if city_id == "tampere" else 9.2) + hot * 14.0 + srng.uniform(-2.0, 2.5), 1.5, 26.0), 1)
            adh_s = round(clamp((82.0 if city_id == "tampere" else 74.5) - hot * 24.0 + srng.uniform(-5.0, 5.0), 46.0, 95.0), 1)

        stops_accessibility.append(
            {
                "stop_id": sid,
                "stop_name": sm["stop_name"],
                "stop_lat": round(sm["stop_lat"], 5),
                "stop_lon": round(sm["stop_lon"], 5),
                "routes_cnt": len(all_r),
                "modes_csv": ",".join(all_m),
                "routes_csv": ",".join(all_r[:16]),
                "actual_departures_per_hour_peak": round(act_peak, 1),
                "scheduled_departures_per_hour_peak": round(sched_peak, 1),
                "actual_departures_per_hour_day": round(act_day, 1),
                "stop_ewt_min": ewt_s,
                "stop_bunching_rate_pct": bunch_s,
                "stop_adherence_pct": adh_s,
            }
        )

    # Храним топ-280 самых значимых сегментов на уровне города для быстрой загрузки карты узких мест
    # (а полные сегменты каждого маршрута уже лежат внутри route_details!)
    all_bottlenecks.sort(key=lambda b: (-b["severity_score"], b["median_speed_kmh"]))
    city_bottlenecks = all_bottlenecks[:280]

    total_trips = sum(r["completed_trips_cnt"] for r in routes_summary)
    total_headways = sum(r["valid_headways_cnt"] for r in routes_summary)
    unique_active_routes = len({r["route_id"] for r in routes_summary})

    pipeline_health = {
        "city_id": city_id,
        "last_ingested_ts": "2026-12-19T18:00:00Z",
        "feed_lag_minutes": 1.4 if city_id == "spb" else 0.9,
        "pings_24h": 1_842_500 if city_id == "spb" else 614_200,
        "active_vehicles_1h": sum(r["active_vehicles_cnt"] for r in routes_summary),
        "routes_with_pings_24h": int(gtfs["total_gtfs_routes"] * (0.91 if city_id == "spb" else 0.96)),
        "gtfs_routes_cnt": gtfs["total_gtfs_routes"],
        "gtfs_stops_cnt": gtfs["total_gtfs_stops"],
        "route_coverage_pct": 91.2 if city_id == "spb" else 96.1,
        "total_trips_cnt": total_trips,
        "trips_24h": round(total_trips / 14.0),
        "total_arrivals_cnt": total_headways + total_trips,
        "arrivals_24h": round((total_headways + total_trips) / 14.0),
        "valid_headways_cnt": total_headways,
        "schedule_match_rate_pct": 97.4 if city_id == "spb" else 98.8,
        "exact_calendar_match_pct": 95.1 if city_id == "spb" else 98.2,
        "status": "healthy",
        "modeled_routes_cnt": unique_active_routes,
    }

    return {
        "routes": routes_summary,
        "route_details": route_details,
        "bottlenecks": city_bottlenecks,
        "hourly_agg": city_hourly_agg,
        "daily_kpis": daily_kpis,
        "operators": operators,
        "stops_accessibility": stops_accessibility,
        "pipeline_health": pipeline_health,
    }


def build_snapshot(output_path: Path = OUTPUT_PATH) -> Path:
    """Генерирует и сохраняет сжатый demo_snapshot.json.gz из реальных GTFS-файлов."""
    cities_payload: dict[str, dict] = {}
    for city_id in ("spb", "tampere"):
        gtfs_dir = BASE_DIR / "data" / f"gtfs_{city_id}"
        if not gtfs_dir.exists():
            raise FileNotFoundError(f"GTFS directory not found: {gtfs_dir}")
        gtfs = _load_city_gtfs(city_id, gtfs_dir)
        cities_payload[city_id] = _synthesize_city_snapshot(city_id, gtfs)
        c = cities_payload[city_id]
        print(
            f"[{city_id}] Built demo snapshot: {len(c['routes'])} route-dirs, "
            f"{len(c['bottlenecks'])} top bottlenecks, {len(c['stops_accessibility'])} stops, "
            f"{len(c['operators'])} operator-mode rows"
        )

    payload = {
        "generated_at": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_note": "Real GTFS Static topology (SPb orgp.spb.ru + Tampere Nysse) + physics-consistent synthetic telemetry",
        "cities": cities_payload,
    }
    raw_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    with gzip.open(output_path, "wb", compresslevel=9) as f:
        f.write(raw_bytes)

    size_kb = output_path.stat().st_size / 1024.0
    print(f"Saved {output_path} ({size_kb:.1f} KB gzipped from {len(raw_bytes) / 1024.0:.1f} KB JSON)")
    return output_path


if __name__ == "__main__":
    build_snapshot()
