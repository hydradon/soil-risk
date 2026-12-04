"""Rule-based risk model, version rules-v1 (docs/adr/0002, 0008, 0010).

The score is a relative index from 0 (lower risk) to 1 (higher risk).
It is not a probability of failure.
"""

from __future__ import annotations

from collections import Counter
from datetime import date

from soilrisk.scoring import codes
from soilrisk.scoring import config as cfg
from soilrisk.scoring.model import (
    Factor,
    Features,
    NoDataError,
    RiskResult,
    SoilComponent,
    WeatherFeature,
)

ALWAYS_WARNINGS = [
    "The score is a relative index for ranking places, not a probability of failure.",
    "Soil data comes from a 1:1,000,000 map. It describes the area, not the exact pole site.",
]


def ramp(x: float, low: float, high: float) -> float:
    """Map x to 0..1: `low` gives 0 and `high` gives 1. Works when low > high too."""
    if high == low:
        return 0.0
    t = (x - low) / (high - low)
    return min(1.0, max(0.0, t))


# --- Soil -------------------------------------------------------------------


def _texture_score(c: SoilComponent) -> float | None:
    terms = []
    if c.clay_pct is not None:
        terms.append(ramp(c.clay_pct, *cfg.CLAY_RANGE))
    if c.sand_pct is not None:
        terms.append(ramp(c.sand_pct, *cfg.SAND_RANGE))
    if c.bd is not None and c.kind == "M":
        terms.append(ramp(c.bd, *cfg.BULK_DENSITY_RANGE))
    return max(terms) if terms else None


def _depth_score(c: SoilComponent) -> float | None:
    frozen = c.restr_type == "CR" or c.permafrost
    if c.depth_class is None:
        if c.restr_type == "LI":
            # Bare bedrock: the depth table says "not applicable", which means
            # there is no soil above the rock. Treat it as the shallowest class.
            return cfg.BEDROCK_DEPTH_SCORE[1]
        return cfg.FROZEN_SCORE if frozen else None
    if c.restr_type == "LI":
        score = cfg.BEDROCK_DEPTH_SCORE.get(c.depth_class, 0.0)
    elif c.depth_class < 5:
        score = cfg.OTHER_SHALLOW_RESTRICTION_SCORE
    else:
        score = 0.0
    if frozen:
        score = max(score, cfg.FROZEN_SCORE)
    return score


def _organic_score(c: SoilComponent) -> float | None:
    if c.kind == "O" or c.wetland:
        return 1.0
    if c.kind == "M":
        return 0.0
    return None  # 'U' unclassified, or missing


def component_factor_scores(c: SoilComponent) -> dict[str, float | None]:
    """Score each soil factor for one component. None means no data."""
    return {
        "drainage": cfg.DRAINAGE_SCORE.get(c.drainage) if c.drainage else None,
        "water_table": cfg.WATER_TABLE_SCORE.get(c.watertbl) if c.watertbl else None,
        "organic": _organic_score(c),
        "texture": _texture_score(c),
        "depth": _depth_score(c),
        "slope": cfg.SLOPE_SCORE.get(c.slope) if c.slope else None,
    }


def _weighted(scores: dict[str, float | None], weights: dict[str, float]) -> float | None:
    available = {k: v for k, v in scores.items() if v is not None}
    total_w = sum(weights[k] for k in available)
    if total_w == 0:
        return None
    return sum(weights[k] * v for k, v in available.items()) / total_w


def _describe(name: str, comps: list[tuple[SoilComponent, float]]) -> str:
    """Short text such as '60% W, 40% P' for the components that have this factor."""
    labels: Counter[str] = Counter()
    for c, pct in comps:
        if name == "drainage":
            label = c.drainage
        elif name == "water_table":
            label = c.watertbl
        elif name == "organic":
            label = "organic or wetland" if (c.kind == "O" or c.wetland) else "mineral"
        elif name == "texture":
            parts = []
            if c.clay_pct is not None:
                parts.append(f"clay {c.clay_pct:.0f}%")
            if c.sand_pct is not None:
                parts.append(f"sand {c.sand_pct:.0f}%")
            label = ", ".join(parts) or "bulk density only"
        elif name == "depth" and c.depth_class is None and c.restr_type == "LI":
            label = "bare bedrock"
        elif name == "depth":
            depth = codes.DEPTH_CLASS.get(c.depth_class, "unknown depth")
            restriction = codes.RESTRICTION.get(c.restr_type or "", "no restriction")
            label = f"{restriction} at {depth}" if c.depth_class and c.depth_class < 5 else depth
            if c.permafrost:
                label += ", permafrost wetland"
        else:
            label = f"slope {c.slope} ({codes.SLOPE.get(c.slope or '', '?')})"
        labels[label] += pct
    return ", ".join(f"{pct:.0f}% {label}" for label, pct in labels.most_common())


def soil_summary(components: tuple[SoilComponent, ...]) -> dict:
    """Combine the components of one polygon.

    Each factor is the percent-weighted mean over the components that have it.
    The soil score is the weighted mean of these factors, re-scaled over the
    factors that have data. Non-soil components (kind N) are left out.
    """
    usable = [c for c in components if c.kind != "N" and c.percent]
    per_comp = [(c, component_factor_scores(c)) for c in usable]

    factors: dict[str, dict] = {}
    for name in cfg.SOIL_WEIGHTS:
        have = [(c, s[name], c.percent) for c, s in per_comp if s[name] is not None]
        pct = sum(p for _, _, p in have)
        if pct <= 0:
            continue
        value = sum(v * p for _, v, p in have) / pct
        factors[name] = {
            "score": value,
            "coverage_pct": pct,
            "description": _describe(name, [(c, p) for c, _, p in have]),
        }

    mapped = sum(c.percent for c, s in per_comp if any(v is not None for v in s.values()))
    unmapped = max(0.0, 100.0 - mapped)

    worst = None
    for c, s in per_comp:
        comp_score = _weighted(s, cfg.SOIL_WEIGHTS)
        if comp_score is not None and (worst is None or comp_score > worst["score"]):
            worst = {
                "soil_name": c.soil_name,
                "soil_id": c.soil_id,
                "percent": c.percent,
                "score": round(comp_score, 3),
            }

    score = _weighted({k: v["score"] for k, v in factors.items()}, cfg.SOIL_WEIGHTS)
    return {"score": score, "factors": factors, "unmapped_pct": unmapped, "worst": worst}


# --- Weather ----------------------------------------------------------------


def weather_summary(weather: dict[str, WeatherFeature]) -> dict:
    factors = {}
    for name, (low, high) in cfg.WEATHER_RANGES.items():
        feature = weather.get(name)
        if feature is None or feature.value is None:
            continue
        factors[name] = {"score": ramp(feature.value, low, high), "feature": feature}
    score = _weighted({k: v["score"] for k, v in factors.items()}, cfg.WEATHER_WEIGHTS)
    return {"score": score, "factors": factors}


# --- Model ------------------------------------------------------------------


def _station_note(feature: WeatherFeature) -> str:
    n = len(feature.stations)
    text = f"distance-weighted average of {n} station{'s' if n != 1 else ''}"
    if feature.period:
        text += f"; period {feature.period}"
    return text


class RuleBasedModel:
    version = cfg.VERSION

    def __init__(self, station_warn_km: float = 50.0, today: date | None = None):
        self.station_warn_km = station_warn_km
        self.today = today

    def score(self, features: Features) -> RiskResult:
        soil = soil_summary(features.soil_components)
        weather = weather_summary(features.weather)
        s, w = soil["score"], weather["score"]
        if s is None and w is None:
            raise NoDataError("no soil data and no weather data for this location")

        # Final score and how it splits between soil and weather.
        if s is not None and w is not None:
            score = cfg.SOIL_COEF * s + cfg.WEATHER_COEF * w + cfg.INTERACTION_COEF * s * w
            soil_part = s * (cfg.SOIL_COEF + cfg.INTERACTION_COEF * w / 2)
            weather_part = w * (cfg.WEATHER_COEF + cfg.INTERACTION_COEF * s / 2)
        else:
            # One part is missing. Use the same formula with the missing part set
            # equal to the known part, so the score stays on the same scale as
            # places with both parts (docs/adr/0010). All of it is credited to
            # the known part.
            x = s if s is not None else w
            score = (cfg.SOIL_COEF + cfg.WEATHER_COEF) * x + cfg.INTERACTION_COEF * x * x
            soil_part, weather_part = (score, 0.0) if s is not None else (0.0, score)
        score = min(1.0, max(0.0, score))

        factors = self._soil_factors(soil, soil_part) + self._weather_factors(
            weather, weather_part
        )
        warnings, downgrade = self._warnings(features, soil, weather)
        confidence = "high" if downgrade == 0 else "medium" if downgrade <= 2 else "low"
        return RiskResult(
            score=round(score, 3),
            model_version=self.version,
            soil_score=None if s is None else round(s, 3),
            weather_score=None if w is None else round(w, 3),
            factors=factors,
            confidence=confidence,
            warnings=warnings,
            worst_component=soil["worst"],
        )

    @staticmethod
    def _split(items: dict[str, float], weights: dict[str, float], part: float) -> dict:
        """Share `part` of the score between factors by weight times score."""
        total_w = sum(weights[k] for k in items)
        weighted = {k: weights[k] * v for k, v in items.items()}
        total = sum(weighted.values())
        return {
            k: (
                weights[k] / total_w if total_w else 0.0,
                part * weighted[k] / total if total else 0.0,
            )
            for k in items
        }

    def _soil_factors(self, soil: dict, part: float) -> list[Factor]:
        items = {k: v["score"] for k, v in soil["factors"].items()}
        shares = self._split(items, cfg.SOIL_WEIGHTS, part)
        out = []
        for name, info in soil["factors"].items():
            weight, contribution = shares[name]
            out.append(
                Factor(
                    name=name,
                    group="soil",
                    value=info["description"],
                    unit=None,
                    score=round(info["score"], 3),
                    weight=round(weight, 3),
                    contribution=round(contribution, 3),
                    note=f"based on {info['coverage_pct']:.0f}% of the soil map area",
                )
            )
        return out

    def _weather_factors(self, weather: dict, part: float) -> list[Factor]:
        items = {k: v["score"] for k, v in weather["factors"].items()}
        shares = self._split(items, cfg.WEATHER_WEIGHTS, part)
        out = []
        for name, info in weather["factors"].items():
            weight, contribution = shares[name]
            feature: WeatherFeature = info["feature"]
            out.append(
                Factor(
                    name=name,
                    group="weather",
                    value=round(feature.value, 2),
                    unit=cfg.WEATHER_UNITS[name],
                    score=round(info["score"], 3),
                    weight=round(weight, 3),
                    contribution=round(contribution, 3),
                    note=_station_note(feature),
                    stations=feature.stations,
                )
            )
        return out

    def _warnings(self, features: Features, soil: dict, weather: dict) -> tuple[list[str], int]:
        warnings = list(ALWAYS_WARNINGS)
        downgrade = 0
        if soil["score"] is None:
            warnings.append(
                "No soil data for this location (for example mountain parkland, a lake or "
                "rock). The score uses weather only."
            )
            downgrade += 2
        elif soil["unmapped_pct"] > cfg.UNMAPPED_WARN_PCT:
            warnings.append(
                f"{soil['unmapped_pct']:.0f}% of this soil map area has no usable soil data."
            )
            downgrade += 1

        if weather["score"] is None:
            warnings.append("No weather station is close enough. The score uses soil only.")
            downgrade += 2
        else:
            missing = [k for k in cfg.WEATHER_WEIGHTS if k not in weather["factors"]]
            if missing:
                warnings.append(
                    "No nearby station data for: " + ", ".join(missing) + ". These are left out."
                )
                downgrade += 1
            far = []
            for name, info in weather["factors"].items():
                stations = info["feature"].stations
                if stations and min(s.distance_km for s in stations) > self.station_warn_km:
                    nearest = min(stations, key=lambda s: s.distance_km)
                    far.append(f"{name} ({nearest.distance_km:.0f} km)")
            if far:
                warnings.append("Nearest station is far away for: " + ", ".join(far) + ".")
                downgrade += 1

        if features.climate_data_through:
            today = self.today or date.today()
            age = (today - date.fromisoformat(features.climate_data_through)).days
            if age > cfg.STALE_DAYS:
                warnings.append(
                    f"Recent weather data ends on {features.climate_data_through} "
                    f"({age} days ago). Run an ingest to refresh it."
                )
                downgrade += 1
        return warnings, downgrade
