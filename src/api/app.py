"""FastAPI serving application for TransitPulse Analytics API & Web SPA."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from src.api.repository import (
    AnalyticsRepository,
    RepositoryUnavailableError,
    create_repository,
)
from src.api.schemas import (
    BottlenecksResponse,
    CityInfo,
    HealthResponse,
    LocationScoreResponse,
    OperatorsResponse,
    OverviewResponse,
    PipelineHealthResponse,
    RouteDetailResponse,
    RoutesListResponse,
    StopDetailResponse,
    StopsListResponse,
)
from src.config import BASE_DIR

FRONTEND_DIST_DIR = BASE_DIR / "web" / "dist"
ModeQuery = Annotated[Literal["bus", "tram", "trolley", "metro", "rail", "ferry"] | None, Query()]


@lru_cache(maxsize=1)
def get_repository() -> AnalyticsRepository:
    """Ленивая инициализация Trino-репозитория (переопределяется в тестах через dependency_overrides)."""
    return create_repository()


RepoDep = Annotated[AnalyticsRepository, Depends(get_repository)]


def create_app(repo: AnalyticsRepository | None = None) -> FastAPI:
    """Фабрика FastAPI-приложения с чистой DI-подстановкой репозитория."""
    app = FastAPI(
        title="TransitPulse Analytics API",
        description=(
            "Multi-city public transit reliability, stop arrival & direction statistics, "
            "corridor bottleneck, gross-contract SLA, and spatial `/location-score` API "
            "over live Apache Iceberg + Trino Gold DWH."
        ),
        version="2.2.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )

    cors_origins = os.environ.get(
        "CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000",
    ).split(",")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in cors_origins if o.strip()],
        allow_methods=["GET"],
        allow_headers=["*"],
    )

    if repo is not None:
        app.dependency_overrides[get_repository] = lambda: repo

    @app.exception_handler(RepositoryUnavailableError)
    def handle_repo_unavailable(_request: Request, exc: RepositoryUnavailableError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    @app.get("/api/v1/health", response_model=HealthResponse, tags=["System"])
    def health(active_repo: RepoDep):
        cities = [c["city_id"] for c in active_repo.list_cities()]
        return {"status": "ok", "data_source": active_repo.data_source_meta, "cities": cities}

    @app.get("/api/v1/cities", response_model=list[CityInfo], tags=["Cities"])
    def list_cities(active_repo: RepoDep):
        return active_repo.list_cities()

    @app.get("/api/v1/overview", response_model=OverviewResponse, tags=["Analytics"])
    def overview(
        active_repo: RepoDep,
        city_id: str = Query("spb", description="Идентификатор города (spb, tampere)"),
        mode: ModeQuery = None,
        day_type: Literal["weekday", "weekend"] | None = Query(None),
    ):
        try:
            return active_repo.get_overview(city_id=city_id, mode=mode, day_type=day_type)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/v1/routes", response_model=RoutesListResponse, tags=["Routes"])
    def routes(
        active_repo: RepoDep,
        city_id: str = Query("spb"),
        mode: ModeQuery = None,
        grade: Literal["A", "B", "C", "D", "F"] | None = Query(None),
        operator: str | None = Query(None, max_length=120),
        search: str | None = Query(None, max_length=80),
        direction_id: int | None = Query(None, ge=0, le=1),
        include_unobserved: bool = Query(False, description="Включать маршруты GTFS без накопленных интервалов"),
        sort_by: Literal[
            "reliability_score",
            "ewt_min",
            "headway_adherence_pct",
            "bunching_rate_pct",
            "gap_rate_pct",
            "commercial_speed_kmh",
            "completed_trips_cnt",
            "avg_actual_headway_min",
            "route_short_name",
        ] = Query("reliability_score"),
        sort_dir: Literal["asc", "desc"] = Query("asc"),
        limit: int = Query(300, ge=1, le=2000),
        offset: int = Query(0, ge=0),
    ):
        try:
            return active_repo.list_routes(
                city_id=city_id,
                mode=mode,
                grade=grade,
                operator=operator,
                search=search,
                direction_id=direction_id,
                include_unobserved=include_unobserved,
                sort_by=sort_by,
                sort_dir=sort_dir,
                limit=limit,
                offset=offset,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/v1/routes/{route_id}", response_model=RouteDetailResponse, tags=["Routes"])
    def route_detail(
        route_id: str,
        active_repo: RepoDep,
        city_id: str = Query("spb"),
        direction_id: int | None = Query(None, ge=0, le=1),
    ):
        try:
            return active_repo.get_route_detail(city_id=city_id, route_id=route_id, direction_id=direction_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/v1/stops", response_model=StopsListResponse, tags=["Stops"])
    def stops(
        active_repo: RepoDep,
        city_id: str = Query("spb"),
        mode: ModeQuery = None,
        search: str | None = Query(None, max_length=80),
        include_unobserved: bool = Query(False, description="Включать остановки GTFS без накопленных GPS-интервалов"),
        sort_by: Literal[
            "actual_departures_per_hour_peak",
            "actual_departures_per_hour_day",
            "actual_departures_per_hour_avg",
            "routes_cnt",
            "directions_cnt",
            "stop_ewt_min",
            "stop_adherence_pct",
            "valid_headways_cnt",
            "stop_name",
        ] = Query("actual_departures_per_hour_peak"),
        sort_dir: Literal["asc", "desc"] = Query("desc"),
        limit: int = Query(200, ge=1, le=2000),
        offset: int = Query(0, ge=0),
    ):
        try:
            return active_repo.list_stops(
                city_id=city_id,
                mode=mode,
                search=search,
                include_unobserved=include_unobserved,
                sort_by=sort_by,
                sort_dir=sort_dir,
                limit=limit,
                offset=offset,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/v1/stops/{stop_id}", response_model=StopDetailResponse, tags=["Stops"])
    def stop_detail(
        stop_id: str,
        active_repo: RepoDep,
        city_id: str = Query("spb"),
    ):
        try:
            return active_repo.get_stop_detail(city_id=city_id, stop_id=stop_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/v1/bottlenecks", response_model=BottlenecksResponse, tags=["Corridors"])
    def bottlenecks(
        active_repo: RepoDep,
        city_id: str = Query("spb"),
        mode: ModeQuery = None,
        bottleneck_class: Literal["chronic_bottleneck", "erratic_congestion", "moderate_slowdown", "free_flow"] | None = Query(None),
        min_trips: int = Query(5, ge=1, le=500),
        search: str | None = Query(None, max_length=80),
        sort_by: Literal[
            "severity_score",
            "median_speed_kmh",
            "travel_time_index",
            "buffer_time_index",
            "delay_sec_per_trip",
            "trips_cnt",
        ] = Query("severity_score"),
        sort_dir: Literal["asc", "desc"] = Query("desc"),
        limit: int = Query(120, ge=1, le=500),
    ):
        try:
            return active_repo.list_bottlenecks(
                city_id=city_id,
                mode=mode,
                bottleneck_class=bottleneck_class,
                min_trips=min_trips,
                search=search,
                sort_by=sort_by,
                sort_dir=sort_dir,
                limit=limit,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/v1/location-score", response_model=LocationScoreResponse, tags=["Spatial"])
    def location_score(
        active_repo: RepoDep,
        city_id: str = Query("spb"),
        lat: float = Query(..., ge=-90.0, le=90.0),
        lon: float = Query(..., ge=-180.0, le=180.0),
        radius_m: int = Query(500, ge=150, le=1500),
    ):
        try:
            return active_repo.get_location_score(city_id=city_id, lat=lat, lon=lon, radius_m=radius_m)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/v1/operators", response_model=OperatorsResponse, tags=["SLA"])
    def operators(
        active_repo: RepoDep,
        city_id: str = Query("spb"),
        sla_target_pct: float = Query(85.0, ge=60.0, le=99.0),
        mode: ModeQuery = None,
    ):
        try:
            return active_repo.list_operators(city_id=city_id, sla_target_pct=sla_target_pct, mode=mode)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/v1/pipeline-health", response_model=PipelineHealthResponse, tags=["System"])
    def pipeline_health(active_repo: RepoDep):
        return active_repo.get_pipeline_health()

    # Production static serving of pre-built React SPA (web/dist)
    assets_dir = FRONTEND_DIST_DIR / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found")
        index_html = FRONTEND_DIST_DIR / "index.html"
        if index_html.is_file():
            candidate = (FRONTEND_DIST_DIR / full_path).resolve()
            if full_path and candidate.is_file() and candidate.is_relative_to(FRONTEND_DIST_DIR.resolve()):
                return FileResponse(candidate)
            return FileResponse(index_html)
        return JSONResponse(
            {
                "service": "TransitPulse Analytics API",
                "docs": "/api/docs",
                "hint": "Frontend bundle not built yet. Run `cd web && npm install && npm run build` or `npm run dev`.",
            }
        )

    return app


app = create_app()
