import { useCallback, useEffect, useState } from "react";
import type { BottleneckClass, DayType, ReliabilityGrade, TransportMode } from "../types/api";

export type NavSection = "overview" | "routes" | "stops" | "bottlenecks" | "location" | "carriers";
export type CarriersTab = "sla" | "health";

export interface AppRouteState {
  cityId: string;
  section: NavSection;
  routeId: string | null;
  directionId: number | null;
  stopId: string | null;
  includeUnobserved: boolean;
  mode: TransportMode | null;
  dayType: DayType | null;
  grade: ReliabilityGrade | null;
  operator: string | null;
  search: string;
  bottleneckClass: BottleneckClass | null;
  segmentKey: { routeId: string; directionId: number; fromStopId: string; toStopId: string } | null;
  carriersTab: CarriersTab;
  lat: number | null;
  lon: number | null;
  radiusM: number | null;
}

const VALID_SECTIONS = new Set<NavSection>([
  "overview",
  "routes",
  "stops",
  "bottlenecks",
  "location",
  "carriers",
]);
const VALID_MODES = new Set<TransportMode>(["bus", "tram", "trolley", "metro", "rail", "ferry"]);
const VALID_DAYS = new Set<DayType>(["weekday", "weekend"]);
const VALID_GRADES = new Set<ReliabilityGrade>(["A", "B", "C", "D", "F"]);
const VALID_BCLASSES = new Set<BottleneckClass>([
  "chronic_bottleneck",
  "erratic_congestion",
  "moderate_slowdown",
  "free_flow",
]);

export function parseLocation(pathname: string, searchStr: string): AppRouteState {
  const segments = pathname
    .split("/")
    .map((s) => decodeURIComponent(s.trim()))
    .filter(Boolean);

  const params = new URLSearchParams(searchStr);

  // Support both /:city/:section/... and legacy /:section
  let cityId = "spb";
  let section: NavSection = "overview";
  let routeId: string | null = null;
  let stopId: string | null = null;
  let carriersTab: CarriersTab = "sla";

  if (segments.length >= 1) {
    if (VALID_SECTIONS.has(segments[0] as NavSection)) {
      section = segments[0] as NavSection;
      if (section === "routes" && segments[1]) {
        routeId = segments[1];
      } else if (section === "stops" && segments[1]) {
        stopId = segments[1];
      } else if (section === "carriers" && segments[1] === "health") {
        carriersTab = "health";
      }
    } else {
      cityId = segments[0].toLowerCase();
      if (segments[1] && VALID_SECTIONS.has(segments[1] as NavSection)) {
        section = segments[1] as NavSection;
      }
      if (section === "routes" && segments[2]) {
        routeId = segments[2];
      } else if (section === "stops" && segments[2]) {
        stopId = segments[2];
      } else if (section === "carriers" && segments[2] === "health") {
        carriersTab = "health";
      }
    }
  }

  const rawMode = params.get("mode");
  const mode = rawMode && VALID_MODES.has(rawMode as TransportMode) ? (rawMode as TransportMode) : null;

  const rawDay = params.get("day");
  const dayType = rawDay && VALID_DAYS.has(rawDay as DayType) ? (rawDay as DayType) : null;

  const rawGrade = params.get("grade")?.toUpperCase() ?? null;
  const grade = rawGrade && VALID_GRADES.has(rawGrade as ReliabilityGrade) ? (rawGrade as ReliabilityGrade) : null;

  const rawDir = params.get("dir");
  const directionId = rawDir === "0" ? 0 : rawDir === "1" ? 1 : null;

  const includeUnobserved = params.get("all") === "1";
  const operator = params.get("operator") || null;
  const search = params.get("q") || "";

  const rawBclass = params.get("class");
  const bottleneckClass =
    rawBclass && VALID_BCLASSES.has(rawBclass as BottleneckClass) ? (rawBclass as BottleneckClass) : null;

  const segRoute = params.get("seg_route");
  const segFrom = params.get("from");
  const segTo = params.get("to");
  const segDir = params.get("seg_dir");
  const segmentKey =
    segRoute && segFrom && segTo
      ? {
          routeId: segRoute,
          directionId: segDir === "1" ? 1 : 0,
          fromStopId: segFrom,
          toStopId: segTo,
        }
      : null;

  const rawLat = params.get("lat");
  const rawLon = params.get("lon");
  const rawR = params.get("r");
  const parsedLat = rawLat !== null ? Number(rawLat) : NaN;
  const parsedLon = rawLon !== null ? Number(rawLon) : NaN;
  const parsedR = rawR !== null ? Number(rawR) : NaN;

  const lat = Number.isFinite(parsedLat) && parsedLat >= -90 && parsedLat <= 90 ? parsedLat : null;
  const lon = Number.isFinite(parsedLon) && parsedLon >= -180 && parsedLon <= 180 ? parsedLon : null;
  const radiusM = Number.isFinite(parsedR) && parsedR >= 150 && parsedR <= 1500 ? Math.round(parsedR) : null;

  return {
    cityId,
    section,
    routeId,
    directionId,
    stopId,
    includeUnobserved,
    mode,
    dayType,
    grade,
    operator,
    search,
    bottleneckClass,
    segmentKey,
    carriersTab,
    lat,
    lon,
    radiusM,
  };
}

export function buildUrl(state: AppRouteState): string {
  const parts = [encodeURIComponent(state.cityId), state.section];
  if (state.section === "routes" && state.routeId) {
    parts.push(encodeURIComponent(state.routeId));
  } else if (state.section === "stops" && state.stopId) {
    parts.push(encodeURIComponent(state.stopId));
  } else if (state.section === "carriers" && state.carriersTab === "health") {
    parts.push("health");
  }

  const params = new URLSearchParams();
  if (state.mode && state.section !== "location" && !(state.section === "carriers" && state.carriersTab === "health")) {
    params.set("mode", state.mode);
  }
  if (state.section === "overview" && state.dayType) {
    params.set("day", state.dayType);
  }
  if (state.section === "routes") {
    if (state.routeId) {
      if (state.directionId !== null) params.set("dir", String(state.directionId));
    } else {
      if (state.grade) params.set("grade", state.grade);
      if (state.operator) params.set("operator", state.operator);
      if (state.includeUnobserved) params.set("all", "1");
      if (state.search.trim()) params.set("q", state.search.trim());
    }
  }
  if (state.section === "stops" && !state.stopId) {
    if (state.includeUnobserved) params.set("all", "1");
    if (state.search.trim()) params.set("q", state.search.trim());
  }
  if (state.section === "bottlenecks") {
    if (state.bottleneckClass) params.set("class", state.bottleneckClass);
    if (state.search.trim()) params.set("q", state.search.trim());
    if (state.segmentKey) {
      params.set("seg_route", state.segmentKey.routeId);
      params.set("seg_dir", String(state.segmentKey.directionId));
      params.set("from", state.segmentKey.fromStopId);
      params.set("to", state.segmentKey.toStopId);
    }
  }
  if (state.section === "location") {
    if (state.lat !== null && state.lon !== null) {
      params.set("lat", state.lat.toFixed(5));
      params.set("lon", state.lon.toFixed(5));
    }
    if (state.radiusM !== null && state.radiusM !== 500) {
      params.set("r", String(state.radiusM));
    }
  }

  const qs = params.toString();
  return `/${parts.join("/")}${qs ? `?${qs}` : ""}`;
}

export function useAppRouter() {
  const [routeState, setRouteState] = useState<AppRouteState>(() =>
    parseLocation(window.location.pathname, window.location.search),
  );

  // Normalize root "/" -> "/spb/overview" via replaceState so Back never loops
  useEffect(() => {
    const canonical = buildUrl(routeState);
    const current = `${window.location.pathname}${window.location.search}`;
    if (window.location.pathname === "/" || window.location.pathname === "") {
      window.history.replaceState(null, "", canonical);
    } else if (current !== canonical && window.location.pathname.split("/").filter(Boolean).length === 1) {
      window.history.replaceState(null, "", canonical);
    }
  }, []);

  useEffect(() => {
    const onPopState = () => {
      setRouteState(parseLocation(window.location.pathname, window.location.search));
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const navigate = useCallback(
    (
      updater: Partial<AppRouteState> | ((prev: AppRouteState) => AppRouteState),
      opts: { replace?: boolean } = {},
    ) => {
      setRouteState((prev) => {
        const next = typeof updater === "function" ? updater(prev) : { ...prev, ...updater };
        const nextUrl = buildUrl(next);
        const currentUrl = `${window.location.pathname}${window.location.search}`;
        if (nextUrl !== currentUrl) {
          if (opts.replace) {
            window.history.replaceState(null, "", nextUrl);
          } else {
            window.history.pushState(null, "", nextUrl);
          }
        }
        return next;
      });
    },
    [],
  );

  return { routeState, navigate };
}
