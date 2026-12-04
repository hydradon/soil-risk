"""Find the soil polygon under a point, and the weather stations near it."""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass

import shapely
from shapely import STRtree
from shapely.geometry import Point

from soilrisk.geo import coverage
from soilrisk.scoring import codes
from soilrisk.scoring.model import SoilComponent, StationUse, WeatherFeature

EARTH_KM = 6371.0
# Two stations closer than this are treated as the same site (for example an
# airport with an old and a new station ID).
SAME_SITE_KM = 2.0
MIN_DISTANCE_KM = 1.0


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_KM * math.asin(math.sqrt(h))


class SoilIndex:
    """All covered soil polygons in a spatial index.

    Some polygons cross the province border (they have components in two
    provinces), and polygons without soil data may also cross it. For those,
    the point itself must be inside the rough province outline
    (geo/coverage.py), so that points in a neighbouring province are refused.
    """

    def __init__(self, con: sqlite3.Connection, province: str):
        rows = con.execute("SELECT poly_id, province, geom_wkb FROM soil_polygons").fetchall()
        self.ids = [r["poly_id"] for r in rows]
        self.has_soil = {r["poly_id"]: r["province"] is not None for r in rows}
        crossing = {r[0] for r in con.execute(
            "SELECT DISTINCT poly_id FROM soil_components WHERE province IS NOT NULL "
            "AND province != ?", (province,))}
        self.needs_outline = {pid for pid in self.ids
                              if pid in crossing or not self.has_soil[pid]}
        self.outline = coverage.outline(province)
        self.bounds = coverage.bounds(province)
        self.geoms = [shapely.from_wkb(r["geom_wkb"]) for r in rows]
        self.tree = STRtree(self.geoms) if self.geoms else None

    def __len__(self) -> int:
        return len(self.ids)

    def find(self, lat: float, lon: float) -> int | None:
        if self.tree is None:
            return None
        if self.bounds is not None:
            min_x, min_y, max_x, max_y = self.bounds
            if not (min_x <= lon <= max_x and min_y <= lat <= max_y):
                return None  # outside the straight borders
        point = Point(lon, lat)
        for i in self.tree.query(point, predicate="intersects"):
            poly_id = self.ids[int(i)]
            if (poly_id in self.needs_outline and self.outline is not None
                    and not self.outline.covers(point)):
                return None
            return poly_id
        return None


def soil_components(con: sqlite3.Connection, poly_id: int) -> tuple[SoilComponent, ...]:
    rows = con.execute(
        "SELECT * FROM soil_component_features WHERE poly_id=? ORDER BY cmp", (poly_id,)
    ).fetchall()
    return tuple(
        SoilComponent(
            cmp=r["cmp"],
            soil_id=r["soil_id"],
            soil_name=r["soil_name"],
            percent=r["percent"],
            kind=r["kind"],
            drainage=r["drainage"],
            watertbl=r["watertbl"],
            wetland=bool(r["wetland"]),
            permafrost=r["locsf"] in codes.PERMAFROST_FORMS,
            clay_pct=r["clay_pct"],
            sand_pct=r["sand_pct"],
            bd=r["bd"],
            depth_class=r["depth_class"],
            restr_type=r["restr_type"],
            slope=r["slope"],
        )
        for r in rows
    )


@dataclass(frozen=True)
class StationValue:
    climate_id: str
    name: str | None
    lat: float
    lon: float
    value: float
    period: str | None


class StationIndex:
    """Station feature values, loaded once. Daily-based features and normals."""

    def __init__(self, con: sqlite3.Connection):
        self.by_feature: dict[str, list[StationValue]] = {}
        rows = con.execute(
            "SELECT f.climate_id, s.name, s.lat, s.lon, f.feature, f.value, f.period "
            "FROM station_features f JOIN stations s USING (climate_id)"
        ).fetchall()
        for r in rows:
            self.by_feature.setdefault(r["feature"], []).append(
                StationValue(r["climate_id"], r["name"], r["lat"], r["lon"], r["value"],
                             r["period"])
            )
        for r in con.execute(
            "SELECT climate_id, name, lat, lon, value, period FROM normals "
            "WHERE normal_id=83 AND month=13 AND value IS NOT NULL"
        ):
            self.by_feature.setdefault("freezing_rain_days", []).append(
                StationValue(r["climate_id"], r["name"], r["lat"], r["lon"], r["value"],
                             r["period"])
            )

    def nearest(self, feature: str, lat: float, lon: float, count: int,
                max_km: float) -> WeatherFeature:
        """Inverse-distance-squared average of the nearest stations (docs/adr/0009)."""
        candidates = sorted(
            ((distance_km(lat, lon, s.lat, s.lon), s) for s in self.by_feature.get(feature, [])),
            key=lambda t: t[0],
        )
        chosen: list[tuple[float, StationValue]] = []
        for d, s in candidates:
            if d > max_km or len(chosen) >= count:
                break
            if any(distance_km(s.lat, s.lon, c.lat, c.lon) < SAME_SITE_KM for _, c in chosen):
                continue
            chosen.append((d, s))
        if not chosen:
            return WeatherFeature(name=feature, value=None)
        raw = [1.0 / max(d, MIN_DISTANCE_KM) ** 2 for d, _ in chosen]
        total = sum(raw)
        uses = tuple(
            StationUse(climate_id=s.climate_id, name=s.name, distance_km=round(d, 1),
                       weight=round(w / total, 3), value=round(s.value, 2))
            for (d, s), w in zip(chosen, raw)
        )
        value = sum(w / total * s.value for (_, s), w in zip(chosen, raw))
        periods = sorted({s.period for _, s in chosen if s.period})
        return WeatherFeature(name=feature, value=value, stations=uses,
                              period=", ".join(periods) if periods else None)

    def feature_names(self) -> list[str]:
        return sorted(self.by_feature)
