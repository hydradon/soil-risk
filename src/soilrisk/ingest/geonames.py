"""Load populated places in Canada from the GeoNames CA.zip dump."""

from __future__ import annotations

import io
import math
import sqlite3
import zipfile
from collections import Counter
from pathlib import Path

from soilrisk.ingest.csvutil import SchemaError
from soilrisk.places.normalize import normalize_name
from soilrisk.store.db import transaction

# GeoNames admin1 codes for Canada (from admin1CodesASCII.txt).
ADMIN1 = {
    "01": "AB", "02": "BC", "03": "MB", "04": "NB", "05": "NL", "07": "NS", "08": "ON",
    "09": "PE", "10": "QC", "11": "SK", "12": "YT", "13": "NT", "14": "NU",
}
N_COLUMNS = 19
# Historical, abandoned or destroyed places are left out.
SKIP_CODES = {"PPLH", "PPLQ", "PPLW", "PPLCH"}
MIN_ALT_NAME_LEN = 3
DUPLICATE_KM = 2.0


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def parse(zip_path: Path) -> tuple[list[dict], dict]:
    with zipfile.ZipFile(zip_path) as z:
        text = z.read("CA.txt").decode("utf-8")
    places: list[dict] = []
    bad_rows = 0
    for line in io.StringIO(text):
        cols = line.rstrip("\n").split("\t")
        if len(cols) != N_COLUMNS:
            bad_rows += 1
            continue
        if cols[6] != "P" or cols[7] in SKIP_CODES:
            continue
        name = cols[1].strip()
        names = {normalize_name(name), normalize_name(cols[2])}
        for alt in cols[3].split(","):
            alt = alt.strip()
            if len(alt) >= MIN_ALT_NAME_LEN and not alt.startswith("http"):
                names.add(normalize_name(alt))
        names.discard("")
        places.append(
            {
                "source_id": cols[0],
                "name": name,
                "name_norm": normalize_name(name),
                "province": ADMIN1.get(cols[10]),
                "lat": float(cols[4]),
                "lon": float(cols[5]),
                "population": int(cols[14]) if cols[14].isdigit() else 0,
                "names": names,
            }
        )
    if bad_rows > 100 or not places:
        raise SchemaError(f"GeoNames file layout changed: {bad_rows} rows without "
                          f"{N_COLUMNS} columns")
    return places, {"bad_rows": bad_rows}


def dedupe(places: list[dict]) -> tuple[list[dict], int]:
    """Drop entries with the same name and province within 2 km; keep the larger population."""
    places = sorted(places, key=lambda p: -p["population"])
    kept: dict[tuple[str, str | None], list[dict]] = {}
    removed = 0
    for p in places:
        key = (p["name_norm"], p["province"])
        group = kept.setdefault(key, [])
        if any(_km((p["lat"], p["lon"]), (q["lat"], q["lon"])) < DUPLICATE_KM for q in group):
            removed += 1
            continue
        group.append(p)
    return [p for group in kept.values() for p in group], removed


def load(con: sqlite3.Connection, zip_path: Path) -> tuple[int, dict]:
    places, profile = parse(zip_path)
    places, removed = dedupe(places)
    with transaction(con):
        con.execute("DELETE FROM places WHERE source='geonames'")
        for p in places:
            cur = con.execute(
                "INSERT INTO places (source, source_id, name, name_norm, province, lat, lon, "
                "population) VALUES ('geonames',?,?,?,?,?,?,?)",
                (p["source_id"], p["name"], p["name_norm"], p["province"], p["lat"], p["lon"],
                 p["population"]),
            )
            con.executemany(
                "INSERT OR IGNORE INTO place_names (place_id, name_norm) VALUES (?, ?)",
                [(cur.lastrowid, n) for n in p["names"]],
            )
    profile.update(
        {
            "places": len(places),
            "duplicates_removed": removed,
            "places_per_province": dict(Counter(p["province"] for p in places)),
        }
    )
    return len(places), profile
