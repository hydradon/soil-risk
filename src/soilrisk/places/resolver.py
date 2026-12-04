"""Turn a city name (and optional province) into a location.

Order: the local city list first; then, only if turned on, the online
geocoder, whose answers are saved locally (docs/adr/0001).
"""

from __future__ import annotations

import sqlite3
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field

from soilrisk.places.geocoder import NominatimGeocoder
from soilrisk.places.normalize import normalize_name, province_code

MAX_LISTED = 5


class PlaceNotFound(LookupError):
    pass


class UnknownProvince(ValueError):
    pass


class InvalidName(ValueError):
    pass


@dataclass
class Resolution:
    name: str
    province: str | None
    lat: float
    lon: float
    resolved_from: str  # 'gazetteer', 'geocoder', 'geocoder_cache'
    warnings: list[str] = field(default_factory=list)


class PlaceResolver:
    """`prefer_province`: when no province is given and a name matches places in
    several provinces, places in this province (the covered area) come first."""

    def __init__(self, con: sqlite3.Connection, geocoder: NominatimGeocoder | None = None,
                 prefer_province: str | None = None):
        self.con = con
        self.geocoder = geocoder
        self.prefer_province = prefer_province

    def resolve(self, city: str, province: str | None = None,
                lock: AbstractContextManager | None = None) -> Resolution:
        """`lock` guards database access; it is not held during the online call."""
        lock = lock or nullcontext()
        prov = None
        if province:
            prov = province_code(province)
            if prov is None:
                raise UnknownProvince(f"unknown province '{province}'")
        norm = normalize_name(city)
        if not norm:
            raise InvalidName("city: the name has no letters or digits")

        with lock:
            rows = self._local(norm, prov)
        if rows:
            return self._pick(rows, city)

        if self.geocoder is not None:
            results, from_cache = self.geocoder.lookup(self.con, city, prov, lock)
            if results:
                first = results[0]
                res = Resolution(first["name"], first["province"], first["lat"], first["lon"],
                                 "geocoder_cache" if from_cache else "geocoder")
                if len(results) > 1:
                    others = [f"{r['name']} ({r['province'] or '?'})" for r in results[1:]]
                    res.warnings.append(
                        f"'{city}' matched {len(results)} places online; using the first. "
                        f"Others: {', '.join(others[:MAX_LISTED])}."
                    )
                return res

        where = f" in {prov}" if prov else ""
        hint = "" if self.geocoder else " The online lookup is turned off (GEOCODER_ENABLED)."
        raise PlaceNotFound(f"no place named '{city}'{where} in the local city list.{hint}")

    def _local(self, norm: str, prov: str | None) -> list[sqlite3.Row]:
        sql = (
            "SELECT DISTINCT p.* FROM place_names n JOIN places p ON p.id = n.place_id "
            "WHERE n.name_norm = ?"
        )
        params: list = [norm]
        if prov:
            sql += " AND p.province = ?"
            params.append(prov)
        # Covered province first, then exact main-name matches, then by population.
        sql += (" ORDER BY (p.province IS ?) DESC, (p.name_norm = ?) DESC, "
                "coalesce(p.population, -1) DESC")
        params += [self.prefer_province, norm]
        return self.con.execute(sql, params).fetchall()

    def _pick(self, rows: list[sqlite3.Row], city: str) -> Resolution:
        best = rows[0]
        source = "gazetteer" if best["source"] == "geonames" else "geocoder_cache"
        res = Resolution(best["name"], best["province"], best["lat"], best["lon"], source)
        if len(rows) > 1:
            others = [
                f"{r['name']} ({r['province'] or '?'}, population {r['population'] or 'unknown'})"
                for r in rows[1:MAX_LISTED + 1]
            ]
            res.warnings.append(
                f"'{city}' matched {len(rows)} places. Using {best['name']} "
                f"({best['province']}). Add 'province' to choose another. "
                f"Others: {'; '.join(others)}."
            )
        return res
