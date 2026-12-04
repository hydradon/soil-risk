"""Weights and ranges for the rule-based score (version rules-v1).

All numbers here are first guesses. They have not been tested against real
pole failures, because no failure records are available yet (docs/adr/0002).
"""

from __future__ import annotations

VERSION = "rules-v1"

# --- Soil -------------------------------------------------------------------

SOIL_WEIGHTS = {
    "drainage": 0.20,
    "water_table": 0.10,
    "organic": 0.20,
    "texture": 0.20,
    "depth": 0.15,
    "slope": 0.15,
}

DRAINAGE_SCORE = {"VR": 0.0, "R": 0.1, "W": 0.2, "MW": 0.4, "I": 0.6, "P": 0.8, "VP": 1.0}

WATER_TABLE_SCORE = {"NO": 0.0, "YG": 0.7, "YN": 0.7, "YU": 0.7, "YB": 1.0}

SLOPE_SCORE = {"A": 0.0, "B": 0.2, "C": 0.4, "D": 0.6, "E": 0.8, "F": 1.0}

# Depth to bedrock (restriction type LI), by depth class 1 to 5.
BEDROCK_DEPTH_SCORE = {1: 0.8, 2: 0.6, 3: 0.35, 4: 0.15, 5: 0.0}
# Frozen layer or permafrost wetland: at least this score.
FROZEN_SCORE = 0.6
# A shallow restriction that is not bedrock or frozen (for example compact till).
OTHER_SHALLOW_RESTRICTION_SCORE = 0.1

# Texture terms. (low, high): at `low` the term is 0, at `high` it is 1.
CLAY_RANGE = (25.0, 60.0)  # % clay: clay soils swell, shrink and heave
SAND_RANGE = (70.0, 95.0)  # % sand: loose sand gives little side support
BULK_DENSITY_RANGE = (1.3, 0.9)  # g/cm3: low density means weak soil

# --- Weather ----------------------------------------------------------------

WEATHER_WEIGHTS = {
    "gust_annual_max": 0.25,
    "gust_days_70": 0.15,
    "freezing_rain_days": 0.20,
    "wet7_p99": 0.10,
    "recent14_percentile": 0.10,
    "freeze_thaw_days": 0.10,
    "snow_depth_max": 0.10,
}

# Ranges were set so that Alberta stations spread across 0-1 instead of all
# sitting at one end. Checked against the loaded data on 2026-12-04
# (Alberta median in brackets).
WEATHER_RANGES = {
    "gust_annual_max": (60.0, 130.0),  # km/h, mean of the yearly highest gust [87]
    "gust_days_70": (0.0, 40.0),  # days per year with a gust of 70 km/h or more [5.5]
    "freezing_rain_days": (0.0, 10.0),  # days per year, 1981-2010 normals [0.6]
    "wet7_p99": (30.0, 90.0),  # mm, 99th percentile of 7-day precipitation [54]
    "recent14_percentile": (0.5, 1.0),  # last 14 days of rain vs the station's own history
    "freeze_thaw_days": (60.0, 200.0),  # days per year crossing 0 deg C [110]
    "snow_depth_max": (10.0, 80.0),  # cm, mean of the yearly deepest snow on the ground [33]
}

WEATHER_UNITS = {
    "gust_annual_max": "km/h",
    "gust_days_70": "days/year",
    "freezing_rain_days": "days/year",
    "wet7_p99": "mm",
    "recent14_percentile": "percentile",
    "freeze_thaw_days": "days/year",
    "snow_depth_max": "cm",
}

# --- Combining --------------------------------------------------------------

SOIL_COEF = 0.35
WEATHER_COEF = 0.35
INTERACTION_COEF = 0.30

# --- Confidence -------------------------------------------------------------

UNMAPPED_WARN_PCT = 30.0
STALE_DAYS = 30


def as_dict() -> dict:
    return {
        "version": VERSION,
        "soil_weights": SOIL_WEIGHTS,
        "weather_weights": WEATHER_WEIGHTS,
        "weather_ranges": WEATHER_RANGES,
        "combine": {"soil": SOIL_COEF, "weather": WEATHER_COEF, "interaction": INTERACTION_COEF},
    }
