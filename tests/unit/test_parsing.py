import struct
from datetime import date, timedelta

import pytest
import shapely
from shapely.geometry import box

from soilrisk.geo.gpkg import GeoPackageError, gpkg_blob_srs_id, gpkg_blob_to_wkb
from soilrisk.ingest.csvutil import SchemaError
from soilrisk.ingest.eccc_climate import DAILY_COLUMNS, parse_daily_csv
from soilrisk.places.normalize import normalize_name, province_code
from soilrisk.scoring import codes
from soilrisk.transform.soil import layer_texture
from soilrisk.transform.weather import station_features


def gpkg_blob(geom, envelope: bool) -> bytes:
    flags = 0b01 | ((1 << 1) if envelope else 0)  # little endian, optional xy envelope
    header = b"GP" + bytes([0, flags]) + struct.pack("<i", 4269)
    if envelope:
        header += struct.pack("<4d", *geom.bounds)
    return header + shapely.to_wkb(geom)


@pytest.mark.parametrize("envelope", [False, True])
def test_gpkg_blob_round_trip(envelope):
    geom = box(-114, 53, -113, 54)
    blob = gpkg_blob(geom, envelope)
    assert shapely.from_wkb(gpkg_blob_to_wkb(blob)).equals(geom)
    assert gpkg_blob_srs_id(blob) == 4269


def test_gpkg_blob_rejects_other_data():
    with pytest.raises(GeoPackageError):
        gpkg_blob_to_wkb(b"XX\x00\x01\x00\x00\x00\x00")


def test_clean_codes():
    assert codes.clean_number("-9") is None
    assert codes.clean_number("-9.0000") is None
    assert codes.clean_number("-") is None
    assert codes.clean_number("12.5") == 12.5
    assert codes.clean_text(" ") is None and codes.clean_text("-") is None
    assert codes.is_wetland("B14") and codes.is_wetland("F13")
    assert not codes.is_wetland("M") and not codes.is_wetland("S")


def test_layer_texture_skips_organic_layers_and_missing_values():
    layers = [
        {"udepth": -5, "ldepth": 0, "tclay": None, "tsand": None, "bd": 0.1},  # organic layer
        {"udepth": 0, "ldepth": 20, "tclay": 20.0, "tsand": 50.0, "bd": 1.3},
        {"udepth": 20, "ldepth": 60, "tclay": 50.0, "tsand": None, "bd": 1.5},
        {"udepth": 60, "ldepth": 150, "tclay": 30.0, "tsand": 40.0, "bd": None},
    ]
    t = layer_texture(layers)
    # clay: (20*20 + 50*40 + 30*40) / 100 = 36
    assert t["clay"] == pytest.approx(36.0)
    # sand: only layers 0-20 and 60-100 have it: (50*20 + 40*40) / 60
    assert t["sand"] == pytest.approx((50 * 20 + 40 * 40) / 60)
    assert t["bd"] == pytest.approx((1.3 * 20 + 1.5 * 40) / 60)


def _csv(rows: list[dict]) -> str:
    header = ",".join(["x", "y", *DAILY_COLUMNS])
    lines = [header]
    for r in rows:
        lines.append(",".join(["0", "0"] + [str(r.get(c, "")) for c in DAILY_COLUMNS]))
    return "\n".join(lines)


def test_daily_csv_flags():
    text = _csv([
        {"LOCAL_DATE": "2024-01-01 00:00:00", "CLIMATE_IDENTIFIER": "1",
         "TOTAL_PRECIPITATION": "", "TOTAL_PRECIPITATION_FLAG": "T",
         "MAX_TEMPERATURE": "5", "MAX_TEMPERATURE_FLAG": "M", "SPEED_MAX_GUST": "44"},
    ])
    [row] = parse_daily_csv(text)
    assert row["date"] == "2024-01-01"
    assert row["precip"] == 0.0 and row["precip_flag"] == "T"  # trace counts as 0
    assert row["tmax"] is None and row["tmax_flag"] == "M"  # missing stays missing
    assert row["gust_kmh"] == 44.0
    assert row["tmin"] is None  # empty is missing, never 0


def test_daily_csv_layout_change_is_rejected():
    with pytest.raises(SchemaError):
        parse_daily_csv("LOCAL_DATE,CLIMATE_IDENTIFIER\n2024-01-01,1\n")


def _year_rows(year, tmax, tmin, precip=1.0, gust=None, snow=None, keep=lambda d: True):
    d, out = date(year, 1, 1), []
    while d.year == year:
        if keep(d):
            out.append({"date": d.isoformat(), "tmax": tmax, "tmin": tmin, "precip": precip,
                        "snow_on_ground": snow, "gust_kmh": gust})
        d += timedelta(days=1)
    return out


def test_station_features_use_only_complete_years():
    rows = []
    for y in (2020, 2021, 2022):
        rows += _year_rows(y, 5.0, -5.0, gust=75.0, snow=40.0)
    # 2023 has only half the days: it must be left out.
    rows += _year_rows(2023, 5.0, -5.0, gust=200.0, snow=200.0, keep=lambda d: d.month <= 6)
    feats = station_features(rows, date(2026, 12, 4), 2020, 2023)
    assert feats["freeze_thaw_days"][1] == 3
    assert feats["freeze_thaw_days"][0] == pytest.approx(365.33, abs=1)
    assert feats["gust_annual_max"][0] == 75.0  # the 200 km/h half year is not used
    assert feats["gust_days_70"][0] == pytest.approx(365.33, abs=1)
    assert feats["snow_depth_max"][0] == 40.0
    assert feats["wet7_p99"][0] == pytest.approx(7.0)


def test_station_features_need_three_years():
    rows = _year_rows(2020, 5.0, -5.0) + _year_rows(2021, 5.0, -5.0)
    assert station_features(rows, date(2026, 12, 4), 2020, 2021) == {}


def test_gust_years_need_gust_reports():
    rows = []
    for y in (2020, 2021, 2022):
        rows += _year_rows(y, 5.0, -5.0, gust=None)  # station runs but gives no gusts
    assert "gust_annual_max" not in station_features(rows, date(2026, 12, 4), 2020, 2022)


def test_recent_rain_is_compared_with_the_same_season():
    # Wet summers (10 mm/day), dry winters (1 mm/day). The last 14 days of
    # November 2026 had 2 mm/day: low for the year, but high for the season.
    def precip(d):
        return 10.0 if 5 <= d.month <= 9 else 1.0

    rows = []
    for y in (2022, 2023, 2024, 2025):
        d = date(y, 1, 1)
        while d.year == y:
            rows.append({"date": d.isoformat(), "tmax": 5.0, "tmin": -5.0,
                         "precip": precip(d), "snow_on_ground": None, "gust_kmh": None})
            d += timedelta(days=1)
    d = date(2026, 11, 18)
    while d <= date(2026, 12, 1):
        rows.append({"date": d.isoformat(), "tmax": 5.0, "tmin": -5.0, "precip": 2.0,
                     "snow_on_ground": None, "gust_kmh": None})
        d += timedelta(days=1)
    feats = station_features(rows, date(2026, 12, 4), 2022, 2025)
    assert feats["recent14_percentile"][0] == 1.0
    assert feats["recent14_percentile"][2] == "2026-11-18 to 2026-12-01"


def test_names_and_provinces():
    assert normalize_name("St. Albert") == "saint albert"
    assert normalize_name("Saint-Albert") == "saint albert"
    assert normalize_name("Lac La Biche") == "lac la biche"
    assert normalize_name("Montréal") == "montreal"
    assert normalize_name("Fort McMurray") == normalize_name("Ft. McMurray")
    assert province_code("ab") == "AB" and province_code("Alberta") == "AB"
    assert province_code("British Columbia") == "BC" and province_code("Narnia") is None
