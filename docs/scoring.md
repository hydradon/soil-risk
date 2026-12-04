# How the rule-based score works

This page explains how `rules-v1` turns soil and weather data into a score from 0 to 1. The decisions behind it are in ADR [0002](adr/0002-score-calculation.md), [0010](adr/0010-combining-soil-and-weather.md), [0012](adr/0012-weather-ranges.md) and [0013](adr/0013-score-direction-and-reading.md).

## Short answer

A lower score means lower risk. A score closer to 1 means higher risk. Every input is set up so that "worse for a pole" gives a higher number.

The score is for ranking places. It is not a probability. A score of 0.25 does not mean a 25% chance of failure. It means "riskier than a place with 0.15, based on soil and weather". A score of 0 does not mean "safe". It means the soil and weather inputs are all at the low end.

## The four steps

### Step 1: Turn each input into a number from 0 to 1

Each input gets a factor score. 0 means lowest risk. 1 means highest risk. All numbers below are in `src/soilrisk/scoring/config.py`.

**Soil factors**

| Factor | How it is scored | Why it matters for a pole |
|---|---|---|
| Drainage | Very rapid = 0, rapid = 0.1, well drained = 0.2, moderately well = 0.4, imperfect = 0.6, poor = 0.8, very poor = 1.0 | Wet soil holds a pole less firmly |
| Water table | None within 100 cm = 0. Present part of the year = 0.7. All year = 1.0 | Wet soil near the surface is weaker |
| Organic soil | Peat, bog, fen, swamp or marsh = 1. Mineral soil = 0 | Peat gives very little support |
| Texture | The highest of three parts: clay (0 at 25%, 1 at 60%), loose sand (0 at 70%, 1 at 95%), and low soil density (0 at 1.3 g/cm³, 1 at 0.9 g/cm³) | Clay swells and shrinks; loose sand gives weak side support |
| Depth | Bedrock under 25 cm = 0.8, 25–49 cm = 0.6, 50–74 cm = 0.35, 75–99 cm = 0.15, 100 cm or more = 0. Bare bedrock = 0.8. Frozen ground = at least 0.6. Another shallow hard layer = 0.1 | Shallow rock limits how deep the pole can go; frost can push it up |
| Slope | Class A (0–3%) = 0, B = 0.2, C = 0.4, D = 0.6, E = 0.8, F (over 60%) = 1.0 | Slopes can move and erode |

**Weather factors**

Each value is placed on a fixed range. Below the low end gives 0, above the high end gives 1, and values in between fall on a straight line. The ranges were set so that Alberta stations spread across 0 to 1 (ADR 0012).

| Factor | 0 at | 1 at | Why it matters |
|---|---|---|---|
| Yearly highest gust (average over the years) | 60 km/h | 130 km/h | Wind pushes on the pole and wires |
| Days per year with a gust of 70 km/h or more | 0 | 40 | How often strong wind happens |
| Days per year with freezing rain (1981–2010 averages) | 0 | 10 | Ice adds weight to the wires |
| Heavy 7-day rain (99th percentile) | 30 mm | 90 mm | Soaked soil holds poorly |
| Rain in the last 14 days, compared with the same time of year | median | wettest | The soil is wet right now |
| Days per year that cross 0 °C (freeze and thaw) | 60 | 200 | Frost moves the soil around the pole |
| Deepest snow on the ground per year (average) | 10 cm | 80 cm | Snow load and spring melt |

### Step 2: Soil sub-score

A soil map polygon usually holds several soil types, each with a percent share of the area. Each soil factor is averaged across the soil types by their share. Then the six factors are combined with these weights:

| Drainage | Water table | Organic soil | Texture | Depth | Slope |
|---|---|---|---|---|---|
| 20% | 10% | 20% | 20% | 15% | 15% |

If a factor has no data, it is left out and the other weights are scaled up so they still add to 100%. Missing data is never counted as "good" (ADR 0008).

### Step 3: Weather sub-score

For each weather factor, the value comes from the 3 nearest stations within 150 km that have it. Closer stations count more (weight 1 / distance²). Then the seven factors are combined with these weights:

| Highest gust | Strong-gust days | Freezing rain | Heavy 7-day rain | Recent rain | Freeze-thaw | Snow |
|---|---|---|---|---|---|---|
| 25% | 15% | 20% | 10% | 10% | 10% | 10% |

### Step 4: Combine soil and weather

```
score = 0.35 × soil + 0.35 × weather + 0.30 × soil × weather
```

The last part, soil × weather, is only large when both are high. A pole in soft ground is most at risk when strong wind or ice also hits it. Weak soil with calm weather, or firm soil with strong wind, gives at most 0.35.

If soil or weather is missing, the missing part is set equal to the known part. This keeps the score on the same scale. The response then has a warning and lower confidence.

## Example: Pincher Creek

Values from the API on 2026-12-04. They change a little each time the weather data is refreshed. Final score: **0.257**.

| Factor | Value | Factor score | Weight | Part of final score |
|---|---|---|---|---|
| Texture | 90% of the area has 55% clay | 0.798 | 20% | 0.066 |
| Drainage | well drained | 0.200 | 20% | 0.017 |
| Slope | mostly flat | 0.060 | 15% | 0.004 |
| Water table, organic soil, depth | none, mineral, deep | 0 | | 0 |
| **Soil sub-score** | | **0.209** | | |
| Yearly highest gust | 112.6 km/h | 0.751 | 25% | 0.072 |
| Days with gusts of 70 km/h or more | 75.9 per year | 1.000 | 15% | 0.057 |
| Heavy 7-day rain | 54.4 mm | 0.406 | 10% | 0.015 |
| Freeze-thaw days | 111 per year | 0.365 | 10% | 0.014 |
| Freezing rain, snow, recent rain | low | 0 to 0.17 | | 0.012 |
| **Weather sub-score** | | **0.446** | | |

0.35 × 0.209 + 0.35 × 0.446 + 0.30 × 0.209 × 0.446 = **0.257**.

Most of the score comes from strong wind and clay soil, which fits what is known about Pincher Creek. The API gives this same breakdown in the `factors` list of every response.

## How the numbers were chosen

- **What to include, and which direction is worse:** taken from common causes of pole failure. These are weak or wet ground, wind load, ice load and frost movement.
- **The weights:** chosen by judgement. They have not been tested, because there are no records of poles that failed (ADR 0002).
- **The weather ranges:** the one part set from data. After loading, the real spread across Alberta stations was checked. Ranges were widened where most stations sat at the top (ADR 0012).

## How to read a score

- **Compare places with each other.** On 2026-12-04, Alberta places scored from about 0.08 (Banff, Jasper) to about 0.29 (Grande Prairie). A gap of 0.01 or 0.02 is too small to mean anything.
- **Check `confidence` and `warnings`.** A low score with low confidence may only mean that data is missing.
- **Know what is not in the score.** Pole age, rot, height, and the soil at the exact pole site are not included. The soil map is regional.

## Where it is in the code

- Weights and ranges: `src/soilrisk/scoring/config.py`
- Factor scores: `component_factor_scores`, `_texture_score`, `_depth_score` and `_organic_score` in `src/soilrisk/scoring/rules.py`
- Soil and weather sub-scores: `soil_summary` and `weather_summary` in `src/soilrisk/scoring/rules.py`
- Combining, confidence and warnings: `RuleBasedModel.score` in `src/soilrisk/scoring/rules.py`
- Station choice: `StationIndex.nearest` in `src/soilrisk/geo/lookup.py`
