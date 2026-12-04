"""Data passed into and out of a risk model.

Any model (the rule-based one now, a trained one later) takes `Features` and
returns a `RiskResult`. The API only depends on this interface.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class SoilComponent:
    """Cleaned soil inputs for one component of a soil map polygon."""

    cmp: int
    soil_id: str
    soil_name: str | None
    percent: float | None
    kind: str | None
    drainage: str | None
    watertbl: str | None
    wetland: bool
    permafrost: bool
    clay_pct: float | None
    sand_pct: float | None
    bd: float | None
    depth_class: int | None
    restr_type: str | None
    slope: str | None


@dataclass(frozen=True)
class StationUse:
    climate_id: str
    name: str | None
    distance_km: float
    weight: float
    value: float


@dataclass(frozen=True)
class WeatherFeature:
    name: str
    value: float | None
    stations: tuple[StationUse, ...] = ()
    period: str | None = None


@dataclass(frozen=True)
class Features:
    lat: float
    lon: float
    poly_id: int | None
    soil_components: tuple[SoilComponent, ...]
    weather: dict[str, WeatherFeature]
    climate_data_through: str | None = None


@dataclass(frozen=True)
class Factor:
    name: str
    group: str  # 'soil' or 'weather'
    value: float | str | None  # the input value in its own unit, or a code
    unit: str | None
    score: float  # 0 (low risk) to 1 (high risk)
    weight: float  # weight inside its group, after re-scaling
    contribution: float  # share of the final score
    note: str | None = None
    stations: tuple[StationUse, ...] = ()  # weather factors only


@dataclass
class RiskResult:
    score: float
    model_version: str
    soil_score: float | None
    weather_score: float | None
    factors: list[Factor]
    confidence: str  # 'low', 'medium', 'high'
    warnings: list[str] = field(default_factory=list)
    worst_component: dict | None = None


class RiskModel(Protocol):
    version: str

    def score(self, features: Features) -> RiskResult: ...


class NoDataError(ValueError):
    """Raised when there is neither soil nor weather data for a location."""
