"""Pydantic v2 response schemas for the TransitPulse Analytics API."""

from __future__ import annotations

from pydantic import BaseModel, Field


class DataSourceMeta(BaseModel):
    mode: str = Field(..., description="Источник данных: live_trino")
    label: str
    catalog: str | None = None
    schema_name: str | None = None


class Landmark(BaseModel):
    name: str
    lat: float
    lon: float


class CityCenter(BaseModel):
    lat: float
    lon: float
    zoom: int = 12


class CityBBox(BaseModel):
    lat_min: float
    lat_max: float
    lon_min: float
    lon_max: float


class CityInfo(BaseModel):
    city_id: str
    display_name: str
    country: str
    timezone: str
    center: CityCenter
    bbox: CityBBox
    modes: list[str]
    routes_cnt: int
    stops_cnt: int
    landmarks: list[Landmark]


class HealthResponse(BaseModel):
    status: str
    data_source: DataSourceMeta
    cities: list[str]


class OverviewKPIs(BaseModel):
    reliability_score: float
    reliability_grade: str
    awt_min: float
    swt_min: float | None = None
    ewt_min: float | None = None
    headway_adherence_pct: float | None = None
    bunching_rate_pct: float
    gap_rate_pct: float
    commercial_speed_kmh: float | None = None
    completed_trips_cnt: int
    active_vehicles_cnt: int
    observed_routes_cnt: int
    valid_headways_cnt: int


class HourlyPulsePoint(BaseModel):
    local_hour: int
    time_band: str
    avg_actual_headway_min: float
    avg_scheduled_headway_min: float | None = None
    awt_min: float
    swt_min: float | None = None
    ewt_min: float | None = None
    headway_adherence_pct: float | None = None
    bunching_rate_pct: float
    gap_rate_pct: float
    valid_headways_cnt: int


class HourlyTimelinePoint(HourlyPulsePoint):
    service_date: str


class ModeComparisonRow(BaseModel):
    transport_mode: str
    routes_cnt: int
    completed_trips_cnt: int
    active_vehicles_cnt: int
    reliability_score: float
    ewt_min: float | None = None
    headway_adherence_pct: float | None = None
    bunching_rate_pct: float
    gap_rate_pct: float
    commercial_speed_kmh: float | None = None


class DailyTrendPoint(BaseModel):
    service_date: str
    day_type: str
    reliability_score: float
    ewt_min: float | None = None
    headway_adherence_pct: float | None = None
    bunching_rate_pct: float
    gap_rate_pct: float
    completed_trips_cnt: int
    valid_headways_cnt: int = 0
    commercial_speed_kmh: float | None = None


class RouteSummary(BaseModel):
    city_id: str
    route_id: str
    direction_id: int
    route_short_name: str
    route_long_name: str
    transport_mode: str
    operator_name: str
    is_circular: bool = False
    is_night: bool = False
    route_color: str | None = None
    track_length_km: float | None = None
    stops_cnt: int = 0
    origin_stop_name: str | None = None
    destination_stop_name: str | None = None
    completed_trips_cnt: int = 0
    active_vehicles_cnt: int = 0
    valid_headways_cnt: int = 0
    avg_actual_headway_min: float | None = None
    median_actual_headway_min: float | None = None
    p90_actual_headway_min: float | None = None
    avg_scheduled_headway_min: float | None = None
    headway_cv: float | None = None
    awt_min: float | None = None
    swt_min: float | None = None
    ewt_min: float | None = None
    headway_adherence_pct: float | None = None
    bunching_rate_pct: float = 0.0
    gap_rate_pct: float = 0.0
    schedule_match_pct: float = 0.0
    median_trip_duration_min: float | None = None
    p90_trip_duration_min: float | None = None
    commercial_speed_kmh: float | None = None
    score_adherence_component: float
    score_bunching_component: float
    score_gap_component: float
    score_ewt_component: float
    reliability_score: float
    reliability_grade: str
    confidence_level: str


class BottleneckSegment(BaseModel):
    city_id: str
    route_id: str
    route_short_name: str
    transport_mode: str
    operator_name: str
    direction_id: int
    from_stop_id: str
    from_stop_name: str
    from_lat: float
    from_lon: float
    from_stop_pos: float
    to_stop_id: str
    to_stop_name: str
    to_lat: float
    to_lon: float
    to_stop_pos: float
    trips_cnt: int
    dist_m: float
    free_flow_travel_sec: float
    median_travel_sec: float
    p90_travel_sec: float
    free_flow_speed_kmh: float
    median_speed_kmh: float
    peak_median_speed_kmh: float | None = None
    offpeak_median_speed_kmh: float | None = None
    delay_sec_per_trip: float
    travel_time_index: float
    buffer_time_index: float
    severity_score: float
    bottleneck_class: str
    is_statistically_reliable: bool
    diagnosis: str


class OverviewResponse(BaseModel):
    city_id: str
    data_source: DataSourceMeta
    kpis: OverviewKPIs
    hourly_pulse: list[HourlyPulsePoint]
    hourly_timeline: list[HourlyTimelinePoint] = Field(default_factory=list)
    mode_comparison: list[ModeComparisonRow]
    daily_trend: list[DailyTrendPoint]
    worst_routes: list[RouteSummary]
    best_routes: list[RouteSummary]
    top_bottlenecks: list[BottleneckSegment]


class RoutesListResponse(BaseModel):
    city_id: str
    data_source: DataSourceMeta
    total: int
    items: list[RouteSummary]


class RouteStopProfilePoint(BaseModel):
    stop_id: str
    stop_order: int
    stop_pos: float
    stop_name: str
    stop_lat: float
    stop_lon: float
    valid_headways_cnt: int
    avg_actual_headway_min: float | None = None
    avg_scheduled_headway_min: float | None = None
    ewt_min: float | None = None
    bunching_rate_pct: float | None = None
    gap_rate_pct: float | None = None
    headway_adherence_pct: float | None = None


class HeadwayHistogramBucket(BaseModel):
    bucket: str
    label: str
    status: str
    share_pct: float
    count: int


class RouteDetailResponse(BaseModel):
    city_id: str
    data_source: DataSourceMeta
    summary: RouteSummary
    available_directions: list[int]
    track_coords: list[list[float]] = Field(..., description="Polyline coordinates [[lat, lon], ...]")
    stop_profile: list[RouteStopProfilePoint]
    hourly_profile: list[HourlyPulsePoint]
    segments: list[BottleneckSegment]
    headway_distribution: list[HeadwayHistogramBucket]


class BottlenecksResponse(BaseModel):
    city_id: str
    data_source: DataSourceMeta
    total: int
    summary_stats: dict[str, float | int]
    items: list[BottleneckSegment]


class NearbyStopInfo(BaseModel):
    stop_id: str
    stop_name: str
    stop_lat: float
    stop_lon: float
    distance_m: int
    walk_distance_m: int
    walk_time_min: float
    distance_weight: float
    routes_cnt: int
    modes: list[str]
    routes: list[str]
    actual_departures_per_hour_peak: float
    scheduled_departures_per_hour_peak: float
    actual_departures_per_hour_day: float
    stop_ewt_min: float | None = None
    stop_adherence_pct: float | None = None
    stop_bunching_rate_pct: float | None = None


class ModeSupplyBreakdown(BaseModel):
    transport_mode: str
    unique_routes_cnt: int
    effective_actual_veh_per_hour: float


class LocationScoreResponse(BaseModel):
    city_id: str
    lat: float
    lon: float
    radius_m: int
    data_source: DataSourceMeta
    score: float
    tier: str
    score_supply_component: float
    score_diversity_component: float
    score_reliability_component: float
    stops_in_radius: int
    unique_routes_cnt: int
    modes_available: list[str]
    effective_actual_veh_per_hour: float
    effective_scheduled_veh_per_hour: float
    supply_delivery_pct: float | None = None
    avg_ewt_min: float | None = None
    avg_adherence_pct: float | None = None
    nearest_stop_walk_min: float | None = None
    mode_breakdown: list[ModeSupplyBreakdown]
    stops: list[NearbyStopInfo]


class OperatorSLARow(BaseModel):
    city_id: str
    operator_name: str
    transport_mode: str
    routes_cnt: int
    completed_trips_cnt: int
    active_vehicles_cnt: int
    valid_headways_cnt: int
    regularity_pct: float
    no_anomaly_rate_pct: float
    bunching_rate_pct: float
    gap_rate_pct: float
    awt_min: float | None = None
    swt_min: float | None = None
    ewt_min: float | None = None
    avg_commercial_speed_kmh: float | None = None
    avg_reliability_score: float | None = None
    routes_failing_sla_cnt: int
    sla_gap_pp: float
    penalty_risk_tier: str


class OperatorsResponse(BaseModel):
    city_id: str
    sla_target_pct: float
    data_source: DataSourceMeta
    items: list[OperatorSLARow]


class PipelineHealthRow(BaseModel):
    city_id: str
    display_name: str
    timezone: str
    last_ingested_ts: str | None = None
    feed_lag_minutes: float | None = None
    total_pings_cnt: int = 0
    pings_24h: int
    active_vehicles_1h: int
    routes_observed_total: int = 0
    routes_with_pings_24h: int
    gtfs_routes_cnt: int
    gtfs_stops_cnt: int
    route_coverage_pct: float
    total_trips_cnt: int
    trips_24h: int
    total_arrivals_cnt: int
    arrivals_24h: int
    valid_headways_cnt: int
    schedule_match_rate_pct: float
    exact_calendar_match_pct: float
    status: str


class PipelineHealthResponse(BaseModel):
    data_source: DataSourceMeta
    cities: list[PipelineHealthRow]


class StopSummary(BaseModel):
    city_id: str
    stop_id: str
    stop_code: str | None = None
    stop_name: str
    stop_lat: float
    stop_lon: float
    wheelchair_boarding: int | None = None
    routes_cnt: int = 0
    directions_cnt: int = 0
    modes: list[str] = Field(default_factory=list)
    routes: list[str] = Field(default_factory=list)
    valid_headways_cnt: int = 0
    total_arrivals_cnt: int = 0
    observed_days_cnt: int = 0
    actual_departures_per_hour_peak: float = 0.0
    scheduled_departures_per_hour_peak: float = 0.0
    actual_departures_per_hour_day: float = 0.0
    scheduled_departures_per_hour_day: float = 0.0
    actual_departures_per_hour_avg: float = 0.0
    scheduled_departures_per_hour_avg: float = 0.0
    supply_delivery_pct: float | None = None
    stop_awt_min: float | None = None
    stop_swt_min: float | None = None
    stop_ewt_min: float | None = None
    stop_adherence_pct: float | None = None
    stop_bunching_rate_pct: float | None = None
    stop_gap_rate_pct: float | None = None


class StopsListResponse(BaseModel):
    city_id: str
    data_source: DataSourceMeta
    total: int
    summary_stats: dict[str, float | int]
    items: list[StopSummary]


class StopRouteDirectionStat(BaseModel):
    route_id: str
    route_short_name: str
    route_long_name: str
    transport_mode: str
    operator_name: str
    route_color: str | None = None
    is_circular: bool = False
    direction_id: int
    origin_stop_name: str | None = None
    destination_stop_name: str | None = None
    stop_order: int | None = None
    stop_pos: float | None = None
    arrivals_cnt: int = 0
    valid_headways_cnt: int = 0
    actual_vehicles_per_hour_peak: float = 0.0
    scheduled_vehicles_per_hour_peak: float = 0.0
    actual_vehicles_per_hour_day: float = 0.0
    scheduled_vehicles_per_hour_day: float = 0.0
    actual_vehicles_per_hour_avg: float = 0.0
    scheduled_vehicles_per_hour_avg: float = 0.0
    avg_actual_headway_min: float | None = None
    avg_scheduled_headway_min: float | None = None
    ewt_min: float | None = None
    headway_adherence_pct: float | None = None
    bunching_rate_pct: float | None = None
    gap_rate_pct: float | None = None


class StopDirectionCorridor(BaseModel):
    destination_label: str
    routes_cnt: int
    directions_cnt: int
    routes: list[str]
    modes: list[str]
    actual_vehicles_per_hour_peak: float
    scheduled_vehicles_per_hour_peak: float
    actual_vehicles_per_hour_avg: float
    combined_headway_min: float | None = None


class StopModeBreakdown(BaseModel):
    transport_mode: str
    routes_cnt: int
    directions_cnt: int
    actual_vehicles_per_hour_peak: float
    scheduled_vehicles_per_hour_peak: float
    actual_vehicles_per_hour_avg: float


class StopHourlyArrivalPoint(BaseModel):
    local_hour: int
    avg_arrivals_cnt: float
    total_arrivals_cnt: int
    observed_days_cnt: int
    awt_min: float | None = None
    swt_min: float | None = None
    ewt_min: float | None = None
    bunching_rate_pct: float | None = None


class NearbyPlatformInfo(BaseModel):
    stop_id: str
    stop_code: str | None = None
    stop_name: str
    stop_lat: float
    stop_lon: float
    distance_m: int
    is_same_name: bool
    modes: list[str]
    routes: list[str]
    actual_departures_per_hour_peak: float


class StopDetailResponse(BaseModel):
    city_id: str
    data_source: DataSourceMeta
    summary: StopSummary
    directions: list[StopRouteDirectionStat]
    corridors: list[StopDirectionCorridor]
    mode_breakdown: list[StopModeBreakdown]
    hourly_profile: list[StopHourlyArrivalPoint]
    nearby_platforms: list[NearbyPlatformInfo]
