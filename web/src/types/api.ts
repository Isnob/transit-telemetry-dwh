export type TransportMode = "bus" | "tram" | "trolley" | "metro" | "rail" | "ferry" | "other";
export type DayType = "weekday" | "weekend";
export type ReliabilityGrade = "A" | "B" | "C" | "D" | "F" | "—";
export type BottleneckClass =
  | "chronic_bottleneck"
  | "erratic_congestion"
  | "moderate_slowdown"
  | "free_flow";
export type RiskTier = "low" | "medium" | "high" | "critical";

export interface DataSourceMeta {
  mode: "live_trino" | string;
  label: string;
  catalog?: string | null;
  schema_name?: string | null;
}

export interface Landmark {
  name: string;
  lat: number;
  lon: number;
}

export interface CityInfo {
  city_id: string;
  display_name: string;
  country: string;
  timezone: string;
  center: { lat: number; lon: number; zoom: number };
  bbox: { lat_min: number; lat_max: number; lon_min: number; lon_max: number };
  modes: TransportMode[];
  routes_cnt: number;
  stops_cnt: number;
  landmarks: Landmark[];
}

export interface OverviewKPIs {
  reliability_score: number;
  reliability_grade: ReliabilityGrade;
  awt_min: number;
  swt_min: number | null;
  ewt_min: number | null;
  headway_adherence_pct: number | null;
  bunching_rate_pct: number;
  gap_rate_pct: number;
  commercial_speed_kmh: number | null;
  completed_trips_cnt: number;
  active_vehicles_cnt: number;
  observed_routes_cnt: number;
  valid_headways_cnt: number;
}

export interface HourlyPulsePoint {
  local_hour: number;
  time_band: string;
  avg_actual_headway_min: number;
  avg_scheduled_headway_min: number | null;
  awt_min: number;
  swt_min: number | null;
  ewt_min: number | null;
  headway_adherence_pct: number | null;
  bunching_rate_pct: number;
  gap_rate_pct: number;
  valid_headways_cnt: number;
}

export interface HourlyTimelinePoint extends HourlyPulsePoint {
  service_date: string;
}

export interface ModeComparisonRow {
  transport_mode: TransportMode;
  routes_cnt: number;
  completed_trips_cnt: number;
  active_vehicles_cnt: number;
  reliability_score: number;
  ewt_min: number | null;
  headway_adherence_pct: number | null;
  bunching_rate_pct: number;
  gap_rate_pct: number;
  commercial_speed_kmh: number | null;
}

export interface DailyTrendPoint {
  service_date: string;
  day_type: DayType;
  reliability_score: number;
  ewt_min: number | null;
  headway_adherence_pct: number | null;
  bunching_rate_pct: number;
  gap_rate_pct: number;
  completed_trips_cnt: number;
  valid_headways_cnt: number;
  commercial_speed_kmh: number | null;
}

export interface RouteSummary {
  city_id: string;
  route_id: string;
  direction_id: number;
  route_short_name: string;
  route_long_name: string;
  transport_mode: TransportMode;
  operator_name: string;
  is_circular: boolean;
  is_night: boolean;
  route_color: string | null;
  track_length_km: number | null;
  stops_cnt: number;
  origin_stop_name?: string | null;
  destination_stop_name?: string | null;
  completed_trips_cnt: number;
  active_vehicles_cnt: number;
  valid_headways_cnt: number;
  avg_actual_headway_min: number | null;
  median_actual_headway_min: number | null;
  p90_actual_headway_min: number | null;
  avg_scheduled_headway_min: number | null;
  headway_cv: number | null;
  awt_min: number | null;
  swt_min: number | null;
  ewt_min: number | null;
  headway_adherence_pct: number | null;
  bunching_rate_pct: number;
  gap_rate_pct: number;
  schedule_match_pct: number;
  median_trip_duration_min: number | null;
  p90_trip_duration_min: number | null;
  commercial_speed_kmh: number | null;
  score_adherence_component: number;
  score_bunching_component: number;
  score_gap_component: number;
  score_ewt_component: number;
  reliability_score: number;
  reliability_grade: ReliabilityGrade;
  confidence_level: "high" | "medium" | "low";
}

export interface BottleneckSegment {
  city_id: string;
  route_id: string;
  route_short_name: string;
  transport_mode: TransportMode;
  operator_name: string;
  direction_id: number;
  from_stop_id: string;
  from_stop_name: string;
  from_lat: number;
  from_lon: number;
  from_stop_pos: number;
  to_stop_id: string;
  to_stop_name: string;
  to_lat: number;
  to_lon: number;
  to_stop_pos: number;
  trips_cnt: number;
  dist_m: number;
  free_flow_travel_sec: number;
  median_travel_sec: number;
  p90_travel_sec: number;
  free_flow_speed_kmh: number;
  median_speed_kmh: number;
  peak_median_speed_kmh: number | null;
  offpeak_median_speed_kmh: number | null;
  delay_sec_per_trip: number;
  travel_time_index: number;
  buffer_time_index: number;
  severity_score: number;
  bottleneck_class: BottleneckClass;
  is_statistically_reliable: boolean;
  diagnosis: string;
}

export interface OverviewResponse {
  city_id: string;
  data_source: DataSourceMeta;
  kpis: OverviewKPIs;
  hourly_pulse: HourlyPulsePoint[];
  hourly_timeline?: HourlyTimelinePoint[];
  mode_comparison: ModeComparisonRow[];
  daily_trend: DailyTrendPoint[];
  worst_routes: RouteSummary[];
  best_routes: RouteSummary[];
  top_bottlenecks: BottleneckSegment[];
}

export interface RoutesListResponse {
  city_id: string;
  data_source: DataSourceMeta;
  total: number;
  items: RouteSummary[];
}

export interface RouteStopProfilePoint {
  stop_id: string;
  stop_order: number;
  stop_pos: number;
  stop_name: string;
  stop_lat: number;
  stop_lon: number;
  valid_headways_cnt: number;
  avg_actual_headway_min: number | null;
  avg_scheduled_headway_min: number | null;
  ewt_min: number | null;
  bunching_rate_pct: number | null;
  gap_rate_pct: number | null;
  headway_adherence_pct: number | null;
}

export interface HeadwayHistogramBucket {
  bucket: string;
  label: string;
  status: string;
  share_pct: number;
  count: number;
}

export interface RouteDetailResponse {
  city_id: string;
  data_source: DataSourceMeta;
  summary: RouteSummary;
  available_directions: number[];
  track_coords: [number, number][];
  stop_profile: RouteStopProfilePoint[];
  hourly_profile: HourlyPulsePoint[];
  segments: BottleneckSegment[];
  headway_distribution: HeadwayHistogramBucket[];
}

export interface BottlenecksResponse {
  city_id: string;
  data_source: DataSourceMeta;
  total: number;
  summary_stats: {
    chronic_cnt: number;
    erratic_cnt: number;
    avg_median_speed_kmh: number;
    avg_tti: number;
    total_vehicle_delay_hours: number;
  };
  items: BottleneckSegment[];
}

export interface NearbyStopInfo {
  stop_id: string;
  stop_name: string;
  stop_lat: number;
  stop_lon: number;
  distance_m: number;
  walk_distance_m: number;
  walk_time_min: number;
  distance_weight: number;
  routes_cnt: number;
  modes: TransportMode[];
  routes: string[];
  actual_departures_per_hour_peak: number;
  scheduled_departures_per_hour_peak: number;
  actual_departures_per_hour_day: number;
  stop_ewt_min: number | null;
  stop_adherence_pct: number | null;
  stop_bunching_rate_pct: number | null;
}

export interface LocationScoreResponse {
  city_id: string;
  lat: number;
  lon: number;
  radius_m: number;
  data_source: DataSourceMeta;
  score: number;
  tier: string;
  score_supply_component: number;
  score_diversity_component: number;
  score_reliability_component: number;
  stops_in_radius: number;
  unique_routes_cnt: number;
  modes_available: TransportMode[];
  effective_actual_veh_per_hour: number;
  effective_scheduled_veh_per_hour: number;
  supply_delivery_pct: number | null;
  avg_ewt_min: number | null;
  avg_adherence_pct: number | null;
  nearest_stop_walk_min: number | null;
  mode_breakdown: {
    transport_mode: TransportMode;
    unique_routes_cnt: number;
    effective_actual_veh_per_hour: number;
  }[];
  stops: NearbyStopInfo[];
}

export interface OperatorSLARow {
  city_id: string;
  operator_name: string;
  transport_mode: TransportMode;
  routes_cnt: number;
  completed_trips_cnt: number;
  active_vehicles_cnt: number;
  valid_headways_cnt: number;
  regularity_pct: number;
  no_anomaly_rate_pct: number;
  bunching_rate_pct: number;
  gap_rate_pct: number;
  awt_min: number | null;
  swt_min: number | null;
  ewt_min: number | null;
  avg_commercial_speed_kmh: number | null;
  avg_reliability_score: number | null;
  routes_failing_sla_cnt: number;
  sla_gap_pp: number;
  penalty_risk_tier: RiskTier;
}

export interface OperatorsResponse {
  city_id: string;
  sla_target_pct: number;
  data_source: DataSourceMeta;
  items: OperatorSLARow[];
}

export interface PipelineHealthRow {
  city_id: string;
  display_name: string;
  timezone: string;
  last_ingested_ts: string | null;
  feed_lag_minutes: number | null;
  total_pings_cnt: number;
  pings_24h: number;
  active_vehicles_1h: number;
  routes_observed_total: number;
  routes_with_pings_24h: number;
  gtfs_routes_cnt: number;
  gtfs_stops_cnt: number;
  route_coverage_pct: number;
  total_trips_cnt: number;
  trips_24h: number;
  total_arrivals_cnt: number;
  arrivals_24h: number;
  valid_headways_cnt: number;
  schedule_match_rate_pct: number;
  exact_calendar_match_pct: number;
  status: string;
}

export interface PipelineHealthResponse {
  data_source: DataSourceMeta;
  cities: PipelineHealthRow[];
}

export interface StopSummary {
  city_id: string;
  stop_id: string;
  stop_code: string | null;
  stop_name: string;
  stop_lat: number;
  stop_lon: number;
  wheelchair_boarding: number | null;
  routes_cnt: number;
  directions_cnt: number;
  modes: TransportMode[];
  routes: string[];
  valid_headways_cnt: number;
  total_arrivals_cnt: number;
  observed_days_cnt: number;
  actual_departures_per_hour_peak: number;
  scheduled_departures_per_hour_peak: number;
  actual_departures_per_hour_day: number;
  scheduled_departures_per_hour_day: number;
  actual_departures_per_hour_avg: number;
  scheduled_departures_per_hour_avg: number;
  supply_delivery_pct: number | null;
  stop_awt_min: number | null;
  stop_swt_min: number | null;
  stop_ewt_min: number | null;
  stop_adherence_pct: number | null;
  stop_bunching_rate_pct: number | null;
  stop_gap_rate_pct: number | null;
}

export interface StopsListResponse {
  city_id: string;
  data_source: DataSourceMeta;
  total: number;
  summary_stats: {
    active_stops_cnt: number;
    multimodal_stops_cnt: number;
    avg_peak_veh_per_hour: number;
    avg_ewt_min: number;
    avg_adherence_pct: number;
  };
  items: StopSummary[];
}

export interface StopRouteDirectionStat {
  route_id: string;
  route_short_name: string;
  route_long_name: string;
  transport_mode: TransportMode;
  operator_name: string;
  route_color: string | null;
  is_circular: boolean;
  direction_id: number;
  origin_stop_name: string | null;
  destination_stop_name: string | null;
  stop_order: number | null;
  stop_pos: number | null;
  arrivals_cnt: number;
  valid_headways_cnt: number;
  actual_vehicles_per_hour_peak: number;
  scheduled_vehicles_per_hour_peak: number;
  actual_vehicles_per_hour_day: number;
  scheduled_vehicles_per_hour_day: number;
  actual_vehicles_per_hour_avg: number;
  scheduled_vehicles_per_hour_avg: number;
  avg_actual_headway_min: number | null;
  avg_scheduled_headway_min: number | null;
  ewt_min: number | null;
  headway_adherence_pct: number | null;
  bunching_rate_pct: number | null;
  gap_rate_pct: number | null;
}

export interface StopDirectionCorridor {
  destination_label: string;
  routes_cnt: number;
  directions_cnt: number;
  routes: string[];
  modes: TransportMode[];
  actual_vehicles_per_hour_peak: number;
  scheduled_vehicles_per_hour_peak: number;
  actual_vehicles_per_hour_avg: number;
  combined_headway_min: number | null;
}

export interface StopModeBreakdown {
  transport_mode: TransportMode;
  routes_cnt: number;
  directions_cnt: number;
  actual_vehicles_per_hour_peak: number;
  scheduled_vehicles_per_hour_peak: number;
  actual_vehicles_per_hour_avg: number;
}

export interface StopHourlyArrivalPoint {
  local_hour: number;
  avg_arrivals_cnt: number;
  total_arrivals_cnt: number;
  observed_days_cnt: number;
  awt_min: number | null;
  swt_min: number | null;
  ewt_min: number | null;
  bunching_rate_pct: number | null;
}

export interface NearbyPlatformInfo {
  stop_id: string;
  stop_code: string | null;
  stop_name: string;
  stop_lat: number;
  stop_lon: number;
  distance_m: number;
  is_same_name: boolean;
  modes: TransportMode[];
  routes: string[];
  actual_departures_per_hour_peak: number;
}

export interface StopDetailResponse {
  city_id: string;
  data_source: DataSourceMeta;
  summary: StopSummary;
  directions: StopRouteDirectionStat[];
  corridors: StopDirectionCorridor[];
  mode_breakdown: StopModeBreakdown[];
  hourly_profile: StopHourlyArrivalPoint[];
  nearby_platforms: NearbyPlatformInfo[];
}
