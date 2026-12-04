"""Load the ECCC station inventory CSV (stations inside the configured area)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from soilrisk.ingest.csvutil import SchemaError, read_dicts
from soilrisk.store.db import transaction

# A new list must keep at least this share of the stored stations.
MIN_KEEP_SHARE = 0.8

COLUMNS = [
    "Name", "Province", "Climate ID", "Station ID", "Latitude (Decimal Degrees)",
    "Longitude (Decimal Degrees)", "Elevation (m)", "DLY First Year", "DLY Last Year",
]
# The file starts with a date line and two disclaimer lines before the header.
HEADER_SKIP = 3

PROVINCE_CODES = {
    "ALBERTA": "AB", "BRITISH COLUMBIA": "BC", "MANITOBA": "MB", "NEW BRUNSWICK": "NB",
    "NEWFOUNDLAND": "NL", "NEWFOUNDLAND AND LABRADOR": "NL", "NORTHWEST TERRITORIES": "NT",
    "NOVA SCOTIA": "NS", "NUNAVUT": "NU", "ONTARIO": "ON", "PRINCE EDWARD ISLAND": "PE",
    "QUEBEC": "QC", "SASKATCHEWAN": "SK", "YUKON TERRITORY": "YT", "YUKON": "YT",
}


def _float(value: str) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _year(value: str) -> int | None:
    return int(value) if value and value.strip().isdigit() else None


def load(
    con: sqlite3.Connection, path: Path, bbox: tuple[float, float, float, float],
    force: bool = False,
) -> tuple[int, dict]:
    """`force` allows a list much smaller than the stored one (not an empty one)."""
    min_x, min_y, max_x, max_y = bbox
    stations: dict[str, dict] = {}
    total = no_coords = duplicates = 0
    for row in read_dicts(path, COLUMNS, skip_lines=HEADER_SKIP):
        total += 1
        lat = _float(row["Latitude (Decimal Degrees)"])
        lon = _float(row["Longitude (Decimal Degrees)"])
        if lat is None or lon is None:
            no_coords += 1
            continue
        if not (min_x <= lon <= max_x and min_y <= lat <= max_y):
            continue
        climate_id = row["Climate ID"].strip()
        rec = {
            "climate_id": climate_id,
            "stn_id": _year(row["Station ID"]),
            "name": row["Name"].strip(),
            "province": PROVINCE_CODES.get(row["Province"].strip().upper()),
            "lat": lat,
            "lon": lon,
            "elevation_m": _float(row["Elevation (m)"]),
            "dly_first_year": _year(row["DLY First Year"]),
            "dly_last_year": _year(row["DLY Last Year"]),
        }
        if climate_id in stations:
            duplicates += 1
            # Keep the record with the most recent daily data.
            if (rec["dly_last_year"] or 0) <= (stations[climate_id]["dly_last_year"] or 0):
                continue
        stations[climate_id] = rec

    # Do not replace a good station list with an empty or much smaller one.
    stored = con.execute("SELECT count(*) FROM stations").fetchone()[0]
    if not stations:
        raise SchemaError("no stations with coordinates inside the area; keeping the old list")
    if stored and len(stations) < MIN_KEEP_SHARE * stored and not force:
        raise SchemaError(
            f"new station list has {len(stations)} stations in the area, much fewer than the "
            f"{stored} stored now; keeping the old list. Check the downloaded file. If it is "
            f"correct, run: soilrisk ingest run --source eccc_stations --force"
        )

    with transaction(con):
        con.execute("DELETE FROM stations")
        con.executemany(
            "INSERT INTO stations (climate_id, stn_id, name, province, lat, lon, elevation_m, "
            "dly_first_year, dly_last_year) VALUES (:climate_id,:stn_id,:name,:province,:lat,"
            ":lon,:elevation_m,:dly_first_year,:dly_last_year)",
            list(stations.values()),
        )
    profile = {
        "rows_in_file": total,
        "rows_without_coordinates": no_coords,
        "duplicate_climate_ids": duplicates,
        "stations_in_area": len(stations),
        "stations_with_daily_data": sum(1 for s in stations.values() if s["dly_last_year"]),
    }
    return len(stations), profile
