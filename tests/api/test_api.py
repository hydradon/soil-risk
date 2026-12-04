import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from soilrisk.api.main import create_app
from soilrisk.places.geocoder import NominatimGeocoder
from soilrisk.service import RiskService
from soilrisk.store.db import connect, init_schema
from tests.conftest import TODAY, seed

GEOCODER_URL = "https://geocoder.test/search"


def client_for(con, settings, geocoder=None):
    service = RiskService(con, settings, geocoder=geocoder, today=TODAY)
    return TestClient(create_app(service))


@pytest.fixture
def client(seeded_con, settings):
    with client_for(seeded_con, settings) as c:
        yield c


def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["soil_polygons"] == 4
    assert "gust_annual_max" in body["weather_features"]
    assert body["geocoder_enabled"] is False


def test_risk_by_coordinates(client):
    r = client.get("/risk", params={"lat": 53.55, "lon": -113.49})
    assert r.status_code == 200
    body = r.json()
    assert 0 <= body["score"] <= 1
    assert body["model_version"] == "rules-v1"
    assert body["location"]["resolved_from"] == "coordinates"
    assert body["location"]["soil_polygon_id"] == 727014
    assert {f["group"] for f in body["factors"]} == {"soil", "weather"}
    gust = next(f for f in body["factors"] if f["name"] == "gust_annual_max")
    assert gust["stations"][0]["name"] == "EDMONTON INTL A"
    assert body["freshness"]["climate_data_through"] == "2026-12-02"
    assert any("not a probability" in w for w in body["warnings"])
    assert {s["id"] for s in body["sources"]} == {"slc", "eccc_daily", "eccc_normals"}
    assert body["worst_soil_component"]["soil_name"] == "KEG"


def test_risk_by_city(client):
    by_city = client.get("/risk", params={"city": "calgary", "province": "Alberta"}).json()
    assert by_city["location"]["resolved_from"] == "gazetteer"
    assert by_city["location"]["place"] == {"name": "Calgary", "province": "AB"}
    assert any(s["id"] == "geonames" for s in by_city["sources"])
    by_point = client.get("/risk", params={"lat": 51.05, "lon": -114.07}).json()
    assert by_city["score"] == by_point["score"]


def test_ambiguous_city_warns_and_uses_largest(client):
    body = client.get("/risk", params={"city": "Lakeview"}).json()
    assert body["location"]["lat"] == 53.40  # population 100 beats population 50
    assert any("matched 2 places" in w for w in body["warnings"])


def test_name_in_two_provinces_prefers_covered_province(client):
    body = client.get("/risk", params={"city": "Summerside"}).json()
    assert body["location"]["place"] == {"name": "Summerside", "province": "AB"}
    assert any("Summerside (PE" in w for w in body["warnings"])
    r = client.get("/risk", params={"city": "Summerside", "province": "PE"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "OUT_OF_COVERAGE"


def test_polygon_without_soil_uses_weather_only(client):
    body = client.get("/risk", params={"lat": 51.35, "lon": -115.2}).json()
    assert body["location"]["soil_data_available"] is False
    assert body["sub_scores"]["soil"] is None
    w = body["sub_scores"]["weather"]
    assert body["score"] == pytest.approx(0.7 * w + 0.3 * w * w, abs=0.002)
    assert any("No soil data" in w for w in body["warnings"])
    assert any("far away" in w for w in body["warnings"])
    assert body["confidence"] == "low"


def test_no_soil_and_no_station_is_no_data(client):
    r = client.get("/risk", params={"lat": 58.2, "lon": -117.7})
    assert r.status_code == 422 and r.json()["error"]["code"] == "NO_DATA"


@pytest.mark.parametrize("params,status,code", [
    ({"lat": 49.28, "lon": -123.12}, 422, "OUT_OF_COVERAGE"),
    ({"city": "Vancouver"}, 422, "OUT_OF_COVERAGE"),
    ({"city": "Atlantis"}, 404, "CITY_NOT_FOUND"),
    ({"city": "Calgary", "province": "Narnia"}, 422, "UNKNOWN_PROVINCE"),
    ({"city": "Calgary", "lat": 51, "lon": -114}, 400, "BAD_REQUEST"),
    ({}, 400, "BAD_REQUEST"),
    ({"lat": 51}, 400, "BAD_REQUEST"),
    ({"lat": 51, "lon": -114, "province": "AB"}, 400, "BAD_REQUEST"),
    ({"lat": 95, "lon": -114}, 422, "INVALID_COORDINATES"),
    ({"lat": "abc", "lon": -114}, 422, "INVALID_PARAMETER"),
    ({"city": "  "}, 422, "INVALID_PARAMETER"),
    ({"city": "!!"}, 422, "INVALID_PARAMETER"),
])
def test_errors(client, params, status, code):
    r = client.get("/risk", params=params)
    assert r.status_code == status
    assert r.json()["error"]["code"] == code


def test_empty_database_is_not_ready_then_reloads_after_ingest(settings):
    con = connect(settings.db_path)
    init_schema(con)
    with client_for(con, settings) as c:
        assert c.get("/health").json()["status"] == "not_ready"
        r = c.get("/risk", params={"lat": 53.5, "lon": -113.5})
        assert r.status_code == 503 and r.json()["error"]["code"] == "NOT_READY"
        r = c.get("/risk", params={"city": "Calgary"})
        assert r.status_code == 503 and r.json()["error"]["code"] == "NOT_READY"
        # An ingest loads data while the server runs; no restart is needed.
        seed(con)
        assert c.get("/health").json()["status"] == "ok"
        assert c.get("/risk", params={"lat": 53.5, "lon": -113.5}).status_code == 200


def test_alberta_polygon_reaching_past_60_north_refuses_points_outside(seeded_con, settings):
    import shapely
    from shapely.geometry import box
    tall = box(-114.0, 53.3, -113.0, 61.0)  # all components are Alberta soils
    seeded_con.execute("UPDATE soil_polygons SET geom_wkb=? WHERE poly_id=727014",
                       (shapely.to_wkb(tall),))
    seeded_con.commit()
    with client_for(seeded_con, settings) as c:
        assert c.get("/risk", params={"lat": 53.5, "lon": -113.5}).status_code == 200
        r = c.get("/risk", params={"lat": 60.5, "lon": -113.5})  # Northwest Territories
        assert r.status_code == 422 and r.json()["error"]["code"] == "OUT_OF_COVERAGE"


def test_reload_happens_when_runs_finish_out_of_order(seeded_con, settings):
    service = RiskService(seeded_con, settings, today=TODAY)
    before = service._version
    # A later-started run already finished; an earlier-started run finishes now.
    seeded_con.execute("INSERT INTO ingest_runs (id, source_id, mode, started_at, status) "
                       "VALUES (100, 'eccc_daily', 'run', 'x', 'loaded')")
    seeded_con.commit()
    service.health()
    after_first = service._version
    seeded_con.execute("INSERT INTO ingest_runs (id, source_id, mode, started_at, status) "
                       "VALUES (50, 'slc', 'run', 'x', 'loaded')")
    seeded_con.commit()
    service.health()
    assert before != after_first != service._version


def test_border_polygon_refuses_points_in_the_other_province(seeded_con, settings):
    # Make the Calgary polygon cross into "SK" and stretch it east past 110 W.
    import shapely
    from shapely.geometry import box
    wide = box(-114.5, 50.8, -109.0, 51.3)
    seeded_con.execute("UPDATE soil_polygons SET geom_wkb=? WHERE poly_id=798005",
                       (shapely.to_wkb(wide),))
    seeded_con.execute("INSERT INTO soil_components (poly_id, cmp, cmp_id, soil_id, percent, "
                       "province) VALUES (798005, 9, 'x', 'SKX', 10, 'SK')")
    seeded_con.commit()
    with client_for(seeded_con, settings) as c:
        assert c.get("/risk", params={"lat": 51.0, "lon": -114.0}).status_code == 200
        r = c.get("/risk", params={"lat": 51.0, "lon": -109.5})
        assert r.status_code == 422 and r.json()["error"]["code"] == "OUT_OF_COVERAGE"


def test_sources(client):
    body = client.get("/sources").json()
    slc = next(s for s in body if s["id"] == "slc")
    assert "Open Government Licence" in slc["licence"]
    assert slc["last_loaded"] is not None


@respx.mock
def test_geocoder_is_called_once_then_cached(seeded_con, settings):
    route = respx.get(GEOCODER_URL).mock(return_value=httpx.Response(200, json=[{
        "lat": "53.63", "lon": "-113.63", "name": "Tinyville", "osm_type": "node",
        "osm_id": 42, "address": {"state": "Alberta"},
    }]))
    geocoder = NominatimGeocoder(GEOCODER_URL, "test-agent")
    geocoder.min_interval_s = 0
    with client_for(seeded_con, settings, geocoder) as c:
        first = c.get("/risk", params={"city": "Tinyville", "province": "AB"}).json()
        second = c.get("/risk", params={"city": "Tinyville", "province": "AB"}).json()
    assert route.call_count == 1
    assert first["location"]["resolved_from"] == "geocoder"
    assert second["location"]["resolved_from"] == "geocoder_cache"
    assert any(s["id"] == "nominatim" for s in first["sources"])
    # Only the name and province were sent.
    sent = route.calls[0].request.url.params
    assert sent["q"] == "Tinyville, Alberta" and sent["countrycodes"] == "ca"


@respx.mock
def test_geocoder_failure_is_502(seeded_con, settings):
    respx.get(GEOCODER_URL).mock(return_value=httpx.Response(503))
    geocoder = NominatimGeocoder(GEOCODER_URL, "test-agent")
    geocoder.min_interval_s = 0
    with client_for(seeded_con, settings, geocoder) as c:
        r = c.get("/risk", params={"city": "Nowhereville"})
    assert r.status_code == 502 and r.json()["error"]["code"] == "GEOCODER_FAILED"


@respx.mock
def test_geocoder_empty_answer_is_cached_as_not_found(seeded_con, settings):
    route = respx.get(GEOCODER_URL).mock(return_value=httpx.Response(200, json=[]))
    geocoder = NominatimGeocoder(GEOCODER_URL, "test-agent")
    geocoder.min_interval_s = 0
    with client_for(seeded_con, settings, geocoder) as c:
        assert c.get("/risk", params={"city": "Nowhereville"}).status_code == 404
        assert c.get("/risk", params={"city": "Nowhereville"}).status_code == 404
    assert route.call_count == 1
