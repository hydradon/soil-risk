# How to use the soilrisk API

The API gives a relative risk index from 0 to 1 for an electric pole falling over, at a point or a city in Alberta. A higher number means higher risk compared with other places. It is not a probability.

All examples use the API at `http://localhost:8000`. The responses are real outputs. They are formatted for reading, and long parts are cut and shown as `...`.

## Setup

You need Python 3.12 or newer. Run these commands from the project folder.

```sh
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/soilrisk ingest run
.venv/bin/soilrisk serve
```

- `ingest run` downloads and loads all data. The first load takes about 5 minutes. It fetches daily weather for about 235 stations (916,528 daily rows), the soil map, climate normals and the city list.
- `serve` starts the API on `127.0.0.1:8000`. Use `--port` to pick another port, and `--host` to listen on another address.
- To run the tests: `.venv/bin/pytest`.

Settings are read from environment variables ([`src/soilrisk/config.py`](../src/soilrisk/config.py)):

| Variable | Default | What it does |
|---|---|---|
| `SOILRISK_DATA_DIR` | `data` in the current folder | Folder for downloaded files and the database |
| `SOILRISK_DB` | `<data folder>/soilrisk.db` | Path of the SQLite database |
| `GEOCODER_ENABLED` | `false` | Turns on the online city lookup (see use case 8) |
| `GEOCODER_URL` | `https://nominatim.openstreetmap.org/search` | Address of the online city lookup |
| `SOILRISK_USER_AGENT` | `soilrisk/0.1 (local research tool)` | Name sent to public servers |
| `SOILRISK_REQUEST_DELAY_S` | `1.0` | Pause in seconds between calls to public data servers during ingest |

Because the data folder is relative to the current folder, always start `soilrisk` from the project folder, or set `SOILRISK_DATA_DIR`.

## 1. Check that the service is up

```sh
curl "http://localhost:8000/health"
```

```text
{
  "status": "ok",
  "reason": null,
  "database": ".../data/soilrisk.db",
  "soil_polygons": 1068,
  "weather_features": [
    "freeze_thaw_days",
    "freezing_rain_days",
    "gust_annual_max",
    "gust_days_70",
    "recent14_percentile",
    "snow_depth_max",
    "wet7_p99"
  ],
  "geocoder_enabled": false,
  "model_version": "rules-v1",
  "last_successful_ingest": {
    "eccc_daily": "2026-12-04T15:21:17+00:00",
    "eccc_normals": "2026-12-04T15:03:13+00:00",
    "eccc_stations": "2026-12-04T14:59:12+00:00",
    "geonames": "2026-12-04T15:03:17+00:00",
    "nominatim": null,
    "slc": "2026-12-04T14:59:11+00:00"
  }
}
```

- `status` is `ok`, or `not_ready` when data is not loaded yet. Then `reason` says what to do.
- `soil_polygons` is the number of soil map areas in the covered region.
- `last_successful_ingest` shows when each source was last loaded or confirmed unchanged.

## 2. Score a point

Give `lat` and `lon` in decimal degrees. Longitude is negative in Canada.

```sh
curl "http://localhost:8000/risk?lat=53.55&lon=-113.49"
```

```text
{
  "score": 0.163,
  "model_version": "rules-v1",
  "sub_scores": {
    "soil": 0.15,
    "weather": 0.28
  },
  "confidence": "high",
  "warnings": [
    "The score is a relative index for ranking places, not a probability of failure.",
    "Soil data comes from a 1:1,000,000 map. It describes the area, not the exact pole site."
  ],
  "location": {
    "lat": 53.55,
    "lon": -113.49,
    "resolved_from": "coordinates",
    "place": null,
    "soil_polygon_id": 727014,
    "soil_data_available": true
  },
  "factors": [ ... ],
  "worst_soil_component": {
    "soil_name": "MISC.GLEYSOL",
    "soil_id": "ABZGW~~~~~N",
    "percent": 10.0,
    "score": 0.247
  },
  "sources": [ ... ],
  "freshness": { ... }
}
```

Use case 5 explains each field.

## 3. Score a city

```sh
curl "http://localhost:8000/risk?city=Calgary&province=AB"
```

```text
{
  "score": 0.173,
  "model_version": "rules-v1",
  "sub_scores": {
    "soil": 0.118,
    "weather": 0.342
  },
  "confidence": "high",
  "warnings": [ ... ],
  "location": {
    "lat": 51.05011,
    "lon": -114.08529,
    "resolved_from": "gazetteer",
    "place": {
      "name": "Calgary",
      "province": "AB"
    },
    "soil_polygon_id": 798005,
    "soil_data_available": true
  },
  ...
}
```

- `resolved_from: "gazetteer"` means the name was found in the local city list (GeoNames).
- `province` is optional. It can be a code or a name, for example `AB` or `Alberta`.
- Names are compared without upper or lower case, accents or punctuation. Short forms such as "St", "Ste", "Mt" and "Ft" are read as "Saint", "Sainte", "Mount" and "Fort".
- Put `%20` in place of a space, for example `city=Fort%20McMurray`.

## 4. A name that matches several places

Without a province, the API picks a place in Alberta first. The other matches are listed in a warning.

```sh
curl "http://localhost:8000/risk?city=Summerside"
```

```text
{
  "score": 0.145,
  ...
  "warnings": [
    "'Summerside' matched 3 places. Using Summerside (AB). Add 'province' to choose another. Others: Summerside (PE, population 14829); Summerside (NS, population unknown).",
    "The score is a relative index for ranking places, not a probability of failure.",
    "Soil data comes from a 1:1,000,000 map. It describes the area, not the exact pole site."
  ],
  "location": {
    "lat": 53.41726,
    "lon": -113.46108,
    "resolved_from": "gazetteer",
    "place": {
      "name": "Summerside",
      "province": "AB"
    },
    ...
  },
  ...
}
```

Add `province` to choose another place. Here the other places are outside Alberta, so the API says so. It does not score a different place instead.

```sh
curl "http://localhost:8000/risk?city=Summerside&province=PE"
```

HTTP status 422:

```text
{"error":{"code":"OUT_OF_COVERAGE","message":"Summerside (PE) is outside the covered area. This version covers AB only."}}
```

A name can also match several places in Alberta. Then `province` cannot tell them apart. Use `lat` and `lon` instead.

```sh
curl "http://localhost:8000/risk?city=Evergreen"
```

```text
{
  "score": 0.186,
  ...
  "warnings": [
    "'Evergreen' matched 4 places. Using Evergreen (AB). Add 'province' to choose another. Others: Evergreen (AB, population 1451); Evergreen (AB, population unknown); Evergreen (SK, population 10495).",
    ...
  ],
  "location": {
    "lat": 50.92917,
    "lon": -114.1,
    ...
  },
  ...
}
```

## 5. How to read the result

**`score`**: a relative risk index from 0 (lower) to 1 (higher). Use it to rank places against each other. It is not a probability of failure ([ADR 0002](adr/0002-score-calculation.md)). It describes long-term exposure, not a forecast ([ADR 0006](adr/0006-score-meaning.md)).

**`model_version`**: the rules that made the score. Now `rules-v1`.

**`sub_scores`**: the soil part and the weather part, each from 0 to 1. The final score is `0.35 x soil + 0.35 x weather + 0.30 x soil x weather` ([ADR 0010](adr/0010-combining-soil-and-weather.md)). A part is `null` when it has no data. Then the same formula is used, with the missing part set equal to the known part.

**`confidence`**: `high`, `medium` or `low`. It says how complete the input data is. It does not say how accurate the score is. It starts at `high` and drops one or two steps for each gap:

- no soil data (two steps), or more than 30% of the soil map area without usable data (one step)
- no weather station in range (two steps), or one or more weather values missing (one step)
- for one or more weather values, the nearest station is more than 50 km away (one step)
- the recent weather data is more than 30 days old (one step)

No drop gives `high`, one or two give `medium`, three or more give `low`.

**`warnings`**: plain text notes. Two are always there. Others explain gaps. For example, this point is in the mountains, where the soil map has no soil data:

```sh
curl "http://localhost:8000/risk?lat=50.114&lon=-114.741"
```

```text
{
  "score": 0.197,
  "model_version": "rules-v1",
  "sub_scores": {
    "soil": null,
    "weather": 0.254
  },
  "confidence": "medium",
  "warnings": [
    "The score is a relative index for ranking places, not a probability of failure.",
    "Soil data comes from a 1:1,000,000 map. It describes the area, not the exact pole site.",
    "No soil data for this location (for example mountain parkland, a lake or rock). The score uses weather only."
  ],
  "location": {
    "lat": 50.114,
    "lon": -114.741,
    "resolved_from": "coordinates",
    "place": null,
    "soil_polygon_id": 1017001,
    "soil_data_available": false
  },
  ...
  "worst_soil_component": null,
  ...
}
```

Here the soil part is missing, so the score uses the weather part (0.254) in both places of the formula. That gives 0.197.

**`location`**: the point that was scored.

- `resolved_from` is `coordinates` (you gave lat and lon), `gazetteer` (local city list), `geocoder` (online lookup) or `geocoder_cache` (a saved online answer).
- `place` is the matched city, or `null` for a point.
- `soil_polygon_id` is the soil map area that contains the point. `soil_data_available` is `false` when that area has no soil data.

**`factors`**: one entry for each input that has data. There are up to six soil factors and up to seven weather factors. Each has:

- `value`: the input. For soil, it is a short summary of the soil map area. For weather, it is a number in `unit`.
- `score`: this input on a scale from 0 (lower risk) to 1 (higher risk).
- `weight`: the weight of this input inside its group (soil or weather). When some inputs have no data, the weights of the others are scaled up so they still add up to 1.
- `contribution`: the part of the final score that comes from this input. All contributions add up to the score, give or take rounding.
- `note`: for soil, how much of the soil map area had data. For weather, how many stations were used and which years.

A soil factor from the point in use case 2:

```text
{
  "name": "drainage",
  "group": "soil",
  "value": "80% W, 10% MW, 10% P",
  "unit": null,
  "score": 0.28,
  "weight": 0.2,
  "contribution": 0.022,
  "note": "based on 100% of the soil map area",
  "stations": []
}
```

Here 80% of the area is well drained (W), 10% moderately well drained (MW) and 10% poorly drained (P).

A weather factor from the same point:

```text
{
  "name": "gust_annual_max",
  "group": "weather",
  "value": 80.05,
  "unit": "km/h",
  "score": 0.286,
  "weight": 0.25,
  "contribution": 0.027,
  "note": "distance-weighted average of 3 stations; period 2016-2021, 2016-2025",
  "stations": [
    {"climate_id": "3012209", "name": "EDMONTON BLATCHFORD", "distance_km": 3.0, "weight": 0.942, "value": 79.6},
    {"climate_id": "3012212", "name": "EDMONTON NAMAO AWOS A", "distance_km": 13.4, "weight": 0.046, "value": 85.6},
    {"climate_id": "3012216", "name": "EDMONTON INTL A", "distance_km": 27.3, "weight": 0.011, "value": 94.7}
  ]
}
```

Each weather factor has its own `stations` list, because not every station measures every value. Each station shows its distance, its share of the average (`weight`) and its own value. Closer stations count more ([ADR 0009](adr/0009-weather-stations.md)). When the stations cover different years, the `note` lists each period.

The soil factors are `drainage`, `water_table`, `organic` (peat or wetland), `texture` (clay, sand and soil density), `depth` (to bedrock or a frozen layer) and `slope`. The weather factors are:

| Factor | Meaning | Unit | Range from score 0 to score 1 |
|---|---|---|---|
| `gust_annual_max` | Highest gust of each year, averaged over the years | km/h | 60 to 130 |
| `gust_days_70` | Days per year with a gust of 70 km/h or more | days/year | 0 to 40 |
| `freezing_rain_days` | Days per year with freezing rain or drizzle (1981-2010 normals) | days/year | 0 to 10 |
| `wet7_p99` | Very wet weeks: the 99th percentile of 7-day precipitation | mm | 30 to 90 |
| `recent14_percentile` | Precipitation in the last 14 days, compared with the same time of year in the station's own history | percentile | 0.5 to 1.0 |
| `freeze_thaw_days` | Days per year with a high above 0 °C and a low below 0 °C | days/year | 60 to 200 |
| `snow_depth_max` | Deepest snow on the ground each year, averaged over the years | cm | 10 to 80 |

A value at or below the low end scores 0. A value at or above the high end scores 1. The ranges are set from Alberta data ([ADR 0012](adr/0012-weather-ranges.md)). The current numbers are in [`src/soilrisk/scoring/config.py`](../src/soilrisk/scoring/config.py).

**`worst_soil_component`**: a soil map area is made of several soil types, each with a share in `percent`. This is the soil type with the highest soil score. In use case 2 it is `MISC.GLEYSOL`, which makes up 10% of the area, with a score of 0.247.

**`sources`**: the data sets used for this answer, with their licence and the attribution text to show.

**`freshness`**:

```text
{
  "soil_version": "slc_v3r2",
  "climate_data_through": "2026-12-03",
  "last_ingest": {
    "slc": "2026-12-04T14:59:11+00:00",
    "eccc_daily": "2026-12-04T15:39:03+00:00",
    "eccc_normals": "2026-12-04T15:03:13+00:00"
  }
}
```

`climate_data_through` is the last day with a real weather value from the stations used. It can be a day or more before today, because stations report with a delay. `last_ingest` shows when each source used for this answer was last loaded or confirmed unchanged.

## 6. Data sources and licences

```sh
curl "http://localhost:8000/sources"
```

```text
[
  {
    "id": "eccc_daily",
    "name": "ECCC daily climate observations",
    "url": "https://api.weather.gc.ca/collections/climate-daily",
    "version": "climate-daily",
    "licence": "ECCC Data Servers End-use Licence (https://eccc-msc.github.io/open-data/licence/readme_en/)",
    "attribution": "Contains data from Environment and Climate Change Canada.",
    "last_checked": "2026-12-04T15:22:20+00:00",
    "last_check_result": "all 235 stations up to date or closed",
    "last_loaded": "2026-12-04T15:21:17+00:00",
    "rows_last_loaded": 3700
  },
  ...
  {
    "id": "slc",
    "name": "Soil Landscapes of Canada v3.2",
    "url": "https://sis.agr.gc.ca/cansis/nsdb/slc/v3.2/index.html",
    "version": "slc_v3r2",
    "licence": "Open Government Licence - Canada (https://open.canada.ca/en/open-government-licence-canada)",
    "attribution": "Soil Landscapes of Canada v3.2, Agriculture and Agri-Food Canada.",
    "last_checked": "2026-12-04T15:06:24+00:00",
    "last_check_result": "soil_landscapes_of_canada_v3r2.gpkg: ETag unchanged; ...",
    "last_loaded": "2026-12-04T14:59:11+00:00",
    "rows_last_loaded": 4979
  }
]
```

The list has six sources: `eccc_daily`, `eccc_normals`, `eccc_stations`, `geonames`, `nominatim` and `slc`.

- `last_checked` and `last_check_result`: the last `soilrisk ingest check`, and what it found.
- `last_loaded` and `rows_last_loaded`: the last run that loaded new data, and how many rows it loaded. For daily weather, this counts only the rows fetched in that run, not all stored rows.
- `nominatim` (the online city lookup) has `null` in these fields, because it is not a download.

## 7. Errors

Every error has the same shape: `{"error": {"code": "...", "message": "..."}}`.

| Code | HTTP status | Meaning |
|---|---|---|
| `BAD_REQUEST` | 400 | Wrong mix of parameters: both a point and a city, neither, only one of `lat` and `lon`, or `province` with `lat` and `lon` |
| `CITY_NOT_FOUND` | 404 | The name is not in the local city list, and the online lookup is off or found nothing |
| `INVALID_PARAMETER` | 422 | A parameter has the wrong form, for example `lat=abc`, an empty `city`, or a `city` with no letters or digits |
| `INVALID_COORDINATES` | 422 | `lat` is not between -90 and 90, or `lon` is not between -180 and 180 |
| `UNKNOWN_PROVINCE` | 422 | `province` is not a Canadian province or territory |
| `OUT_OF_COVERAGE` | 422 | The place is outside the covered area (Alberta) |
| `NO_DATA` | 422 | There is no soil data and no weather data for the place |
| `GEOCODER_FAILED` | 502 | The online city lookup failed (only when it is turned on) |
| `NOT_READY` | 503 | Data is not loaded yet, for a point or a city request. Run `soilrisk ingest run` |

Examples. The `-w` option prints the HTTP status after the body.

```sh
$ curl -s -w "  HTTP %{http_code}\n" "http://localhost:8000/risk?lat=49.28&lon=-123.12"
{"error":{"code":"OUT_OF_COVERAGE","message":"(49.28, -123.12) is outside the covered area. This version covers AB only."}}  HTTP 422

$ curl -s -w "  HTTP %{http_code}\n" "http://localhost:8000/risk?city=Atlantis"
{"error":{"code":"CITY_NOT_FOUND","message":"no place named 'Atlantis' in the local city list. The online lookup is turned off (GEOCODER_ENABLED)."}}  HTTP 404

$ curl -s -w "  HTTP %{http_code}\n" "http://localhost:8000/risk?city=Calgary&lat=51&lon=-114"
{"error":{"code":"BAD_REQUEST","message":"Give either lat and lon, or city. Not both."}}  HTTP 400

$ curl -s -w "  HTTP %{http_code}\n" "http://localhost:8000/risk"
{"error":{"code":"BAD_REQUEST","message":"Give lat and lon, or city."}}  HTTP 400

$ curl -s -w "  HTTP %{http_code}\n" "http://localhost:8000/risk?lat=51"
{"error":{"code":"BAD_REQUEST","message":"Both lat and lon are needed."}}  HTTP 400

$ curl -s -w "  HTTP %{http_code}\n" "http://localhost:8000/risk?lat=53.55&lon=-113.49&province=AB"
{"error":{"code":"BAD_REQUEST","message":"'province' is only used with 'city'."}}  HTTP 400

$ curl -s -w "  HTTP %{http_code}\n" "http://localhost:8000/risk?lat=abc&lon=-114"
{"error":{"code":"INVALID_PARAMETER","message":"lat: Input should be a valid number, unable to parse string as a number"}}  HTTP 422

$ curl -s -w "  HTTP %{http_code}\n" "http://localhost:8000/risk?city="
{"error":{"code":"INVALID_PARAMETER","message":"city: String should have at least 1 character"}}  HTTP 422

$ curl -s -w "  HTTP %{http_code}\n" "http://localhost:8000/risk?city=%20%20"
{"error":{"code":"INVALID_PARAMETER","message":"city: the name has no letters or digits"}}  HTTP 422

$ curl -s -w "  HTTP %{http_code}\n" "http://localhost:8000/risk?lat=95&lon=-114"
{"error":{"code":"INVALID_COORDINATES","message":"lat must be between -90 and 90, lon between -180 and 180"}}  HTTP 422

$ curl -s -w "  HTTP %{http_code}\n" "http://localhost:8000/risk?city=Calgary&province=Narnia"
{"error":{"code":"UNKNOWN_PROVINCE","message":"unknown province 'Narnia'"}}  HTTP 422
```

## 8. Turn on the online city lookup

Some places, such as neighbourhoods, are not in the local city list. The online lookup (OpenStreetMap Nominatim) can find them. It is off by default ([ADR 0001](adr/0001-city-lookup.md)).

Start a second server with the lookup turned on:

```sh
GEOCODER_ENABLED=true .venv/bin/soilrisk serve --port 8001
```

Ask for a place that is not in the local list:

```sh
curl "http://localhost:8001/risk?city=Terwillegar&province=AB"
```

```text
{
  "score": 0.152,
  ...
  "warnings": [
    "'Terwillegar' matched 5 places online; using the first. Others: Terwillegar Towne (AB), Terwillegar Community (AB), Anthony Henday Terwillegar (AB), River Valley Terwillegar (AB).",
    ...
  ],
  "location": {
    "lat": 53.4509507,
    "lon": -113.573416,
    "resolved_from": "geocoder",
    "place": {
      "name": "Terwillegar Heights",
      "province": "AB"
    },
    "soil_polygon_id": 727006,
    "soil_data_available": true
  },
  ...
  "sources": [
    ...
    {
      "id": "nominatim",
      "name": "OpenStreetMap Nominatim geocoder (optional)",
      "licence": "Open Database License (https://www.openstreetmap.org/copyright)",
      "attribution": "Place data from OpenStreetMap contributors, ODbL."
    },
    ...
  ],
  ...
}
```

Send the same request again. This time the answer comes from the local database, and nothing is sent online:

```text
{
  "score": 0.152,
  ...
  "warnings": [
    "'Terwillegar' matched 5 places. Using Terwillegar Heights (AB). Add 'province' to choose another. Others: Terwillegar Towne (AB, population unknown); Terwillegar Community (AB, population unknown); Anthony Henday Terwillegar (AB, population unknown); River Valley Terwillegar (AB, population unknown).",
    ...
  ],
  "location": {
    "lat": 53.4509507,
    "lon": -113.573416,
    "resolved_from": "geocoder_cache",
    ...
  },
  ...
}
```

In our test the first call took 0.31 s and the second took 0.006 s. The warning changed because the five places are now in the local city list, so it has the same form as in use case 4.

"Not found" answers are saved too. Here the online lookup found no place:

```sh
curl "http://localhost:8001/risk?city=Moose%20Hill&province=AB"
```

HTTP status 404:

```text
{"error":{"code":"CITY_NOT_FOUND","message":"no place named 'Moose Hill' in AB in the local city list."}}
```

The same request again gives the same answer in 0.003 s, without asking online again.

Things to know:

- Only the typed place name and the province are sent, at most 1 request per second.
- Each online answer, including "not found", is saved in a cache. The same question is asked online again only after 90 days.
- Places that were found are also added to the local city list. They stay there, so they still work when the online lookup is turned off later. For example, the API on port 8000, which has the lookup turned off, now answers `city=Terwillegar&province=AB` with `resolved_from: "geocoder_cache"`. In this way the local list grows from real requests.
- The public Nominatim service asks each application to name itself. Set `SOILRISK_USER_AGENT` to the name of your application. Do not use the public service for bulk lookups.
- When an answer comes from the online lookup, show the OpenStreetMap attribution from `sources`.

## 9. Refresh the data

**Check without downloading.** `ingest check` downloads nothing. For files, it asks the servers whether they changed. For daily weather and climate normals, it looks at the dates already stored.

```sh
.venv/bin/soilrisk ingest check
```

```text
slc             up to date  soil_landscapes_of_canada_v3r2.gpkg: ETag unchanged; ca_all_slc_v3r2_cmp.csv: ETag unchanged; ca_all_slc_v3r2_crt.csv: ETag unchanged; ca_all_slc_v3r2_snt.csv: ETag unchanged; ca_all_slc_v3r2_slt.csv: ETag unchanged
eccc_stations   up to date  station_inventory.csv: ETag unchanged
eccc_daily      up to date  all 235 stations up to date or closed
eccc_normals    up to date  loaded 0 days ago (refresh every 365 days)
geonames        up to date  CA.zip: ETag unchanged
```

The status is `needed` or `up to date`.

**Load what changed.** `ingest run` downloads only what changed, checks the file layout, cleans the data and loads it ([ADR 0007](adr/0007-download-again.md)). The status is `loaded`, `unchanged` or `failed`. The command exits with code 1 if any source failed.

```sh
.venv/bin/soilrisk ingest run --source eccc_daily
```

```text
eccc_daily      unchanged   no new daily rows; features kept
```

Here no station had new days, so the stored weather values were kept.

Some checks stop a load and keep the old data. For example, a new station list with fewer than 80% of the stored stations is refused. If the smaller list is correct, load it anyway:

```sh
.venv/bin/soilrisk ingest run --source eccc_stations --force
```

A station list with no stations in the area is never accepted, even with `--force`.

Options:

- `--source X`: only this source. The names are `slc`, `eccc_stations`, `eccc_daily`, `eccc_normals` and `geonames`. You can repeat the option.
- `--force`: load even if nothing changed.
- `-v`: also print the profiling report of each source that has one, as JSON. For example, the report for daily weather lists the stations fetched, the rows fetched and the data flags seen (such as `M` for missing and `T` for trace). The report for the soil map lists polygon counts, the codes found, and the share of values that are "not applicable".

**No restart needed.** The API keeps the soil map areas and the station values in memory. When a run loads new data, the API notices it at the next request and reloads them.

**Run it on a schedule.** Daily weather is published every day, so a daily run works well. For each station, a run fetches only new days, plus the 14 days before the last real value, because recent values can be corrected. A station that was fetched in the last 20 hours is skipped, so running more often does not fetch more. A station for which the weather service returned no rows is asked again only after 30 days. Example cron line (every day at 03:00):

```cron
0 3 * * * cd /path/to/soil-risk && .venv/bin/soilrisk ingest run >> data/ingest.log 2>&1
```

The `cd` is needed because the data folder is relative to the current folder.

## 10. Explain one place from the command line

`soilrisk explain` prints the same result as the API. It does not need the API to be running. It reads the same database.

```sh
.venv/bin/soilrisk explain --lat 53.55 --lon -113.49
.venv/bin/soilrisk explain --city Calgary --province AB
```

Output of the first command:

```text
{
  "score": 0.163,
  "model_version": "rules-v1",
  "sub_scores": {
    "soil": 0.15,
    "weather": 0.28
  },
  "confidence": "high",
  ...
  "location": {
    "lat": 53.55,
    "lon": -113.49,
    "resolved_from": "coordinates",
    "place": null,
    "soil_polygon_id": 727014,
    "soil_data_available": true
  },
  "factors": [
    {
      "name": "drainage",
      "group": "soil",
      "value": "80% W, 10% MW, 10% P",
      ...
    },
    ...
  ],
  ...
}
```

If the place cannot be scored, the command prints the error code and message (for example `OUT_OF_COVERAGE: ...`) and exits with code 2.

## 11. The interactive page

Open `http://localhost:8000/docs` in a browser. The page lists `/risk`, `/health` and `/sources`, with every parameter and every response field. Choose an endpoint, press "Try it out", fill in the parameters and press "Execute" to send a real request.

The same description in machine-readable form (OpenAPI) is at `http://localhost:8000/openapi.json`.
