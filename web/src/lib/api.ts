import type {
  BottleneckClass,
  BottlenecksResponse,
  CityInfo,
  DayType,
  LocationScoreResponse,
  OperatorsResponse,
  OverviewResponse,
  PipelineHealthResponse,
  ReliabilityGrade,
  RouteDetailResponse,
  RoutesListResponse,
  TransportMode,
} from "../types/api";

const API_BASE = "/api/v1";

async function fetchJson<T>(
  path: string,
  params?: Record<string, string | number | undefined | null>,
  signal?: AbortSignal,
): Promise<T> {
  const qs = new URLSearchParams();
  if (params) {
    for (const [k, v] of Object.entries(params)) {
      if (v !== undefined && v !== null && v !== "") {
        qs.set(k, String(v));
      }
    }
  }
  const url = `${API_BASE}${path}${qs.toString() ? `?${qs.toString()}` : ""}`;
  const res = await fetch(url, { signal });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`API ${res.status}: ${text || res.statusText}`);
  }
  return (await res.json()) as T;
}

export const api = {
  getCities: (signal?: AbortSignal) => fetchJson<CityInfo[]>("/cities", undefined, signal),

  getOverview: (
    cityId: string,
    opts?: { mode?: TransportMode | null; dayType?: DayType | null },
    signal?: AbortSignal,
  ) =>
    fetchJson<OverviewResponse>(
      "/overview",
      {
        city_id: cityId,
        mode: opts?.mode ?? undefined,
        day_type: opts?.dayType ?? undefined,
      },
      signal,
    ),

  getRoutes: (
    cityId: string,
    opts?: {
      mode?: TransportMode | null;
      grade?: ReliabilityGrade | null;
      operator?: string | null;
      search?: string;
      directionId?: number | null;
      sortBy?: string;
      sortDir?: "asc" | "desc";
      limit?: number;
    },
    signal?: AbortSignal,
  ) =>
    fetchJson<RoutesListResponse>(
      "/routes",
      {
        city_id: cityId,
        mode: opts?.mode ?? undefined,
        grade: opts?.grade ?? undefined,
        operator: opts?.operator ?? undefined,
        search: opts?.search?.trim() || undefined,
        direction_id: opts?.directionId ?? undefined,
        sort_by: opts?.sortBy,
        sort_dir: opts?.sortDir,
        limit: opts?.limit ?? 150,
      },
      signal,
    ),

  getRouteDetail: (
    cityId: string,
    routeId: string,
    directionId?: number | null,
    signal?: AbortSignal,
  ) =>
    fetchJson<RouteDetailResponse>(
      `/routes/${encodeURIComponent(routeId)}`,
      { city_id: cityId, direction_id: directionId ?? undefined },
      signal,
    ),

  getBottlenecks: (
    cityId: string,
    opts?: {
      mode?: TransportMode | null;
      bottleneckClass?: BottleneckClass | null;
      minTrips?: number;
      search?: string;
      sortBy?: string;
      sortDir?: "asc" | "desc";
      limit?: number;
    },
    signal?: AbortSignal,
  ) =>
    fetchJson<BottlenecksResponse>(
      "/bottlenecks",
      {
        city_id: cityId,
        mode: opts?.mode ?? undefined,
        bottleneck_class: opts?.bottleneckClass ?? undefined,
        min_trips: opts?.minTrips ?? 5,
        search: opts?.search?.trim() || undefined,
        sort_by: opts?.sortBy ?? "severity_score",
        sort_dir: opts?.sortDir ?? "desc",
        limit: opts?.limit ?? 160,
      },
      signal,
    ),

  getLocationScore: (
    cityId: string,
    lat: number,
    lon: number,
    radiusM: number,
    signal?: AbortSignal,
  ) =>
    fetchJson<LocationScoreResponse>(
      "/location-score",
      { city_id: cityId, lat: lat.toFixed(6), lon: lon.toFixed(6), radius_m: radiusM },
      signal,
    ),

  getOperators: (
    cityId: string,
    slaTargetPct: number,
    mode?: TransportMode | null,
    signal?: AbortSignal,
  ) =>
    fetchJson<OperatorsResponse>(
      "/operators",
      { city_id: cityId, sla_target_pct: slaTargetPct, mode: mode ?? undefined },
      signal,
    ),

  getPipelineHealth: (signal?: AbortSignal) =>
    fetchJson<PipelineHealthResponse>("/pipeline-health", undefined, signal),
};
