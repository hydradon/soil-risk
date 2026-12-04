"""Builds a risk result for a point or a city. Used by the API and the CLI."""

from __future__ import annotations

import sqlite3
import threading
from dataclasses import asdict
from datetime import date

from soilrisk.config import Settings
from soilrisk.geo.lookup import SoilIndex, StationIndex, soil_components
from soilrisk.ingest.eccc_climate import HAS_VALUE
from soilrisk.places.geocoder import GeocoderError, NominatimGeocoder
from soilrisk.places.resolver import (
    InvalidName,
    PlaceNotFound,
    PlaceResolver,
    Resolution,
    UnknownProvince,
)
from soilrisk.scoring import config as score_cfg
from soilrisk.scoring.model import Features, NoDataError, RiskModel
from soilrisk.scoring.rules import RuleBasedModel
from soilrisk.store.db import connect, init_schema


class LocationError(Exception):
    """A request that cannot be answered. `status` is the HTTP status to use."""

    def __init__(self, code: str, message: str, status: int):
        super().__init__(message)
        self.code = code
        self.status = status


class RiskService:
    def __init__(self, con: sqlite3.Connection, settings: Settings,
                 model: RiskModel | None = None, geocoder: NominatimGeocoder | None = None,
                 today: date | None = None):
        self.con = con
        self.settings = settings
        self.model = model or RuleBasedModel(settings.station_warn_km, today)
        self.resolver = PlaceResolver(con, geocoder, prefer_province=settings.province)
        self.lock = threading.Lock()
        self._load_indexes()

    def _data_version(self) -> tuple[int, int]:
        """(number of loads, latest load id). Changes after every successful load,
        even when two loads finish in a different order than they started."""
        return tuple(self.con.execute(
            "SELECT count(*), coalesce(max(id), 0) FROM ingest_runs "
            "WHERE mode='run' AND status='loaded'"
        ).fetchone())

    def _load_indexes(self) -> None:
        # Read the version first: if a load finishes while the indexes are being
        # built, the next request sees a newer version and loads again.
        version = self._data_version()
        self.soil = SoilIndex(self.con, self.settings.province)
        self.stations = StationIndex(self.con)
        self._version = version

    def _refresh_if_needed(self) -> None:
        """Reload the in-memory indexes when an ingest has loaded new data.
        Call with the lock held."""
        if self._data_version() != self._version:
            self._load_indexes()

    @classmethod
    def from_settings(cls, settings: Settings) -> RiskService:
        con = connect(settings.db_path)
        init_schema(con)
        geocoder = None
        if settings.geocoder_enabled:
            geocoder = NominatimGeocoder(settings.geocoder_url, settings.user_agent,
                                         settings.geocoder_cache_days)
        return cls(con, settings, geocoder=geocoder)

    # --- Status ---------------------------------------------------------------

    def not_ready_reason(self) -> str | None:
        if len(self.soil) == 0:
            return "soil data is not loaded; run 'soilrisk ingest run'"
        if not self.stations.feature_names():
            return "weather data is not loaded; run 'soilrisk ingest run'"
        return None

    def last_ingests(self) -> dict[str, str | None]:
        rows = self.con.execute(
            "SELECT s.id, (SELECT max(finished_at) FROM ingest_runs r WHERE r.source_id = s.id "
            "AND r.mode='run' AND r.status IN ('loaded','unchanged')) AS last "
            "FROM sources s ORDER BY s.id"
        ).fetchall()
        return {r["id"]: r["last"] for r in rows}

    def health(self) -> dict:
        with self.lock:
            self._refresh_if_needed()
            reason = self.not_ready_reason()
            return {
                "status": "ok" if reason is None else "not_ready",
                "reason": reason,
                "database": str(self.settings.db_path),
                "soil_polygons": len(self.soil),
                "weather_features": self.stations.feature_names(),
                "geocoder_enabled": self.resolver.geocoder is not None,
                "model_version": self.model.version,
                "last_successful_ingest": self.last_ingests(),
            }

    def sources(self) -> list[dict]:
        with self.lock:
            rows = self.con.execute("SELECT * FROM sources ORDER BY id").fetchall()
            out = []
            for r in rows:
                last_check = self.con.execute(
                    "SELECT finished_at, status, reason FROM ingest_runs WHERE source_id=? "
                    "AND mode='check' ORDER BY id DESC LIMIT 1", (r["id"],)).fetchone()
                last_change = self.con.execute(
                    "SELECT finished_at, rows_out FROM ingest_runs WHERE source_id=? "
                    "AND mode='run' AND status='loaded' ORDER BY id DESC LIMIT 1",
                    (r["id"],)).fetchone()
                out.append({
                    "id": r["id"],
                    "name": r["name"],
                    "url": r["url"],
                    "version": r["version"],
                    "licence": r["licence"],
                    "attribution": r["attribution"],
                    "last_checked": last_check["finished_at"] if last_check else None,
                    "last_check_result": last_check["reason"] if last_check else None,
                    "last_loaded": last_change["finished_at"] if last_change else None,
                    "rows_last_loaded": last_change["rows_out"] if last_change else None,
                })
            return out

    # --- Risk -----------------------------------------------------------------

    def risk_for_city(self, city: str, province: str | None = None) -> dict:
        with self.lock:
            self._refresh_if_needed()
            reason = self.not_ready_reason()
        if reason:
            raise LocationError("NOT_READY", reason, 503)
        # The resolver takes the lock only around database work, so a slow
        # online geocoder call does not block other requests.
        try:
            place = self.resolver.resolve(city, province, lock=self.lock)
        except InvalidName as exc:
            raise LocationError("INVALID_PARAMETER", str(exc), 422) from exc
        except UnknownProvince as exc:
            raise LocationError("UNKNOWN_PROVINCE", str(exc), 422) from exc
        except PlaceNotFound as exc:
            raise LocationError("CITY_NOT_FOUND", str(exc), 404) from exc
        except GeocoderError as exc:
            raise LocationError("GEOCODER_FAILED", str(exc), 502) from exc
        with self.lock:
            return self._risk(place.lat, place.lon, place)

    def risk_for_point(self, lat: float, lon: float) -> dict:
        with self.lock:
            return self._risk(lat, lon, None)

    def _risk(self, lat: float, lon: float, place: Resolution | None) -> dict:
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise LocationError("INVALID_COORDINATES",
                                "lat must be between -90 and 90, lon between -180 and 180", 422)
        self._refresh_if_needed()
        reason = self.not_ready_reason()
        if reason:
            raise LocationError("NOT_READY", reason, 503)
        poly_id = self.soil.find(lat, lon)
        if poly_id is None:
            where = f"{place.name} ({place.province})" if place else f"({lat}, {lon})"
            raise LocationError(
                "OUT_OF_COVERAGE",
                f"{where} is outside the covered area. This version covers "
                f"{self.settings.province} only.",
                422,
            )
        components = soil_components(self.con, poly_id)
        weather = {
            name: self.stations.nearest(name, lat, lon, self.settings.station_count,
                                        self.settings.station_max_km)
            for name in score_cfg.WEATHER_WEIGHTS
        }
        daily_ids = sorted({s.climate_id for name, f in weather.items()
                            if name != "freezing_rain_days" for s in f.stations})
        through = None
        if daily_ids:
            # Last day with a real value. The API also stores empty rows for days
            # not reported yet, so max(date) alone would always look fresh.
            marks = ",".join("?" * len(daily_ids))
            through = self.con.execute(
                f"SELECT max(d.date) FROM station_daily d WHERE d.climate_id IN ({marks}) "
                f"AND {HAS_VALUE}", daily_ids
            ).fetchone()[0]
        features = Features(lat=lat, lon=lon, poly_id=poly_id, soil_components=components,
                            weather=weather, climate_data_through=through)
        try:
            result = self.model.score(features)
        except NoDataError as exc:
            raise LocationError("NO_DATA", str(exc), 422) from exc

        warnings = (place.warnings if place else []) + result.warnings
        used_sources = ["slc", "eccc_daily", "eccc_normals"]
        if place is not None:
            used_sources.append("geonames" if place.resolved_from == "gazetteer" else "nominatim")
        source_rows = self.con.execute(
            f"SELECT id, name, licence, attribution FROM sources WHERE id IN "
            f"({','.join('?' * len(used_sources))})", used_sources).fetchall()
        last = self.last_ingests()
        return {
            "score": result.score,
            "model_version": result.model_version,
            "sub_scores": {"soil": result.soil_score, "weather": result.weather_score},
            "confidence": result.confidence,
            "warnings": warnings,
            "location": {
                "lat": lat,
                "lon": lon,
                "resolved_from": place.resolved_from if place else "coordinates",
                "place": {"name": place.name, "province": place.province} if place else None,
                "soil_polygon_id": poly_id,
                "soil_data_available": bool(self.soil.has_soil.get(poly_id)),
            },
            "factors": [asdict(f) for f in result.factors],
            "worst_soil_component": result.worst_component,
            "sources": [dict(r) for r in source_rows],
            "freshness": {
                "soil_version": "slc_v3r2",
                "climate_data_through": through,
                "last_ingest": {k: last.get(k) for k in used_sources},
            },
        }
