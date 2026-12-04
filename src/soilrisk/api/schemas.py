"""Response models. They also produce the documentation at /docs."""

from __future__ import annotations

from pydantic import BaseModel, Field


class StationUse(BaseModel):
    climate_id: str
    name: str | None
    distance_km: float
    weight: float = Field(description="Share of this station in the average (0-1)")
    value: float


class Factor(BaseModel):
    name: str
    group: str = Field(description="'soil' or 'weather'")
    value: float | str | None = Field(description="Input value in its unit, or a summary")
    unit: str | None
    score: float = Field(description="0 = lower risk, 1 = higher risk")
    weight: float = Field(description="Weight inside its group, after re-scaling")
    contribution: float = Field(description="Part of the final score from this factor")
    note: str | None = None
    stations: list[StationUse] = []


class Place(BaseModel):
    name: str
    province: str | None


class Location(BaseModel):
    lat: float
    lon: float
    resolved_from: str = Field(
        description="'coordinates', 'gazetteer', 'geocoder' or 'geocoder_cache'")
    place: Place | None
    soil_polygon_id: int
    soil_data_available: bool


class SubScores(BaseModel):
    soil: float | None
    weather: float | None


class SourceRef(BaseModel):
    id: str
    name: str
    licence: str
    attribution: str


class Freshness(BaseModel):
    soil_version: str
    climate_data_through: str | None
    last_ingest: dict[str, str | None]


class WorstComponent(BaseModel):
    soil_name: str | None
    soil_id: str
    percent: float | None
    score: float


class RiskResponse(BaseModel):
    score: float = Field(description="Relative risk index, 0 (lower) to 1 (higher). "
                                     "Not a probability.")
    model_version: str
    sub_scores: SubScores
    confidence: str = Field(description="'low', 'medium' or 'high': how complete the "
                                        "input data is, not how accurate the score is")
    warnings: list[str]
    location: Location
    factors: list[Factor]
    worst_soil_component: WorstComponent | None
    sources: list[SourceRef]
    freshness: Freshness


class ErrorBody(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorBody


class Health(BaseModel):
    status: str
    reason: str | None
    database: str
    soil_polygons: int
    weather_features: list[str]
    geocoder_enabled: bool
    model_version: str
    last_successful_ingest: dict[str, str | None]


class SourceInfo(BaseModel):
    id: str
    name: str
    url: str
    version: str
    licence: str
    attribution: str
    last_checked: str | None
    last_check_result: str | None
    last_loaded: str | None
    rows_last_loaded: int | None
