-- Soil-risk local database. One SQLite file.
-- Missing values are stored as NULL. Codes such as -9 or '-' are never stored as numbers.

PRAGMA foreign_keys = ON;

-- Sources and ingestion history ------------------------------------------------

CREATE TABLE IF NOT EXISTS sources (
    id          TEXT PRIMARY KEY,         -- e.g. 'slc', 'eccc_stations'
    name        TEXT NOT NULL,
    url         TEXT NOT NULL,
    licence     TEXT NOT NULL,
    attribution TEXT NOT NULL,
    version     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ingest_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id   TEXT NOT NULL REFERENCES sources(id),
    mode        TEXT NOT NULL,            -- 'check' or 'run'
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    status      TEXT NOT NULL,            -- 'running', 'changed', 'unchanged', 'loaded', 'failed'
    reason      TEXT,
    rows_out    INTEGER,
    error       TEXT,
    profile_json TEXT                     -- data profiling report, JSON
);

CREATE TABLE IF NOT EXISTS raw_files (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id        INTEGER NOT NULL REFERENCES ingest_runs(id),
    url           TEXT NOT NULL,
    path          TEXT NOT NULL,
    sha256        TEXT NOT NULL,
    bytes         INTEGER NOT NULL,
    etag          TEXT,
    last_modified TEXT,
    content_length INTEGER,
    fetched_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS raw_files_url ON raw_files(url, id);

-- Soil (AAFC Soil Landscapes of Canada v3.2) -----------------------------------

CREATE TABLE IF NOT EXISTS soil_polygons (
    poly_id   INTEGER PRIMARY KEY,
    province  TEXT,                       -- from the component table; NULL if no components
    min_x REAL, min_y REAL, max_x REAL, max_y REAL,
    geom_wkb  BLOB NOT NULL               -- WKB, EPSG:4269 (NAD83, treated as WGS84)
);

CREATE TABLE IF NOT EXISTS soil_components (
    poly_id   INTEGER NOT NULL,
    cmp       INTEGER NOT NULL,
    cmp_id    TEXT NOT NULL,
    soil_id   TEXT NOT NULL,
    percent   REAL,
    slope     TEXT,
    stone     TEXT,
    locsf     TEXT,
    province  TEXT,
    PRIMARY KEY (poly_id, cmp)
);

CREATE TABLE IF NOT EXISTS soil_names (
    soil_id    TEXT PRIMARY KEY,
    soil_name  TEXT,
    kind       TEXT,
    watertbl   TEXT,
    drainage   TEXT,
    restr_type TEXT
);

CREATE TABLE IF NOT EXISTS soil_layers (
    soil_id  TEXT NOT NULL,
    layer_no INTEGER NOT NULL,
    udepth   REAL, ldepth REAL,
    tsand    REAL, tsilt REAL, tclay REAL,
    bd       REAL, cofrag REAL, ksat REAL, orgcarb REAL,
    PRIMARY KEY (soil_id, layer_no)
);

CREATE TABLE IF NOT EXISTS soil_crt (
    cmp_id      TEXT PRIMARY KEY,
    depth_class INTEGER,
    restr_type  TEXT
);

-- Cleaned inputs for scoring, one row per component. Scores are computed at
-- request time so that weight changes do not need a new ingest.
CREATE TABLE IF NOT EXISTS soil_component_features (
    poly_id     INTEGER NOT NULL,
    cmp         INTEGER NOT NULL,
    soil_id     TEXT NOT NULL,
    soil_name   TEXT,
    percent     REAL,
    kind        TEXT,
    drainage    TEXT,
    watertbl    TEXT,
    wetland     INTEGER,                  -- 1 if local surface form is a wetland form
    clay_pct    REAL,                     -- thickness-weighted, mineral layers 0-100 cm
    sand_pct    REAL,
    bd          REAL,
    depth_class INTEGER,
    restr_type  TEXT,
    slope       TEXT,
    locsf       TEXT,                     -- local surface form code
    PRIMARY KEY (poly_id, cmp)
);

-- Weather (Environment and Climate Change Canada) ------------------------------

CREATE TABLE IF NOT EXISTS stations (
    climate_id  TEXT PRIMARY KEY,
    stn_id      INTEGER,
    name        TEXT,
    province    TEXT,
    lat REAL, lon REAL,
    elevation_m REAL,
    dly_first_year INTEGER,
    dly_last_year  INTEGER
);

CREATE TABLE IF NOT EXISTS station_daily (
    climate_id     TEXT NOT NULL,
    date           TEXT NOT NULL,         -- local standard date, YYYY-MM-DD
    tmax REAL, tmin REAL,
    rain REAL, precip REAL, snow REAL,
    snow_on_ground REAL,
    gust_kmh REAL,
    tmax_flag TEXT, tmin_flag TEXT, rain_flag TEXT, precip_flag TEXT,
    snow_on_ground_flag TEXT, gust_flag TEXT,
    PRIMARY KEY (climate_id, date)
);

-- When each station was last fetched successfully, so that it is not fetched
-- again on every run.
CREATE TABLE IF NOT EXISTS station_fetch_log (
    climate_id   TEXT PRIMARY KEY,
    last_attempt TEXT NOT NULL,              -- UTC time
    rows_fetched INTEGER
);

CREATE TABLE IF NOT EXISTS station_features (
    climate_id TEXT NOT NULL,
    feature    TEXT NOT NULL,
    value      REAL NOT NULL,
    n_years    INTEGER,                   -- years of data behind the value
    period     TEXT,                      -- e.g. '2015-2024' or a date range
    PRIMARY KEY (climate_id, feature)
);

-- Climate normals (1981-2010). Stations here may differ from the daily stations.
CREATE TABLE IF NOT EXISTS normals (
    climate_id TEXT NOT NULL,
    name       TEXT,
    lat REAL, lon REAL,
    normal_id  INTEGER NOT NULL,
    month      INTEGER NOT NULL,
    value      REAL,
    period     TEXT,
    PRIMARY KEY (climate_id, normal_id, month)
);

-- Places -----------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS places (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    source      TEXT NOT NULL,            -- 'geonames' or 'nominatim'
    source_id   TEXT,
    name        TEXT NOT NULL,
    name_norm   TEXT NOT NULL,
    province    TEXT,                     -- two-letter code
    lat REAL NOT NULL, lon REAL NOT NULL,
    population  INTEGER,
    UNIQUE (source, source_id)
);

CREATE TABLE IF NOT EXISTS place_names (
    place_id  INTEGER NOT NULL REFERENCES places(id) ON DELETE CASCADE,
    name_norm TEXT NOT NULL,
    PRIMARY KEY (place_id, name_norm)
);
CREATE INDEX IF NOT EXISTS place_names_norm ON place_names(name_norm);

CREATE TABLE IF NOT EXISTS geocode_cache (
    query_norm  TEXT PRIMARY KEY,         -- normalised name + province
    result_json TEXT NOT NULL,            -- '[]' when nothing was found
    fetched_at  TEXT NOT NULL
);

-- Scoring configuration ---------------------------------------------------------

CREATE TABLE IF NOT EXISTS score_config (
    version      TEXT PRIMARY KEY,
    weights_json TEXT NOT NULL,
    created_at   TEXT NOT NULL
);
