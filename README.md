# soilrisk

`soilrisk` gives a relative risk index from 0 to 1 for an electric pole falling over. You can ask for a point (latitude and longitude) or a city in Alberta. It combines soil data from the AAFC Soil Landscapes of Canada (SLC) v3.2 with weather station data from Environment and Climate Change Canada (ECCC).

The score is for ranking places against each other. It is not a probability of failure.

## Quick start

You need Python 3.12 or newer. Run these commands from the project folder.

```sh
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/soilrisk ingest run      # first load takes about 5 minutes
.venv/bin/soilrisk serve           # API at http://localhost:8000
```

In another terminal:

```sh
curl "http://localhost:8000/risk?lat=53.55&lon=-113.49"
curl "http://localhost:8000/risk?city=Calgary&province=AB"
```

The interactive API page is at http://localhost:8000/docs.

Other commands:

- `soilrisk ingest check`: ask the servers whether any data changed, without downloading.
- `soilrisk explain --lat 53.55 --lon -113.49` or `soilrisk explain --city Calgary --province AB`: print the result for one place.
- `.venv/bin/pytest`: run the tests.

## Architecture

```mermaid
flowchart LR
  subgraph Sources
    SLC[AAFC SLC v3.2<br/>GeoPackage + CSV]
    STN[ECCC station list CSV]
    ECCC[ECCC API<br/>daily weather, climate normals]
    GN[GeoNames Canada<br/>city list]
    NOM["Online city lookup (Nominatim)<br/>off by default"]
  end
  subgraph Ingestion["Loading data (soilrisk ingest, run by cron)"]
    CHK[check if the source changed<br/>ETag, Last-Modified, stored dates]
    FET[download]
    VAL[check the columns]
    TRN[clean the data and<br/>work out weather values]
  end
  subgraph Store["Local storage"]
    RAW[(downloaded files<br/>data/raw)]
    DB[(SQLite<br/>data/soilrisk.db)]
  end
  subgraph Serving["API (FastAPI)"]
    RES[find the location<br/>from lat/lon or city]
    GEO[find the soil polygon and<br/>the nearest stations]
    MOD[score with simple rules<br/>rules-v1]
    EP["/risk /health /sources"]
  end
  SLC --> CHK
  STN --> CHK
  ECCC --> CHK
  GN --> CHK
  CHK -->|changed| FET --> RAW --> VAL --> TRN --> DB
  EP --> RES
  RES --> DB
  RES -.->|not in city list| NOM -.->|saved| DB
  RES --> GEO --> DB
  GEO --> MOD --> EP
```

The ingest side downloads only what changed, checks the file layout, cleans the data and stores it in one SQLite file. The API turns a point or a city into a location, finds the soil map area and the nearest weather stations, and scores them with simple rules.

## Project layout

```text
src/soilrisk/
  cli.py        the soilrisk command (ingest, explain, serve)
  config.py     settings from environment variables
  service.py    builds a result for a point or a city
  api/          FastAPI app and response models
  ingest/       downloads the data, checks it for changes and file layout, loads it
  transform/    soil inputs and weather values per station
  geo/          soil map reader, soil area and station lookup, Alberta outline
  places/       city lookup (local list and optional online lookup)
  scoring/      rule-based model, weights and ranges
  store/        database schema and helpers
tests/          unit, ingest and API tests
docs/           guides and decision records
data/           created by the ingest (raw files and soilrisk.db)
```

## Documentation

- [docs/how-to.md](docs/how-to.md): how to use the API, with real examples.
- [docs/scoring.md](docs/scoring.md): how the score is calculated, with a worked example.
- [docs/adr/](docs/adr/README.md): decision records, one page per decision.
- [docs/extending.md](docs/extending.md): how to add all of Canada or a trained model, and the known limits.
- [docs/production-design.md](docs/production-design.md): a plan for running soilrisk in production, with a diagram.

## Data attribution

- Soil Landscapes of Canada v3.2, Agriculture and Agri-Food Canada, used under the [Open Government Licence - Canada](https://open.canada.ca/en/open-government-licence-canada).
- Contains data from Environment and Climate Change Canada ([ECCC Data Servers End-use Licence](https://eccc-msc.github.io/open-data/licence/readme_en/)).
- Place names from [GeoNames](https://www.geonames.org/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- When the online city lookup is turned on: place data from OpenStreetMap contributors, [ODbL](https://www.openstreetmap.org/copyright).
