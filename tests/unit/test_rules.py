import random
from dataclasses import replace
from datetime import date

import pytest

from soilrisk.scoring import config as cfg
from soilrisk.scoring.model import Features, NoDataError, SoilComponent, StationUse, WeatherFeature
from soilrisk.scoring.rules import RuleBasedModel, component_factor_scores, ramp, soil_summary

TODAY = date(2026, 12, 4)


def comp(**kw) -> SoilComponent:
    base = {"cmp": 1, "soil_id": "X", "soil_name": "X", "percent": 100.0, "kind": "M",
            "drainage": "W", "watertbl": "NO", "wetland": False, "permafrost": False,
            "clay_pct": 30.0, "sand_pct": 40.0, "bd": 1.4, "depth_class": 5,
            "restr_type": None, "slope": "A"}
    base.update(kw)
    return SoilComponent(**base)


def weather(**values) -> dict[str, WeatherFeature]:
    station = (StationUse("1", "S", 10.0, 1.0, 0.0),)
    return {k: WeatherFeature(k, v, station, "2016-2025") for k, v in values.items()}


DEFAULT_WEATHER = {"gust_annual_max": 90, "gust_days_70": 4, "freezing_rain_days": 6,
                   "wet7_p99": 40, "recent14_percentile": 0.6, "freeze_thaw_days": 60,
                   "snow_depth_max": 30}
DEFAULT_COMPONENTS = (comp(),)


def features(components=DEFAULT_COMPONENTS, w=None) -> Features:
    return Features(lat=53.5, lon=-113.5, poly_id=1, soil_components=tuple(components),
                    weather=weather(**(DEFAULT_WEATHER if w is None else w)),
                    climate_data_through="2026-12-01")


def model():
    return RuleBasedModel(station_warn_km=50, today=TODAY)


def test_ramp_both_directions():
    assert ramp(0, 0, 10) == 0 and ramp(10, 0, 10) == 1 and ramp(5, 0, 10) == 0.5
    assert ramp(-5, 0, 10) == 0 and ramp(50, 0, 10) == 1
    assert ramp(0.9, 1.3, 0.9) == 1 and ramp(1.3, 1.3, 0.9) == 0


def test_score_is_always_between_0_and_1():
    rng = random.Random(1)
    for _ in range(300):
        c = comp(
            drainage=rng.choice([None, *cfg.DRAINAGE_SCORE]),
            watertbl=rng.choice([None, *cfg.WATER_TABLE_SCORE]),
            kind=rng.choice(["M", "O", "U", None]),
            wetland=rng.random() < 0.2,
            clay_pct=rng.choice([None, rng.uniform(0, 100)]),
            sand_pct=rng.choice([None, rng.uniform(0, 100)]),
            bd=rng.choice([None, rng.uniform(0.1, 2.0)]),
            depth_class=rng.choice([None, 1, 2, 3, 4, 5]),
            restr_type=rng.choice([None, "LI", "CR", "CT"]),
            slope=rng.choice([None, *cfg.SLOPE_SCORE]),
        )
        w = {k: rng.uniform(-50, 300) for k in DEFAULT_WEATHER if rng.random() < 0.8}
        try:
            r = model().score(features([c], w))
        except NoDataError:
            continue
        assert 0.0 <= r.score <= 1.0


@pytest.mark.parametrize("field,values", [
    ("drainage", ["VR", "R", "W", "MW", "I", "P", "VP"]),
    ("slope", ["A", "B", "C", "D", "E", "F"]),
    ("clay_pct", [10.0, 25.0, 40.0, 60.0, 80.0]),
])
def test_worse_soil_never_lowers_the_score(field, values):
    scores = [model().score(features([comp(**{field: v})])).score for v in values]
    assert scores == sorted(scores)


def test_stronger_gusts_never_lower_the_score():
    scores = []
    for gust in [50, 70, 90, 110, 130, 150]:
        w = dict(DEFAULT_WEATHER, gust_annual_max=gust)
        scores.append(model().score(features(w=w)).score)
    assert scores == sorted(scores)


def test_missing_soil_values_are_skipped_not_counted_as_good():
    full = component_factor_scores(comp(drainage="VP"))
    assert full["drainage"] == 1.0
    partial = soil_summary((comp(drainage="VP", watertbl=None, clay_pct=None, sand_pct=None,
                                 bd=None),))
    assert "water_table" not in partial["factors"]
    assert "texture" not in partial["factors"]
    # Re-scaled over what exists: with drainage VP and other factors low, the score
    # is not pulled down by the missing factors.
    known = soil_summary((comp(drainage="VP"),))
    assert partial["score"] >= known["score"]


def test_unknown_codes_are_treated_as_missing():
    scores = component_factor_scores(comp(drainage="XX", slope="Z", kind="U"))
    assert scores["drainage"] is None and scores["slope"] is None and scores["organic"] is None


def test_non_soil_components_are_left_out_and_reported_as_unmapped():
    s = soil_summary((comp(percent=70), comp(cmp=2, percent=30, kind="N")))
    assert s["unmapped_pct"] == pytest.approx(30)


def test_polygon_with_no_soil_uses_weather_only_and_warns():
    r = model().score(features(components=()))
    assert r.soil_score is None
    w = r.weather_score
    # Same scale as a place where soil equals weather (docs/adr/0010).
    assert r.score == pytest.approx(0.70 * w + 0.30 * w * w, abs=0.002)
    assert any("No soil data" in w for w in r.warnings)
    assert r.confidence in ("medium", "low")


def test_missing_part_does_not_rank_above_a_place_with_both():
    soil_only = model().score(features([comp(drainage="P", slope="C")], w={}))
    s = soil_only.soil_score
    both = model().score(features([comp(drainage="P", slope="C")], w={
        "gust_annual_max": 60 + 70 * (s + 0.1)}))  # weather a bit worse than the soil
    assert both.weather_score > s
    assert both.score > soil_only.score


def test_no_data_at_all_raises():
    with pytest.raises(NoDataError):
        model().score(features(components=(), w={}))


def test_interaction_raises_score_when_both_are_high():
    soft = [comp(drainage="VP", watertbl="YB", kind="O", slope="E")]
    calm = dict(DEFAULT_WEATHER, gust_annual_max=50, gust_days_70=0, freezing_rain_days=0)
    windy = dict(DEFAULT_WEATHER, gust_annual_max=130, gust_days_70=10, freezing_rain_days=15)
    r_calm = model().score(features(soft, calm))
    r_windy = model().score(features(soft, windy))
    expected = (cfg.SOIL_COEF * r_windy.soil_score + cfg.WEATHER_COEF * r_windy.weather_score
                + cfg.INTERACTION_COEF * r_windy.soil_score * r_windy.weather_score)
    assert r_windy.score == pytest.approx(expected, abs=0.002)
    assert r_windy.score > r_calm.score


def test_contributions_add_up_to_the_score():
    r = model().score(features([comp(drainage="P", slope="C")]))
    assert sum(f.contribution for f in r.factors) == pytest.approx(r.score, abs=0.01)


def test_far_station_and_old_data_lower_confidence():
    far = (StationUse("1", "FAR", 120.0, 1.0, 0.0),)
    w = {k: WeatherFeature(k, v, far) for k, v in DEFAULT_WEATHER.items()}
    f = replace(features(), weather=w, climate_data_through="2026-09-01")
    r = model().score(f)
    assert any("far away" in x for x in r.warnings)
    assert any("days ago" in x for x in r.warnings)
    assert r.confidence == "medium"


def test_permafrost_and_bedrock_raise_depth_score():
    assert component_factor_scores(comp(depth_class=1, restr_type="LI"))["depth"] == 0.8
    assert component_factor_scores(comp(depth_class=5, permafrost=True))["depth"] == 0.6
    assert component_factor_scores(comp(depth_class=2, restr_type="CT"))["depth"] == 0.1
    assert component_factor_scores(comp(depth_class=None))["depth"] is None
    # Bare bedrock: depth "not applicable" with a bedrock restriction.
    assert component_factor_scores(comp(kind="U", depth_class=None,
                                        restr_type="LI"))["depth"] == 0.8
