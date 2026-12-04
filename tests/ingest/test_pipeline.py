from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
import respx

from soilrisk.ingest import pipeline, runs
from soilrisk.ingest.http import Fetcher, RemoteInfo
from soilrisk.ingest.sources import SOURCES, register_sources
from soilrisk.store.db import connect, init_schema

URL = SOURCES["eccc_stations"].files["station_inventory.csv"]
HEADER = (
    "Modified Date: 2026-11-17 23:31 UTC\n\"Disclaimer 1\"\n\"Disclaimer 2\"\n"
    '"Name","Province","Climate ID","Station ID","WMO ID","TC ID","Latitude (Decimal Degrees)",'
    '"Longitude (Decimal Degrees)","Latitude","Longitude","Elevation (m)","First Year",'
    '"Last Year","HLY First Year","HLY Last Year","DLY First Year","DLY Last Year",'
    '"MLY First Year","MLY Last Year"\n'
)
GOOD = HEADER + (
    '"EDMONTON INTL A","ALBERTA","3012216","50149","","","53.31","-113.58","","","723",'
    '"2012","2026","","","2012","2026","",""\n'
    '"VANCOUVER","BRITISH COLUMBIA","1108447","1","","","49.2","-123.2","","","4",'
    '"1990","2026","","","1990","2026","",""\n'
    '"NO COORDS","ALBERTA","3000000","2","","","","","","","",'
    '"1990","2026","","","1990","2026","",""\n'
)
BROKEN = GOOD.replace('"Climate ID"', '"Climate Identifier"')


@pytest.fixture
def env(settings):
    con = connect(settings.db_path)
    init_schema(con)
    register_sources(con)
    fetcher = Fetcher("test-agent", delay_s=0)
    yield con, settings, fetcher
    fetcher.close()
    con.close()


def run(env, force=False):
    con, settings, fetcher = env
    [o] = pipeline.run(con, settings, fetcher, date(2026, 12, 4), ["eccc_stations"], force)
    return o


def stations(con):
    return [r[0] for r in con.execute("SELECT climate_id FROM stations ORDER BY 1")]


@respx.mock
def test_load_skip_fail_and_same_content(env):
    con, settings, fetcher = env
    head = respx.head(URL)
    get = respx.get(URL)

    # 1. First run downloads and loads.
    head.mock(return_value=httpx.Response(200, headers={"ETag": '"a"'}))
    get.mock(return_value=httpx.Response(200, text=GOOD, headers={"ETag": '"a"'}))
    o = run(env)
    assert o.status == "loaded"
    assert stations(con) == ["3012216"]  # outside the area and no coordinates are left out
    assert o.profile["rows_without_coordinates"] == 1

    # 2. Same ETag: no download.
    downloads_before = get.call_count
    o = run(env)
    assert o.status == "unchanged" and "ETag unchanged" in o.reason
    assert get.call_count == downloads_before

    # 3. New ETag but the file layout changed: the run fails, old data stays.
    head.mock(return_value=httpx.Response(200, headers={"ETag": '"b"'}))
    get.mock(return_value=httpx.Response(200, text=BROKEN, headers={"ETag": '"b"'}))
    o = run(env)
    assert o.status == "failed" and "Climate ID" in o.reason
    assert stations(con) == ["3012216"]

    # 4. The failed file was not recorded, so a check still says a download is needed.
    [c] = pipeline.check(con, settings, fetcher, date(2026, 12, 4), ["eccc_stations"])
    assert c.status == "needed"

    # 5. New ETag, same content as before: downloaded, compared, not reloaded.
    head.mock(return_value=httpx.Response(200, headers={"ETag": '"c"'}))
    get.mock(return_value=httpx.Response(200, text=GOOD, headers={"ETag": '"c"'}))
    o = run(env)
    assert o.status == "unchanged" and "content is the same" in o.reason
    statuses = [r[0] for r in con.execute(
        "SELECT status FROM ingest_runs WHERE mode='run' ORDER BY id")]
    assert statuses == ["loaded", "unchanged", "failed", "unchanged"]


@pytest.mark.parametrize("last,remote,changed", [
    (None, RemoteInfo(URL, '"a"', None, 10), True),
    ({"etag": '"a"', "last_modified": None, "content_length": 10},
     RemoteInfo(URL, '"a"', None, 10), False),
    ({"etag": '"a"', "last_modified": None, "content_length": 10},
     RemoteInfo(URL, '"b"', None, 10), True),
    ({"etag": None, "last_modified": "Mon", "content_length": 10},
     RemoteInfo(URL, None, "Mon", 10), False),
    ({"etag": None, "last_modified": "Mon", "content_length": 10},
     RemoteInfo(URL, None, "Mon", 11), True),
    ({"etag": None, "last_modified": None, "content_length": 10},
     RemoteInfo(URL, None, None, 10), True),  # no headers: compare the hash after download
])
def test_compare_remote(last, remote, changed):
    assert runs.compare_remote(last, remote)[0] is changed


def _station(con, cid, last_year, rows=(), attempted=None):
    from soilrisk.ingest.eccc_climate import log_fetch

    con.execute("INSERT INTO stations (climate_id, name, lat, lon, dly_last_year) "
                "VALUES (?,?,53,-113,?)", (cid, cid, last_year))
    for day, precip in rows:
        con.execute("INSERT INTO station_daily (climate_id, date, precip) VALUES (?,?,?)",
                    (cid, day, precip))
    if attempted:
        log_fetch(con, cid, len(rows), attempted)


def test_daily_plan(env):
    from soilrisk.ingest.eccc_climate import plan_daily

    con, _, _ = env
    now = datetime(2026, 12, 4, 12, tzinfo=UTC)
    _station(con, "A", 2026, [("2026-12-03", 1.0)], attempted=now - timedelta(hours=3))
    _station(con, "B", 2026, [("2026-11-01", 1.0)], attempted=now - timedelta(days=2))
    _station(con, "C", 2019, [("2019-12-31", 1.0)], attempted=now - timedelta(days=2))
    _station(con, "D", 2026)
    # E: empty rows up to yesterday, last real value on 2026-10-05.
    _station(con, "E", 2026, [("2026-10-05", 2.0), ("2026-12-03", None)],
             attempted=now - timedelta(days=1))
    plans, skipped = plan_daily(con, date(2026, 12, 4), 10, now)
    assert {p.climate_id: p.start.isoformat() for p in plans} == {
        "B": "2026-10-18",  # 14 days before its last value
        "D": "2016-01-01",  # never fetched: whole window
        "E": "2026-10-04",  # gap: back to 60 days before the last row
    }
    assert skipped == 2  # A fetched 3 hours ago; C closed in 2019


def test_daily_plan_keeps_fetching_in_january(env):
    from soilrisk.ingest.eccc_climate import plan_daily

    con, _, _ = env
    # The station list still says 2026 in January 2027. The station is active.
    _station(con, "A", 2026, [("2026-12-31", 1.0)])
    plans, _ = plan_daily(con, date(2027, 1, 10), 10, datetime(2027, 1, 10, tzinfo=UTC))
    assert [p.climate_id for p in plans] == ["A"]


@respx.mock
def test_station_list_is_not_replaced_by_an_empty_one(env):
    con, _, _ = env
    respx.head(URL).mock(return_value=httpx.Response(200, headers={"ETag": '"a"'}))
    respx.get(URL).mock(return_value=httpx.Response(200, text=GOOD, headers={"ETag": '"a"'}))
    assert run(env).status == "loaded"
    respx.head(URL).mock(return_value=httpx.Response(200, headers={"ETag": '"b"'}))
    respx.get(URL).mock(return_value=httpx.Response(200, text=HEADER, headers={"ETag": '"b"'}))
    o = run(env)
    assert o.status == "failed" and "keeping the old list" in o.reason
    assert stations(con) == ["3012216"]
    # Even with --force, an empty list is never accepted.
    assert run(env, force=True).status == "failed"
    assert stations(con) == ["3012216"]


def test_force_accepts_a_much_smaller_station_list(env):
    from soilrisk.ingest import eccc_stations

    con, settings, _ = env
    for i in range(10):
        con.execute("INSERT INTO stations (climate_id, name, lat, lon) VALUES (?,?,53,-113)",
                    (f"OLD{i}", "old"))
    con.commit()
    path = settings.data_dir / "inv.csv"
    path.write_text(GOOD)
    with pytest.raises(Exception, match="much fewer"):
        eccc_stations.load(con, path, settings.station_bbox)
    eccc_stations.load(con, path, settings.station_bbox, force=True)
    assert stations(con) == ["3012216"]


def test_station_with_no_rows_waits_before_asking_again(env):
    from soilrisk.ingest.eccc_climate import plan_daily

    con, _, _ = env
    now = datetime(2026, 12, 4, 12, tzinfo=UTC)
    _station(con, "Z", 2026, [], attempted=now - timedelta(days=3))  # API had no rows
    plans, skipped = plan_daily(con, date(2026, 12, 4), 10, now)
    assert plans == [] and skipped == 1
    plans, _ = plan_daily(con, date(2026, 12, 4), 10, now + timedelta(days=30))
    assert [p.climate_id for p in plans] == ["Z"]


def test_normals_age_counts_from_the_last_real_load(env):
    con, settings, fetcher = env
    old = (datetime.now(UTC) - timedelta(days=400)).isoformat()
    recent = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    con.execute("INSERT INTO ingest_runs (source_id, mode, started_at, finished_at, status) "
                "VALUES ('eccc_normals','run',?,?,'loaded')", (old, old))
    con.execute("INSERT INTO ingest_runs (source_id, mode, started_at, finished_at, status) "
                "VALUES ('eccc_normals','run',?,?,'unchanged')", (recent, recent))
    con.commit()
    [c] = pipeline.check(con, settings, fetcher, date.today(), ["eccc_normals"])
    assert c.status == "needed" and "400 days" in c.reason
