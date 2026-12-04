"""Shared test fixtures: a small seeded database around Edmonton and Calgary."""

from __future__ import annotations

from datetime import date

import pytest
import shapely
from shapely.geometry import box

from soilrisk.config import Settings
from soilrisk.ingest.sources import register_sources
from soilrisk.places.normalize import normalize_name
from soilrisk.store.db import connect, init_schema

TODAY = date(2026, 12, 4)

# Two soil polygons with soil data, and one polygon without soil components.
EDMONTON_BOX = box(-114.0, 53.3, -113.0, 53.8)
CALGARY_BOX = box(-114.5, 50.8, -113.5, 51.3)
PARK_BOX = box(-115.5, 51.2, -115.0, 51.5)  # about 80 km from the Calgary station
FAR_BOX = box(-118.0, 58.0, -117.5, 58.5)  # no soil and no station within 150 km


def _component(poly_id, cmp, soil_id, name, percent, **kw):
    row = {
        "poly_id": poly_id, "cmp": cmp, "soil_id": soil_id, "soil_name": name,
        "percent": percent, "kind": "M", "drainage": "W", "watertbl": "NO", "wetland": 0,
        "clay_pct": 25.0, "sand_pct": 40.0, "bd": 1.4, "depth_class": 5, "restr_type": None,
        "slope": "A", "locsf": "U",
    }
    row.update(kw)
    return row


def seed(con):
    init_schema(con)
    register_sources(con)
    polys = [(727014, "AB", EDMONTON_BOX), (798005, "AB", CALGARY_BOX), (994001, None, PARK_BOX),
             (586099, None, FAR_BOX)]
    for poly_id, prov, geom in polys:
        con.execute(
            "INSERT INTO soil_polygons VALUES (?,?,?,?,?,?,?)",
            (poly_id, prov, *geom.bounds, shapely.to_wkb(geom)),
        )
    comps = [
        _component(727014, 1, "ABMLD", "MALMO", 60, drainage="I", clay_pct=45.0),
        _component(727014, 2, "ABKEG", "KEG", 40, kind="O", drainage="VP", watertbl="YB",
                   clay_pct=None, sand_pct=None, bd=None, locsf="B14", wetland=1),
        _component(798005, 1, "ABCAL", "CALGARY", 100),
    ]
    con.executemany(
        "INSERT INTO soil_component_features VALUES (:poly_id,:cmp,:soil_id,:soil_name,:percent,"
        ":kind,:drainage,:watertbl,:wetland,:clay_pct,:sand_pct,:bd,:depth_class,:restr_type,"
        ":slope,:locsf)",
        comps,
    )
    stations = [
        ("3012216", "EDMONTON INTL A", 53.31, -113.58),
        ("3031092", "CALGARY INTL A", 51.12, -114.01),
    ]
    for cid, name, lat, lon in stations:
        con.execute(
            "INSERT INTO stations (climate_id, stn_id, name, province, lat, lon, elevation_m, "
            "dly_first_year, dly_last_year) VALUES (?,?,?,?,?,?,?,?,?)",
            (cid, 1, name, "AB", lat, lon, 700, 2012, 2026),
        )
        con.execute("INSERT INTO station_daily (climate_id, date, precip) VALUES (?,?,?)",
                    (cid, "2026-12-02", 0.0))
        for feature, value in {
            "gust_annual_max": 85.0, "gust_days_70": 3.0, "wet7_p99": 45.0,
            "recent14_percentile": 0.6, "freeze_thaw_days": 70.0, "snow_depth_max": 30.0,
        }.items():
            con.execute("INSERT INTO station_features VALUES (?,?,?,?,?)",
                        (cid, feature, value, 10, "2016-2025"))
        con.execute("INSERT INTO normals VALUES (?,?,?,?,?,?,?,?)",
                    (cid, name, lat, lon, 83, 13, 6.5, "1981-2010"))
    places = [
        ("1", "Edmonton", "AB", 53.55, -113.47, 1000000),
        ("2", "Calgary", "AB", 51.05, -114.07, 1300000),
        ("3", "Lakeview", "AB", 53.40, -113.50, 100),
        ("4", "Lakeview", "AB", 51.10, -114.10, 50),
        ("5", "Vancouver", "BC", 49.28, -123.12, 600000),
        ("6", "Summerside", "AB", 53.42, -113.47, 7976),
        ("7", "Summerside", "PE", 46.39, -63.79, 14829),
    ]
    for sid, name, prov, lat, lon, pop in places:
        cur = con.execute(
            "INSERT INTO places (source, source_id, name, name_norm, province, lat, lon, "
            "population) VALUES ('geonames',?,?,?,?,?,?,?)",
            (sid, name, normalize_name(name), prov, lat, lon, pop),
        )
        con.execute("INSERT INTO place_names VALUES (?,?)", (cur.lastrowid, normalize_name(name)))
    con.execute(
        "INSERT INTO ingest_runs (source_id, mode, started_at, finished_at, status) "
        "VALUES ('slc','run','2026-12-04T00:00:00+00:00','2026-12-04T00:01:00+00:00','loaded')"
    )
    con.commit()


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path, db_path=tmp_path / "test.db", request_delay_s=0)


@pytest.fixture
def seeded_con(settings):
    con = connect(settings.db_path)
    seed(con)
    yield con
    con.close()
