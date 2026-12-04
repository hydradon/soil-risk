"""Optional online geocoder (OpenStreetMap Nominatim). Off by default (docs/adr/0001).

Usage policy of the public Nominatim service: at most 1 request per second,
a User-Agent that names the application, no bulk use, and results must be
cached. Only the typed place name and province are sent.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import AbstractContextManager, nullcontext
from datetime import UTC, datetime, timedelta

import httpx

from soilrisk.places.normalize import PROVINCES, normalize_name, province_code
from soilrisk.store.db import transaction, utcnow


class GeocoderError(RuntimeError):
    pass


class NominatimGeocoder:
    min_interval_s = 1.0

    def __init__(self, url: str, user_agent: str, cache_days: int = 90,
                 client: httpx.Client | None = None):
        self.url = url
        self.cache_days = cache_days
        self.client = client or httpx.Client(headers={"User-Agent": user_agent}, timeout=20.0)
        self._lock = threading.Lock()
        self._last_call = 0.0

    @staticmethod
    def cache_key(name: str, province: str | None) -> str:
        return f"{normalize_name(name)}|{province or ''}"

    def _cached(self, con: sqlite3.Connection, key: str) -> list[dict] | None:
        row = con.execute(
            "SELECT result_json, fetched_at FROM geocode_cache WHERE query_norm=?", (key,)
        ).fetchone()
        if row is None:
            return None
        age = datetime.now(UTC) - datetime.fromisoformat(row["fetched_at"])
        if age > timedelta(days=self.cache_days):
            return None
        return json.loads(row["result_json"])

    def _call(self, name: str, province: str | None) -> list[dict]:
        query = name if province is None else f"{name}, {PROVINCES[province]}"
        params = {"q": query, "countrycodes": "ca", "format": "jsonv2", "addressdetails": 1,
                  "limit": 5, "featureType": "settlement"}
        with self._lock:
            wait = self.min_interval_s - (time.monotonic() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            try:
                response = self.client.get(self.url, params=params)
                response.raise_for_status()
                data = response.json()
            except (httpx.HTTPError, ValueError) as exc:
                raise GeocoderError(f"geocoder request failed: {exc}") from exc
            finally:
                self._last_call = time.monotonic()
        results = []
        for item in data:
            address = item.get("address") or {}
            prov = province_code(address.get("state") or address.get("province"))
            try:
                lat, lon = float(item["lat"]), float(item["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            results.append({
                "source_id": f"{item.get('osm_type', '')}:{item.get('osm_id', '')}",
                "name": item.get("name") or name,
                "province": prov,
                "lat": lat,
                "lon": lon,
            })
        if province:
            results = [r for r in results if r["province"] == province]
        return results

    def lookup(self, con: sqlite3.Connection, name: str, province: str | None,
               lock: AbstractContextManager | None = None) -> tuple[list[dict], bool]:
        """Return (results, from_cache). Stores answers in the cache and in places.

        `lock` guards the database. It is released during the online call.
        """
        lock = lock or nullcontext()
        key = self.cache_key(name, province)
        with lock:
            cached = self._cached(con, key)
        if cached is not None:
            return cached, True
        results = self._call(name, province)
        with lock:
            self._store(con, key, name, results)
        return results, False

    def _store(self, con: sqlite3.Connection, key: str, name: str, results: list[dict]) -> None:
        # One transaction: on any error (for example the database is busy with an
        # ingest) everything is rolled back and the connection is left clean.
        with transaction(con):
            con.execute(
                "INSERT INTO geocode_cache (query_norm, result_json, fetched_at) VALUES (?,?,?) "
                "ON CONFLICT(query_norm) DO UPDATE SET result_json=excluded.result_json, "
                "fetched_at=excluded.fetched_at",
                (key, json.dumps(results), utcnow()),
            )
            for r in results:
                cur = con.execute(
                    "INSERT INTO places (source, source_id, name, name_norm, province, lat, "
                    "lon, population) VALUES ('nominatim',?,?,?,?,?,?,NULL) "
                    "ON CONFLICT(source, source_id) DO UPDATE SET lat=excluded.lat, "
                    "lon=excluded.lon RETURNING id",
                    (r["source_id"], r["name"], normalize_name(r["name"]), r["province"],
                     r["lat"], r["lon"]),
                )
                place_id = cur.fetchone()[0]
                con.executemany(
                    "INSERT OR IGNORE INTO place_names (place_id, name_norm) VALUES (?, ?)",
                    [(place_id, normalize_name(r["name"])), (place_id, normalize_name(name))],
                )
