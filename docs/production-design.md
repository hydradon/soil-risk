# Production design

This page shows how soilrisk could run in production. It is a plan. It is not built yet.

The first version runs on one machine. It uses one SQLite file, a cron job and one API process. The production design keeps the same steps and the same rules. The difference is that each part can grow, fail and be replaced on its own.

The design follows the plan in [`thoughts.md`](../thoughts.md):

- data is loaded on a schedule, and only when a source changed
- cleaned data is kept in a separate database
- the model can be replaced by another model
- an API returns a score for a point or a city

## Overview

```mermaid
flowchart LR
  subgraph Sources["Public data sources"]
    SLC["AAFC soil maps<br/>SLC v3.2, and v2.2 for the north"]
    ECCC["ECCC weather API<br/>station list, daily data, normals"]
    GN["GeoNames<br/>city list"]
  end

  subgraph Company["Company data"]
    OUT["Pole failure and<br/>outage records"]
  end

  subgraph Loading["Data loading, on a schedule"]
    SCH["Scheduler<br/>one job per source"]
    CHK["check if the source changed"]
    DL["download"]
    VAL["check the columns<br/>and the values"]
    CLEAN["clean the data and<br/>work out weather values"]
    SWAP["switch to the new<br/>data version in one step"]
  end

  subgraph Storage["Storage"]
    RAW[("File store<br/>every downloaded file,<br/>by source and date")]
    PG[("PostgreSQL with PostGIS<br/>cleaned data, run records,<br/>data versions")]
    RO[("Read-only copies<br/>of the database")]
    LOG[("Request log<br/>inputs and results")]
  end

  subgraph Models["Models"]
    TRAIN["train a model and<br/>compare it with rules-v1"]
    REG[("Model registry<br/>each model with a version")]
  end

  subgraph Serving["API"]
    LB["Load balancer<br/>HTTPS, API keys, rate limits"]
    API["API servers<br/>several copies"]
    CACHE[("Shared cache<br/>city answers and results")]
    GEO["Online city lookup<br/>own Nominatim server"]
  end

  USERS["Users and<br/>company systems"]
  MON["Monitoring and alerts<br/>data age, failed loads,<br/>errors, response time"]

  SCH --> CHK
  SLC --> CHK
  ECCC --> CHK
  GN --> CHK
  CHK -->|changed| DL --> RAW
  RAW --> VAL -->|as expected| CLEAN --> SWAP --> PG
  VAL -->|layout changed, old data kept| MON
  PG --> RO

  USERS --> LB --> API
  API --> CACHE
  API --> RO
  API -.->|name not in city list| GEO
  API -.->|save online answers| PG
  API --> LOG
  REG -->|model chosen by a setting| API

  LOG --> TRAIN
  OUT --> TRAIN
  PG --> TRAIN
  TRAIN -->|only if better| REG

  PG -.-> MON
  API -.-> MON
```

## 1. Data loading on a schedule

This part covers "Ingestion side. Keeping data update" in `thoughts.md`.

- A scheduler, for example Airflow or a cron job in Kubernetes, runs one job per source. Each source has its own timetable. For example, daily weather every day, the station list and the city list every week, and climate normals once a year.
- Each job runs the same steps as the first version: check if the source changed, download, check the columns and the values, clean, and load ([ADR 0007](adr/0007-download-again.md)).
- The weather download uses a few workers at the same time. Together they stay under a fixed number of requests per second, so the public ECCC servers are not overloaded.
- A failed job is tried again later. If it still fails, an alert is sent and the old data stays in use.

## 2. Storage

This part covers "store in another datastore" in `thoughts.md`.

- **File store.** Every downloaded file is kept, by source and date, in a file store such as Amazon S3 or Google Cloud Storage. Versioning is turned on, so no file is overwritten. These files are the record of what was loaded.
- **Database.** The cleaned data lives in PostgreSQL with the PostGIS extension. PostGIS finds the soil polygon under a point, and the nearest weather stations, using spatial indexes. The same database keeps the run records: when each source was checked and loaded, the file fingerprints (sha256), row counts and licences.
- **Data versions.** A new load goes into new tables first. It is checked there, and then the API is switched to it in one step. So the API never sees a half-loaded state. Each switch gets a data version number. The last few versions are kept, so you can switch back after a bad load.
- **Read-only copies.** The API reads from read-only copies of the database. Only the loading jobs, and the saving of online city answers, write to the main copy.

## 3. Models

This part covers "A service for a plugged in model" in `thoughts.md`.

- Every model follows the same interface, `RiskModel` in [`src/soilrisk/scoring/model.py`](../src/soilrisk/scoring/model.py). It takes the same inputs and returns a score, the factors and a version. So the API does not change when the model changes.
- `rules-v1` stays as the baseline. A trained model replaces it only if it does better on real records ([ADR 0002](adr/0002-score-calculation.md)).
- Trained models are kept in a model registry. This is a store for models, where each model has a version and a record of the data it was trained on. The API loads the model named in a setting. Switching back means changing that setting.

How a trained model goes live:

```mermaid
flowchart LR
  LOG[("Request log")] --> DATA["training data"]
  OUT["Pole failure and<br/>outage records"] --> DATA
  PG[("Cleaned soil and<br/>weather data")] --> DATA
  DATA --> TRAIN["train a model"]
  TRAIN --> CMP{"better than the<br/>current model on records<br/>it did not see?"}
  CMP -->|no| KEEP["keep the current model"]
  CMP -->|yes| REG[("Model registry")]
  REG --> SIDE["run side by side:<br/>return the current score,<br/>log the new score"]
  SIDE --> LIVE["change the setting:<br/>the API returns the new score"]
```

Running side by side first shows how the new model behaves on real requests before anyone sees its scores.

## 4. API

This part covers "A serving API layer" in `thoughts.md`.

- Several copies of the API run behind a load balancer. All copies are the same, and none of them keeps data that the others need. More copies can be added when there are more requests.
- The load balancer handles HTTPS, checks API keys and limits how many requests each user can send.
- A shared cache, for example Redis, keeps city answers, and results for the same point and the same data version.
- The city lookup works as now: the local city list first, then the online lookup ([ADR 0001](adr/0001-city-lookup.md)). For production, run your own Nominatim server or use a paid service. The public Nominatim service does not allow heavy use.
- Each answer includes the model version, the data version and the sources with their licences, as the first version does now.
- Each request and its result are written to the request log. This gives training data later, and lets anyone check why a past answer was given. The log holds locations of company poles, so access to it must be limited.

## 5. Monitoring

- **Data age.** An alert is sent when the newest weather data is too old, or when a source has not loaded for longer than its timetable allows.
- **Loads.** An alert is sent when a load fails, or when a file is refused, for example because its layout changed or the station list is much smaller than before.
- **API.** Error counts and response times are watched.
- **Scores.** The spread of scores is watched over time. A sudden change can point to a data problem or a model problem.

## First version and production side by side

| Part | First version (now) | Production |
|---|---|---|
| Scheduling | cron runs `soilrisk ingest run` | scheduler, one job per source, retries and alerts |
| Downloaded files | `data/raw` on local disk | file store with versioning |
| Cleaned data | one SQLite file | PostgreSQL with PostGIS, read-only copies for the API |
| Switching to new data | one transaction in SQLite | new tables, then a switch to a new data version |
| Soil polygon and station search | in memory, with shapely | PostGIS spatial indexes |
| City lookup | GeoNames list, public Nominatim if turned on | GeoNames list, own Nominatim server or a paid service |
| Model | `rules-v1` in the code | models from a registry, chosen by a setting |
| Request records | none | request log |
| API | one process | several copies behind a load balancer, shared cache |
| Monitoring | `/health`, `/sources` and the ingest output | dashboards and alerts |

## Answers to the open questions in thoughts.md

**Is there any licence to use or download the data?** Yes. All sources allow use if the source is named:

- AAFC soil data: Open Government Licence - Canada.
- ECCC weather data: ECCC Data Servers End-use Licence.
- GeoNames: CC BY 4.0.
- OpenStreetMap data from Nominatim: ODbL. ODbL also has rules for sharing a database built from OpenStreetMap data. Check them before the stored place list is shared outside the company.

The API returns the attribution text in every answer and in `/sources`.

**How do we check if a dataset is updated?** First we ask the server for the ETag, the Last-Modified date and the size. After a download we compare the sha256 fingerprint. For daily weather we compare with the dates already stored ([ADR 0007](adr/0007-download-again.md)).

**What if the data schema changes?** Each load checks the columns first. If they changed, the load stops, the old data stays in use, and an alert is sent. A person then updates the code that reads the file.

**Can we track lineage, or "version-control" data?** Yes:

- Every downloaded file is kept, with its date and fingerprint.
- Every load gets a data version.
- Every answer carries the model version and the data dates.
- The request log stores which data version and which model version were used.

With these four records, any past answer can be traced back to the files it came from.
