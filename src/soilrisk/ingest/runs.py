"""Records of each ingest run and of the last good file for each URL."""

from __future__ import annotations

import json
import sqlite3

from soilrisk.ingest.http import Download, RemoteInfo
from soilrisk.store.db import utcnow


def start_run(con: sqlite3.Connection, source_id: str, mode: str) -> int:
    cur = con.execute(
        "INSERT INTO ingest_runs (source_id, mode, started_at, status) VALUES (?, ?, ?, 'running')",
        (source_id, mode, utcnow()),
    )
    con.commit()
    return cur.lastrowid


def finish_run(
    con: sqlite3.Connection,
    run_id: int,
    status: str,
    reason: str | None = None,
    rows_out: int | None = None,
    error: str | None = None,
    profile: dict | None = None,
) -> None:
    con.execute(
        "UPDATE ingest_runs SET finished_at=?, status=?, reason=?, rows_out=?, error=?, "
        "profile_json=? WHERE id=?",
        (
            utcnow(),
            status,
            reason,
            rows_out,
            error,
            json.dumps(profile, default=str) if profile is not None else None,
            run_id,
        ),
    )
    con.commit()


def last_raw_file(con: sqlite3.Connection, url: str) -> sqlite3.Row | None:
    return con.execute(
        "SELECT * FROM raw_files WHERE url=? ORDER BY id DESC LIMIT 1", (url,)
    ).fetchone()


def record_raw_file(con: sqlite3.Connection, run_id: int, d: Download) -> None:
    """Record a file only after it was loaded or confirmed unchanged."""
    con.execute(
        "INSERT INTO raw_files (run_id, url, path, sha256, bytes, etag, last_modified, "
        "content_length, fetched_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (
            run_id,
            d.url,
            str(d.path),
            d.sha256,
            d.bytes,
            d.info.etag,
            d.info.last_modified,
            d.info.content_length,
            utcnow(),
        ),
    )


def compare_remote(last: sqlite3.Row | None, remote: RemoteInfo) -> tuple[bool, str]:
    """Decide from a HEAD response whether a file may have changed.

    Returns (changed, reason). When the server gives no useful headers we say
    'changed' and let the sha256 check after download decide.
    """
    if last is None:
        return True, "never downloaded"
    if remote.etag and last["etag"]:
        if remote.etag != last["etag"]:
            return True, "ETag changed"
        return False, "ETag unchanged"
    if remote.last_modified and last["last_modified"]:
        if remote.last_modified != last["last_modified"]:
            return True, "Last-Modified changed"
        if remote.content_length is not None and remote.content_length != last["content_length"]:
            return True, "size changed"
        return False, "Last-Modified unchanged"
    if (remote.content_length is not None and last["content_length"] is not None
            and remote.content_length != last["content_length"]):
        return True, "size changed"
    return True, "server gave no ETag or Last-Modified; will compare file hash"


def last_loaded_run(con: sqlite3.Connection, source_id: str) -> sqlite3.Row | None:
    """The last run that actually loaded new data for this source."""
    return con.execute(
        "SELECT * FROM ingest_runs WHERE source_id=? AND mode='run' AND status='loaded' "
        "ORDER BY id DESC LIMIT 1",
        (source_id,),
    ).fetchone()
