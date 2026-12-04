"""Check whether each source needs a new download, and run the ingest.

`check` only asks the servers (HEAD requests, or the stored station dates).
`run` downloads what changed, checks the layout, cleans, and loads.
"""

from __future__ import annotations

import logging
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import httpx

from soilrisk.config import Settings
from soilrisk.ingest import eccc_climate, eccc_stations, geonames, runs, slc
from soilrisk.ingest.http import Download, Fetcher
from soilrisk.ingest.sources import INGEST_ORDER, SOURCES
from soilrisk.transform import weather

log = logging.getLogger(__name__)

NORMALS_REFRESH_DAYS = 365


@dataclass
class Outcome:
    source_id: str
    status: str  # check: 'needed' / 'up to date'; run: 'loaded' / 'unchanged' / 'failed'
    reason: str
    rows: int | None = None
    profile: dict | None = None


def _file_loader(source_id: str, settings: Settings, force: bool = False):
    if source_id == "slc":
        return lambda con, d: slc.load(con, d, settings.province)
    if source_id == "eccc_stations":
        return lambda con, d: eccc_stations.load(con, d / "station_inventory.csv",
                                                 settings.station_bbox, force)
    if source_id == "geonames":
        return lambda con, d: geonames.load(con, d / "CA.zip")
    raise KeyError(source_id)


def _check_files(con: sqlite3.Connection, fetcher: Fetcher, source_id: str) -> tuple[bool, str]:
    reasons, needed = [], False
    for name, url in SOURCES[source_id].files.items():
        try:
            remote = fetcher.head(url)
        except httpx.HTTPError as exc:
            needed = True
            reasons.append(f"{name}: HEAD request failed ({exc}); will download and compare")
            continue
        changed, why = runs.compare_remote(runs.last_raw_file(con, url), remote)
        needed |= changed
        reasons.append(f"{name}: {why}")
    return needed, "; ".join(reasons)


def check(con: sqlite3.Connection, settings: Settings, fetcher: Fetcher, today: date,
          sources: list[str] | None = None) -> list[Outcome]:
    out = []
    for source_id in sources or INGEST_ORDER:
        run_id = runs.start_run(con, source_id, "check")
        try:
            needed, reason = _check_one(con, settings, fetcher, today, source_id)
            status = "needed" if needed else "up to date"
            runs.finish_run(con, run_id, "changed" if needed else "unchanged", reason)
        except Exception as exc:  # noqa: BLE001 - report it; other sources still get checked
            status, reason = "needed", f"check failed: {exc}"
            runs.finish_run(con, run_id, "failed", error=str(exc))
        out.append(Outcome(source_id, status, reason))
    return out


def _check_one(con, settings, fetcher, today, source_id) -> tuple[bool, str]:
    if SOURCES[source_id].files:
        return _check_files(con, fetcher, source_id)
    if source_id == "eccc_daily":
        if con.execute("SELECT count(*) FROM stations").fetchone()[0] == 0:
            return True, "station list not loaded yet"
        plans, skipped = eccc_climate.plan_daily(con, today, settings.climate_years)
        if plans:
            return True, f"{len(plans)} stations may have new days ({skipped} up to date or closed)"
        return False, f"all {skipped} stations up to date or closed"
    if source_id == "eccc_normals":
        # Age counts from the last real load, not from runs that skipped it.
        last = runs.last_loaded_run(con, source_id)
        if last is None:
            return True, "never loaded"
        age = (datetime.now(UTC) - datetime.fromisoformat(last["finished_at"])).days
        if age >= NORMALS_REFRESH_DAYS:
            return True, f"last loaded {age} days ago"
        return False, f"loaded {age} days ago (refresh every {NORMALS_REFRESH_DAYS} days)"
    raise KeyError(source_id)


def run(con: sqlite3.Connection, settings: Settings, fetcher: Fetcher, today: date,
        sources: list[str] | None = None, force: bool = False) -> list[Outcome]:
    out = []
    for source_id in sources or INGEST_ORDER:
        run_id = runs.start_run(con, source_id, "run")
        try:
            outcome = _run_one(con, settings, fetcher, today, source_id, run_id, force)
            runs.finish_run(con, run_id, outcome.status, outcome.reason, outcome.rows,
                            profile=outcome.profile)
        except Exception as exc:
            log.exception("ingest of %s failed", source_id)
            outcome = Outcome(source_id, "failed", f"{type(exc).__name__}: {exc}")
            runs.finish_run(con, run_id, "failed", error=outcome.reason)
        out.append(outcome)
    return out


def _run_one(con, settings, fetcher, today, source_id, run_id, force) -> Outcome:
    if SOURCES[source_id].files:
        return _run_files(con, settings, fetcher, source_id, run_id, force)
    if source_id == "eccc_daily":
        if con.execute("SELECT count(*) FROM stations").fetchone()[0] == 0:
            raise RuntimeError("station list is empty; run the eccc_stations source first")
        rows, profile = eccc_climate.run_daily(con, fetcher, today, settings.climate_years)
        if not rows and not force:
            return Outcome(source_id, "unchanged", "no new daily rows; features kept",
                           0, profile)
        # Rebuilding features counts as a load, so a running API reloads them.
        n_features, feature_profile = weather.build(con, today, settings.climate_years)
        profile["features"] = feature_profile
        return Outcome(source_id, "loaded", f"{rows} daily rows fetched, "
                       f"{n_features} station features built", rows, profile)
    if source_id == "eccc_normals":
        if not force:
            needed, reason = _check_one(con, settings, fetcher, today, source_id)
            if not needed:
                return Outcome(source_id, "unchanged", reason)
        rows, profile = eccc_climate.run_normals(con, fetcher, settings.station_bbox)
        return Outcome(source_id, "loaded", f"{rows} stations with freezing-rain normals",
                       rows, profile)
    raise KeyError(source_id)


def _run_files(con, settings, fetcher, source_id, run_id, force) -> Outcome:
    if not force:
        needed, reason = _check_files(con, fetcher, source_id)
        if not needed:
            return Outcome(source_id, "unchanged", reason)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = settings.data_dir / "raw" / source_id / stamp
    downloads: list[Download] = []
    for name, url in SOURCES[source_id].files.items():
        log.info("downloading %s", url)
        downloads.append(fetcher.download(url, target / name))

    same = all(
        (last := runs.last_raw_file(con, d.url)) is not None and last["sha256"] == d.sha256
        for d in downloads
    )
    if same and not force:
        # Content did not change. Record the new headers so the next check is cheap.
        for d in downloads:
            runs.record_raw_file(con, run_id, d)
        con.commit()
        shutil.rmtree(target, ignore_errors=True)
        return Outcome(source_id, "unchanged", "files downloaded but content is the same")

    rows, profile = _file_loader(source_id, settings, force)(con, Path(target))
    for d in downloads:
        runs.record_raw_file(con, run_id, d)
    con.commit()
    return Outcome(source_id, "loaded", f"loaded from {target}", rows, profile)
