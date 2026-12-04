import sqlite3
import struct

import pytest
import shapely
from shapely.geometry import box

from soilrisk.ingest import slc
from soilrisk.ingest.csvutil import SchemaError
from soilrisk.store.db import connect, init_schema

POLYGONS = {
    1001: box(-114.0, 53.0, -113.0, 54.0),  # Alberta, has components
    1002: box(-105.0, 52.0, -104.0, 53.0),  # Saskatchewan components: dropped
    1003: box(-115.5, 55.0, -115.0, 55.5),  # no components, inside Alberta outline: kept
    1004: box(-122.5, 50.0, -122.0, 50.5),  # no components, outside: dropped
}

CMP = """OBJECTID,POLY_ID,CMP,PERCENT_,SLOPE,STONE,LOCSF,PROVINCE,SOIL_ID,CMP_ID
1,1001,1,70,B,N,U,AB,ABONE,100101
2,1001,2,30,-,U,L,AB,ABTWO,100102
3,1002,1,100,A,N,U,SK,SKONE,100201
"""
CRT = """OBJECTID,CMP_ID,CFRAG1,CFRAG2,DEPTH,RESTR_TYPE,AWHC
1,100101,A,A,2,-,4
2,100102,-,-,-,-,-
3,100201,A,A,5,-,4
"""
SNT = """OBJECTID,SOIL_ID,SOILNAME,KIND,WATERTBL,DRAINAGE,RESTR_TYPE
1,ABONE,ONE,M,YB,P,LI
2,ABTWO,TWO,N,-,-,-
3,SKONE,SKONE,M,NO,W,-
"""
SLT = """OBJECTID,SOIL_ID,LAYER_NO,UDEPTH,LDEPTH,TSAND,TSILT,TCLAY,BD,COFRAG,KSAT,ORGCARB
1,ABONE,1,0,20,-9,40,30,1.3,0,1,2
2,ABONE,2,20,100,-9,30,50,1.5,0,1,1
"""


def gpkg_blob(geom) -> bytes:
    return b"GP\x00\x01" + struct.pack("<i", 4269) + shapely.to_wkb(geom)


def make_files(d, snt=SNT):
    con = sqlite3.connect(d / slc.GPKG)
    con.executescript(
        "CREATE TABLE gpkg_spatial_ref_sys (srs_name TEXT, srs_id INTEGER PRIMARY KEY, "
        "organization TEXT, organization_coordsys_id INTEGER, definition TEXT);"
        "INSERT INTO gpkg_spatial_ref_sys VALUES ('NAD83', 4269, 'EPSG', 4269, '');"
        "CREATE TABLE gpkg_geometry_columns (table_name TEXT, column_name TEXT, "
        "geometry_type_name TEXT, srs_id INTEGER, z INTEGER, m INTEGER);"
        "INSERT INTO gpkg_geometry_columns VALUES ('ca_all_slc_v3r2','Shape','MULTIPOLYGON',"
        "4269,0,0);"
        "CREATE TABLE ca_all_slc_v3r2 (OBJECTID INTEGER, Shape BLOB, POLY_ID INTEGER);"
    )
    con.executemany("INSERT INTO ca_all_slc_v3r2 VALUES (?,?,?)",
                    [(i, gpkg_blob(g), pid) for i, (pid, g) in enumerate(POLYGONS.items())])
    con.commit()
    con.close()
    (d / slc.CMP).write_text(CMP)
    (d / slc.CRT).write_text(CRT)
    (d / slc.SNT).write_text(snt)
    (d / slc.SLT).write_text(SLT)


@pytest.fixture
def con(tmp_path):
    c = connect(tmp_path / "t.db")
    init_schema(c)
    yield c
    c.close()


def test_load_keeps_province_polygons_and_cleans_values(tmp_path, con):
    files = tmp_path / "files"
    files.mkdir()
    make_files(files)
    _, profile = slc.load(con, files, "AB")

    kept = dict(con.execute("SELECT poly_id, province FROM soil_polygons").fetchall())
    assert kept == {1001: "AB", 1003: None}
    assert profile["polygons_with_soil"] == 1 and profile["polygons_without_soil"] == 1

    one = con.execute("SELECT * FROM soil_component_features WHERE cmp=1").fetchone()
    assert one["drainage"] == "P" and one["watertbl"] == "YB" and one["restr_type"] == "LI"
    assert one["sand_pct"] is None  # -9 became NULL, not a number
    assert one["clay_pct"] == pytest.approx((30 * 20 + 50 * 80) / 100)
    assert one["depth_class"] == 2

    two = con.execute("SELECT * FROM soil_component_features WHERE cmp=2").fetchone()
    assert two["kind"] == "N" and two["drainage"] is None and two["slope"] is None
    assert two["depth_class"] is None
    assert profile["components_non_soil"] == 1


def test_layout_change_fails_and_keeps_previous_data(tmp_path, con):
    good = tmp_path / "good"
    good.mkdir()
    make_files(good)
    slc.load(con, good, "AB")

    bad = tmp_path / "bad"
    bad.mkdir()
    make_files(bad, snt=SNT.replace("DRAINAGE", "DRAIN_CLASS"))
    with pytest.raises(SchemaError):
        slc.load(con, bad, "AB")
    assert con.execute("SELECT count(*) FROM soil_component_features").fetchone()[0] == 2
