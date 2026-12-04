"""Fetch daily observations and climate normals from the ECCC OGC API.

Daily data is fetched per station, only for days we do not have yet
(docs/adr/0007). Rules:
- The 14 days before the last real observation are fetched again, because
  recent values can be corrected after first release.
- The API returns empty rows (no values) for days not reported yet. So a gap
  is measured from the last day with a real value, not the last row. When a
  station has a gap, up to 60 days are fetched again.
- A station fetched in the last 20 hours is skipped. A station for which the
  API returned no rows at all is asked again only after 30 days.
- A station is treated as closed only if its last year of daily data (from
  the station list) is before last year. This avoids stopping every January
  before the station list is updated.
"""

from __future__ import annotations

import csv
import io
import logging
import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from soilrisk.ingest.csvutil import check_columns
from soilrisk.ingest.http import Fetcher
from soilrisk.ingest.sources import ECCC_API
from soilrisk.store.db import transaction

log = logging.getLogger(__name__)

PAGE = 10000
REFETCH_DAYS = 14
MAX_REFETCH_DAYS = 60
MIN_HOURS_BETWEEN_FETCHES = 20
EMPTY_RETRY_DAYS = 30  # wait this long before asking again for a station with no rows
HAS_VALUE = ("(d.tmax IS NOT NULL OR d.tmin IS NOT NULL OR d.precip IS NOT NULL OR "
             "d.rain IS NOT NULL OR d.snow_on_ground IS NOT NULL OR d.gust_kmh IS NOT NULL)")

DAILY_FIELDS = {
    # API column -> (table column, flag column or None)
    "MAX_TEMPERATURE": ("tmax", "MAX_TEMPERATURE_FLAG"),
    "MIN_TEMPERATURE": ("tmin", "MIN_TEMPERATURE_FLAG"),
    "TOTAL_RAIN": ("rain", "TOTAL_RAIN_FLAG"),
    "TOTAL_PRECIPITATION": ("precip", "TOTAL_PRECIPITATION_FLAG"),
    "TOTAL_SNOW": ("snow", None),
    "SNOW_ON_GROUND": ("snow_on_ground", "SNOW_ON_GROUND_FLAG"),
    "SPEED_MAX_GUST": ("gust_kmh", "SPEED_MAX_GUST_FLAG"),
}
FLAG_COLUMNS = {
    "MAX_TEMPERATURE_FLAG": "tmax_flag",
    "MIN_TEMPERATURE_FLAG": "tmin_flag",
    "TOTAL_RAIN_FLAG": "rain_flag",
    "TOTAL_PRECIPITATION_FLAG": "precip_flag",
    "SNOW_ON_GROUND_FLAG": "snow_on_ground_flag",
    "SPEED_MAX_GUST_FLAG": "gust_flag",
}
DAILY_COLUMNS = ["LOCAL_DATE", "CLIMATE_IDENTIFIER", *DAILY_FIELDS, *FLAG_COLUMNS]

# ECCC reports a daily peak gust only when it is 31 km/h or more. Smaller
# values (for example 0, seen at one airport station in 2017-2018) are invalid.
MIN_REPORTED_GUST_KMH = 31.0

FREEZING_RAIN_NORMAL_ID = 83  # "Days with freezing rain or freezing drizzle"
NORMALS_COLUMNS = ["x", "y", "CLIMATE_IDENTIFIER", "STATION_NAME", "NORMAL_ID", "MONTH", "VALUE",
                   "PERIOD_BEGIN", "PERIOD_END"]


def window_start(today: date, years: int) -> date:
    return date(today.year - years, 1, 1)


@dataclass(frozen=True)
class StationPlan:
    climate_id: str
    name: str
    start: date
    reason: str


def plan_daily(con: sqlite3.Connection, today: date, years: int,
               now: datetime | None = None) -> tuple[list[StationPlan], int]:
    """Decide which stations need new daily data. Returns (plans, stations skipped)."""
    start = window_start(today, years)
    now = now or datetime.now(UTC)
    plans, skipped = [], 0
    rows = con.execute(
        "SELECT s.climate_id, s.name, s.dly_last_year, l.last_attempt, "
        "(SELECT max(date) FROM station_daily d WHERE d.climate_id = s.climate_id) AS last_row, "
        f"(SELECT max(date) FROM station_daily d WHERE d.climate_id = s.climate_id "
        f"AND {HAS_VALUE}) AS last_obs "
        "FROM stations s LEFT JOIN station_fetch_log l USING (climate_id) "
        "WHERE s.dly_last_year >= ? ORDER BY s.climate_id",
        (start.year,),
    ).fetchall()
    for r in rows:
        last_row = date.fromisoformat(r["last_row"]) if r["last_row"] else None
        last_obs = date.fromisoformat(r["last_obs"]) if r["last_obs"] else None
        attempted = datetime.fromisoformat(r["last_attempt"]) if r["last_attempt"] else None
        if attempted and now - attempted < timedelta(hours=MIN_HOURS_BETWEEN_FETCHES):
            skipped += 1  # fetched recently
        elif (last_row is None and attempted
              and now - attempted < timedelta(days=EMPTY_RETRY_DAYS)):
            skipped += 1  # the API had no rows for this station last time; wait longer
        elif last_row is None:
            plans.append(StationPlan(r["climate_id"], r["name"], start, "no data stored yet"))
        elif r["dly_last_year"] < today.year - 1:
            skipped += 1  # closed before last year; we already have its data
        else:
            since_obs = (last_obs or last_row) - timedelta(days=REFETCH_DAYS)
            refetch = max(start, last_row - timedelta(days=MAX_REFETCH_DAYS), since_obs)
            plans.append(StationPlan(r["climate_id"], r["name"], refetch,
                                     f"last value on {last_obs}"))
    return plans, skipped


def log_fetch(con: sqlite3.Connection, climate_id: str, rows: int,
              now: datetime | None = None) -> None:
    con.execute(
        "INSERT INTO station_fetch_log (climate_id, last_attempt, rows_fetched) VALUES (?,?,?) "
        "ON CONFLICT(climate_id) DO UPDATE SET last_attempt=excluded.last_attempt, "
        "rows_fetched=excluded.rows_fetched",
        (climate_id, (now or datetime.now(UTC)).replace(microsecond=0).isoformat(), rows),
    )


def _number(value: str) -> float | None:
    value = (value or "").strip()
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None


def parse_daily_csv(text: str) -> list[dict]:
    """Parse the API CSV. Flag 'M' (missing) gives NULL; trace 'T' with no value gives 0."""
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        return []
    check_columns("climate-daily", reader.fieldnames, DAILY_COLUMNS)
    rows = []
    for raw in reader:
        rec = {"climate_id": raw["CLIMATE_IDENTIFIER"].strip(),
               "date": raw["LOCAL_DATE"].strip()[:10]}
        for api_col, (col, flag_col) in DAILY_FIELDS.items():
            value = _number(raw[api_col])
            flag = (raw.get(flag_col) or "").strip() if flag_col else ""
            if flag == "M":
                value = None
            elif flag == "T" and value is None:
                value = 0.0
            if col == "gust_kmh" and value is not None and value < MIN_REPORTED_GUST_KMH:
                rec["gust_invalid"] = True
                value = None
            rec[col] = value
        for api_flag, col in FLAG_COLUMNS.items():
            rec[col] = (raw[api_flag] or "").strip() or None
        rows.append(rec)
    return rows


def fetch_daily(fetcher: Fetcher, climate_id: str, start: date, end: date) -> list[dict]:
    rows: list[dict] = []
    offset = 0
    while True:
        text = fetcher.get_text(
            f"{ECCC_API}/climate-daily/items",
            params={
                "f": "csv",
                "CLIMATE_IDENTIFIER": climate_id,
                "datetime": f"{start.isoformat()}/{end.isoformat()}",
                "sortby": "LOCAL_DATE",
                "limit": PAGE,
                "offset": offset,
                "properties": ",".join(DAILY_COLUMNS),
            },
        )
        page = parse_daily_csv(text)
        rows.extend(page)
        if len(page) < PAGE:
            return rows
        offset += PAGE


def store_daily(con: sqlite3.Connection, climate_id: str, rows: list[dict]) -> None:
    """Store the rows and record the fetch, together in one transaction."""
    with transaction(con):
        log_fetch(con, climate_id, len(rows))
        con.executemany(
            "INSERT INTO station_daily (climate_id, date, tmax, tmin, rain, precip, snow, "
            "snow_on_ground, gust_kmh, tmax_flag, tmin_flag, rain_flag, precip_flag, "
            "snow_on_ground_flag, gust_flag) VALUES (:climate_id,:date,:tmax,:tmin,:rain,"
            ":precip,:snow,:snow_on_ground,:gust_kmh,:tmax_flag,:tmin_flag,:rain_flag,"
            ":precip_flag,:snow_on_ground_flag,:gust_flag) "
            "ON CONFLICT(climate_id, date) DO UPDATE SET tmax=excluded.tmax, tmin=excluded.tmin, "
            "rain=excluded.rain, precip=excluded.precip, snow=excluded.snow, "
            "snow_on_ground=excluded.snow_on_ground, gust_kmh=excluded.gust_kmh, "
            "tmax_flag=excluded.tmax_flag, tmin_flag=excluded.tmin_flag, "
            "rain_flag=excluded.rain_flag, precip_flag=excluded.precip_flag, "
            "snow_on_ground_flag=excluded.snow_on_ground_flag, gust_flag=excluded.gust_flag",
            rows,
        )


def run_daily(
    con: sqlite3.Connection, fetcher: Fetcher, today: date, years: int
) -> tuple[int, dict]:
    plans, skipped = plan_daily(con, today, years)
    total_rows, failed = 0, []
    flags: Counter[str] = Counter()
    for i, plan in enumerate(plans, 1):
        try:
            rows = fetch_daily(fetcher, plan.climate_id, plan.start, today)
        except Exception as exc:  # noqa: BLE001 - one bad station must not stop the run
            log.warning("station %s failed: %s", plan.climate_id, exc)
            failed.append(f"{plan.climate_id}: {exc}")
            continue
        store_daily(con, plan.climate_id, rows)
        total_rows += len(rows)
        for r in rows:
            for col in FLAG_COLUMNS.values():
                if r[col]:
                    flags[f"{col}={r[col]}"] += 1
            if r.get("gust_invalid"):
                flags["gust below 31 km/h (set to empty)"] += 1
        log.info("[%d/%d] %s %s: %d rows", i, len(plans), plan.climate_id, plan.name, len(rows))
    profile = {
        "stations_fetched": len(plans) - len(failed),
        "stations_skipped_up_to_date_or_closed": skipped,
        "stations_failed": failed,
        "rows_fetched": total_rows,
        "flags_seen": dict(flags.most_common(20)),
    }
    if plans and len(failed) == len(plans):
        raise RuntimeError(f"all {len(plans)} station downloads failed")
    return total_rows, profile


def run_normals(
    con: sqlite3.Connection, fetcher: Fetcher, bbox: tuple[float, float, float, float]
) -> tuple[int, dict]:
    """Replace the freezing-rain normals for stations in the area."""
    min_x, min_y, max_x, max_y = bbox
    rows, offset = [], 0
    while True:
        text = fetcher.get_text(
            f"{ECCC_API}/climate-normals/items",
            params={
                "f": "csv",
                "bbox": f"{min_x},{min_y},{max_x},{max_y}",
                "NORMAL_ID": FREEZING_RAIN_NORMAL_ID,
                "MONTH": 13,
                "limit": PAGE,
                "offset": offset,
                "properties": ",".join(c for c in NORMALS_COLUMNS if c not in ("x", "y")),
            },
        )
        reader = csv.DictReader(io.StringIO(text))
        check_columns("climate-normals", reader.fieldnames or [], NORMALS_COLUMNS)
        page = list(reader)
        for raw in page:
            value = _number(raw["VALUE"])
            rows.append(
                {
                    "climate_id": raw["CLIMATE_IDENTIFIER"].strip(),
                    "name": raw["STATION_NAME"].strip(),
                    "lat": float(raw["y"]),
                    "lon": float(raw["x"]),
                    "normal_id": int(raw["NORMAL_ID"]),
                    "month": int(raw["MONTH"]),
                    "value": value,
                    "period": f"{raw['PERIOD_BEGIN']}-{raw['PERIOD_END']}",
                }
            )
        if len(page) < PAGE:
            break
        offset += PAGE
    if not rows:
        raise RuntimeError("the normals request returned no rows")
    with transaction(con):
        con.execute("DELETE FROM normals WHERE normal_id=?", (FREEZING_RAIN_NORMAL_ID,))
        con.executemany(
            "INSERT INTO normals (climate_id, name, lat, lon, normal_id, month, value, period) "
            "VALUES (:climate_id,:name,:lat,:lon,:normal_id,:month,:value,:period)",
            rows,
        )
    return len(rows), {
        "stations": len(rows),
        "stations_without_value": sum(1 for r in rows if r["value"] is None),
    }
