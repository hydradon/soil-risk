"""Compute long-term weather features per station from stored daily rows.

Rules (docs/adr/0008):
- A year is used only if the station has enough valid days in it (80%).
- Missing values are never counted as zero.
- A feature needs at least MIN_YEARS valid years.
- Gusts are reported only at 31 km/h or more, so a day without a gust value
  is not "missing". A gust year counts when the station was running on 80% of
  days (temperature or precipitation reported) and gave gusts on 30+ days.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import date, timedelta

from soilrisk.store.db import transaction

MIN_REPORTED_GUST_KMH = 31.0  # smaller stored values are invalid; see eccc_climate
COMPLETE_SHARE = 0.80
MIN_YEARS = 3
MIN_GUST_DAYS = 30
GUST_THRESHOLD_KMH = 70.0
WINTER_MONTHS = {1, 2, 3, 11, 12}
RECENT_DAYS = 14
RECENT_MAX_AGE_DAYS = 7
SEASON_DAYS = 30
MIN_SEASON_SAMPLES = 60


def _days_in_year(year: int) -> int:
    return (date(year + 1, 1, 1) - date(year, 1, 1)).days


def _percentile(sorted_values: list[float], q: float) -> float:
    """Linear interpolation percentile, q in 0..1."""
    if not sorted_values:
        raise ValueError("empty")
    pos = q * (len(sorted_values) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def _rolling_sums(days: dict[date, float | None], start: date, end: date, width: int,
                  min_present: int) -> list[tuple[date, float]]:
    """Sums over `width` days ending on each day, when enough days have values."""
    out = []
    d = start + timedelta(days=width - 1)
    while d <= end:
        window = [days.get(d - timedelta(days=k)) for k in range(width)]
        present = [v for v in window if v is not None]
        if len(present) >= min_present:
            out.append((d, sum(present) * width / len(present)))
        d += timedelta(days=1)
    return out


def station_features(rows: list[sqlite3.Row], today: date, first_year: int,
                     last_year: int) -> dict[str, tuple[float, int, str]]:
    """Return {feature: (value, n_years, period)} for one station."""
    by_year: dict[int, list] = defaultdict(list)
    precip: dict[date, float | None] = {}
    for r in rows:
        d = date.fromisoformat(r["date"])
        by_year[d.year].append((d, r))
        precip[d] = r["precip"]

    years = range(first_year, last_year + 1)
    out: dict[str, tuple[float, int, str]] = {}

    def period(ys: list[int]) -> str:
        return f"{min(ys)}-{max(ys)}"

    # Freeze-thaw days: max above 0 and min below 0 on the same day.
    ft = {}
    for y in years:
        rs = [r for _, r in by_year.get(y, []) if r["tmax"] is not None and r["tmin"] is not None]
        if len(rs) >= COMPLETE_SHARE * _days_in_year(y):
            ft[y] = sum(1 for r in rs if r["tmax"] > 0 and r["tmin"] < 0) * _days_in_year(y) / len(rs)
    if len(ft) >= MIN_YEARS:
        out["freeze_thaw_days"] = (sum(ft.values()) / len(ft), len(ft), period(list(ft)))

    # Gusts.
    gmax, gdays = {}, {}
    for y in years:
        rs = [r for _, r in by_year.get(y, [])]
        running = sum(1 for r in rs if r["tmax"] is not None or r["precip"] is not None)
        gusts = [r["gust_kmh"] for r in rs
                 if r["gust_kmh"] is not None and r["gust_kmh"] >= MIN_REPORTED_GUST_KMH]
        if running >= COMPLETE_SHARE * _days_in_year(y) and len(gusts) >= MIN_GUST_DAYS:
            gmax[y] = max(gusts)
            gdays[y] = sum(1 for g in gusts if g >= GUST_THRESHOLD_KMH)
    if len(gmax) >= MIN_YEARS:
        out["gust_annual_max"] = (sum(gmax.values()) / len(gmax), len(gmax), period(list(gmax)))
        out["gust_days_70"] = (sum(gdays.values()) / len(gdays), len(gdays), period(list(gdays)))

    # Snow depth: mean of the yearly deepest snow, using winter months only.
    snow = {}
    for y in years:
        winter = [r for d, r in by_year.get(y, []) if d.month in WINTER_MONTHS]
        possible = sum(1 for d in _dates(y) if d.month in WINTER_MONTHS)
        values = [r["snow_on_ground"] for r in winter if r["snow_on_ground"] is not None]
        if len(values) >= COMPLETE_SHARE * possible:
            snow[y] = max(values)
    if len(snow) >= MIN_YEARS:
        out["snow_depth_max"] = (sum(snow.values()) / len(snow), len(snow), period(list(snow)))

    # Wet periods: 99th percentile of 7-day precipitation, complete years only.
    good_years = []
    for y in years:
        present = sum(1 for _, r in by_year.get(y, []) if r["precip"] is not None)
        if present >= COMPLETE_SHARE * _days_in_year(y):
            good_years.append(y)
    if len(good_years) >= MIN_YEARS:
        sums7: list[float] = []
        sums14: list[tuple[date, float]] = []
        for y in good_years:
            # Start before 1 January so that periods ending on 1-13 January are
            # included (they use late-December days).
            end = date(y, 12, 31)
            sums7 += [v for _, v in _rolling_sums(precip, date(y, 1, 1) - timedelta(days=6),
                                                  end, 7, 7)]
            sums14 += _rolling_sums(precip, date(y, 1, 1) - timedelta(days=13), end, 14, 12)
        if sums7:
            out["wet7_p99"] = (_percentile(sorted(sums7), 0.99), len(good_years),
                               period(good_years))
        # Recent 14 days compared with this station's own history for the same
        # time of year (14-day periods ending within 30 days of the same date).
        last_day = max((d for d, v in precip.items() if v is not None), default=None)
        if last_day and (today - last_day).days <= RECENT_MAX_AGE_DAYS and sums14:
            recent = _rolling_sums(precip, last_day - timedelta(days=13), last_day, 14, 12)
            history = sorted(v for d, v in sums14 if _season_gap(d, last_day) <= SEASON_DAYS)
            if recent and len(history) >= MIN_SEASON_SAMPLES:
                value = recent[-1][1]
                rank = sum(1 for v in history if v <= value) / len(history)
                start_txt = (last_day - timedelta(days=13)).isoformat()
                out["recent14_percentile"] = (rank, len(good_years),
                                              f"{start_txt} to {last_day.isoformat()}")
    return out


def _season_gap(a: date, b: date) -> int:
    """Days between two dates' positions in the year, ignoring the year (0-183)."""
    gap = abs(a.timetuple().tm_yday - b.timetuple().tm_yday)
    return min(gap, 365 - gap)


def _dates(year: int):
    d = date(year, 1, 1)
    while d.year == year:
        yield d
        d += timedelta(days=1)


def build(con: sqlite3.Connection, today: date, years: int) -> tuple[int, dict]:
    """Recompute station_features for every station with daily rows."""
    first_year = today.year - years
    last_year = today.year - 1  # whole years only
    ids = [r[0] for r in con.execute("SELECT DISTINCT climate_id FROM station_daily")]
    results = []
    counts: dict[str, int] = defaultdict(int)
    for climate_id in ids:
        rows = con.execute(
            "SELECT date, tmax, tmin, precip, snow_on_ground, gust_kmh FROM station_daily "
            "WHERE climate_id=? AND date >= ? ORDER BY date",
            (climate_id, f"{first_year}-01-01"),
        ).fetchall()
        for name, (value, n_years, per) in station_features(rows, today, first_year,
                                                             last_year).items():
            results.append((climate_id, name, value, n_years, per))
            counts[name] += 1
    with transaction(con):
        con.execute("DELETE FROM station_features")
        con.executemany(
            "INSERT INTO station_features (climate_id, feature, value, n_years, period) "
            "VALUES (?,?,?,?,?)",
            results,
        )
    return len(results), {"stations_with_daily_rows": len(ids),
                          "stations_per_feature": dict(counts)}
