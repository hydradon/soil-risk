"""Settings, read from environment variables with safe defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    db_path: Path
    # Province covered by this iteration (two-letter code used by SLC).
    province: str = "AB"
    # Area used to pick weather stations. It is wider than Alberta so that
    # points near the border still have stations on both sides.
    station_bbox: tuple[float, float, float, float] = (-121.5, 48.0, -108.5, 61.0)
    # Number of whole years of daily weather used for long-term features.
    climate_years: int = 10
    # Station choice for the weather score.
    station_count: int = 3
    station_max_km: float = 150.0
    station_warn_km: float = 50.0
    # Polite delay between calls to public servers, in seconds.
    request_delay_s: float = 1.0
    # Optional online geocoder. Off by default (see docs/adr/0001).
    geocoder_enabled: bool = False
    geocoder_url: str = "https://nominatim.openstreetmap.org/search"
    geocoder_cache_days: int = 90
    user_agent: str = "soilrisk/0.1 (local research tool)"


def load_settings() -> Settings:
    data_dir = Path(os.environ.get("SOILRISK_DATA_DIR", Path.cwd() / "data")).resolve()
    db_path = Path(os.environ.get("SOILRISK_DB", data_dir / "soilrisk.db")).resolve()
    return Settings(
        data_dir=data_dir,
        db_path=db_path,
        geocoder_enabled=_bool("GEOCODER_ENABLED", False),
        geocoder_url=os.environ.get(
            "GEOCODER_URL", "https://nominatim.openstreetmap.org/search"
        ),
        user_agent=os.environ.get("SOILRISK_USER_AGENT", "soilrisk/0.1 (local research tool)"),
        request_delay_s=float(os.environ.get("SOILRISK_REQUEST_DELAY_S", "1.0")),
    )
