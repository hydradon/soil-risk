"""HTTP API: GET /risk, GET /health, GET /sources."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from soilrisk import __version__
from soilrisk.api.schemas import ErrorResponse, Health, RiskResponse, SourceInfo
from soilrisk.config import load_settings
from soilrisk.service import LocationError, RiskService

ERRORS = {
    400: {"model": ErrorResponse, "description": "Wrong combination of parameters"},
    404: {"model": ErrorResponse, "description": "City not found"},
    422: {"model": ErrorResponse, "description": "Invalid value, or outside the covered area"},
    502: {"model": ErrorResponse, "description": "Online geocoder failed (only when turned on)"},
    503: {"model": ErrorResponse, "description": "Data not loaded yet"},
}


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def create_app(service: RiskService | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.service = service or RiskService.from_settings(load_settings())
        yield

    app = FastAPI(
        title="Soil-risk API",
        version=__version__,
        description=(
            "Relative risk index (0 to 1) for an electric pole falling over, from AAFC soil "
            "data and ECCC climate data. The score is for ranking places. It is not a "
            "probability. This version covers Alberta."
        ),
        lifespan=lifespan,
    )

    @app.exception_handler(LocationError)
    async def location_error(_: Request, exc: LocationError):
        return _error(exc.status, exc.code, str(exc))

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        parts = [f"{'.'.join(str(x) for x in e['loc'][1:])}: {e['msg']}" for e in exc.errors()]
        return _error(422, "INVALID_PARAMETER", "; ".join(parts))

    @app.get("/health", response_model=Health)
    def health(request: Request):
        return request.app.state.service.health()

    @app.get("/sources", response_model=list[SourceInfo])
    def sources(request: Request):
        return request.app.state.service.sources()

    @app.get("/risk", response_model=RiskResponse, responses=ERRORS)
    def risk(
        request: Request,
        lat: float | None = Query(None, description="Latitude, decimal degrees"),
        lon: float | None = Query(None, description="Longitude, decimal degrees (negative)"),
        city: str | None = Query(None, min_length=1, max_length=100, description="City name"),
        province: str | None = Query(None, description="Province code or name, e.g. AB"),
    ):
        svc: RiskService = request.app.state.service
        has_point = lat is not None or lon is not None
        if has_point and city is not None:
            return _error(400, "BAD_REQUEST", "Give either lat and lon, or city. Not both.")
        if not has_point and city is None:
            return _error(400, "BAD_REQUEST", "Give lat and lon, or city.")
        if has_point:
            if lat is None or lon is None:
                return _error(400, "BAD_REQUEST", "Both lat and lon are needed.")
            if province is not None:
                return _error(400, "BAD_REQUEST", "'province' is only used with 'city'.")
            return svc.risk_for_point(lat, lon)
        return svc.risk_for_city(city, province)

    return app


app = create_app()
