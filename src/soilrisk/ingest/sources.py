"""The public data sources, their licences and the attribution they require."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

SLC_BASE = (
    "https://agriculture.canada.ca/atlas/data_donnees/soilLandscapesOfCanada3_2/data_donnees"
)
ECCC_API = "https://api.weather.gc.ca/collections"


@dataclass(frozen=True)
class Source:
    id: str
    name: str
    url: str
    licence: str
    attribution: str
    version: str
    files: dict[str, str]  # local file name -> URL (empty for API sources)


OGL = "Open Government Licence - Canada (https://open.canada.ca/en/open-government-licence-canada)"
ECCC_LICENCE = "ECCC Data Servers End-use Licence (https://eccc-msc.github.io/open-data/licence/readme_en/)"

SOURCES: dict[str, Source] = {
    "slc": Source(
        id="slc",
        name="Soil Landscapes of Canada v3.2",
        url="https://sis.agr.gc.ca/cansis/nsdb/slc/v3.2/index.html",
        licence=OGL,
        attribution="Soil Landscapes of Canada v3.2, Agriculture and Agri-Food Canada.",
        version="slc_v3r2",
        files={
            "soil_landscapes_of_canada_v3r2.gpkg": f"{SLC_BASE}/gpkg/soil_landscapes_of_canada_v3r2.gpkg",
            "ca_all_slc_v3r2_cmp.csv": f"{SLC_BASE}/csv/ca_all_slc_v3r2_cmp.csv",
            "ca_all_slc_v3r2_crt.csv": f"{SLC_BASE}/csv/ca_all_slc_v3r2_crt.csv",
            "ca_all_slc_v3r2_snt.csv": f"{SLC_BASE}/csv/ca_all_slc_v3r2_snt.csv",
            "ca_all_slc_v3r2_slt.csv": f"{SLC_BASE}/csv/ca_all_slc_v3r2_slt.csv",
        },
    ),
    "eccc_stations": Source(
        id="eccc_stations",
        name="ECCC climate station inventory",
        url="https://climate.weather.gc.ca/",
        licence=ECCC_LICENCE,
        attribution="Contains data from Environment and Climate Change Canada.",
        version="station_inventory",
        files={
            "station_inventory.csv": (
                "https://collaboration.cmc.ec.gc.ca/cmc/climate/Get_More_Data_Plus_de_donnees/"
                "Station%20Inventory%20EN.csv"
            )
        },
    ),
    "eccc_daily": Source(
        id="eccc_daily",
        name="ECCC daily climate observations",
        url=f"{ECCC_API}/climate-daily",
        licence=ECCC_LICENCE,
        attribution="Contains data from Environment and Climate Change Canada.",
        version="climate-daily",
        files={},
    ),
    "eccc_normals": Source(
        id="eccc_normals",
        name="ECCC climate normals 1981-2010",
        url=f"{ECCC_API}/climate-normals",
        licence=ECCC_LICENCE,
        attribution="Contains data from Environment and Climate Change Canada.",
        version="normals_1981_2010",
        files={},
    ),
    "geonames": Source(
        id="geonames",
        name="GeoNames Canada place names",
        url="https://www.geonames.org/",
        licence="Creative Commons Attribution 4.0 (https://creativecommons.org/licenses/by/4.0/)",
        attribution="Place names from GeoNames (geonames.org), CC BY 4.0.",
        version="CA",
        files={"CA.zip": "https://download.geonames.org/export/dump/CA.zip"},
    ),
    "nominatim": Source(
        id="nominatim",
        name="OpenStreetMap Nominatim geocoder (optional)",
        url="https://nominatim.openstreetmap.org/",
        licence="Open Database License (https://www.openstreetmap.org/copyright)",
        attribution="Place data from OpenStreetMap contributors, ODbL.",
        version="online",
        files={},
    ),
}

# Order matters: daily weather needs the station list first.
INGEST_ORDER = ["slc", "eccc_stations", "eccc_daily", "eccc_normals", "geonames"]


def register_sources(con: sqlite3.Connection) -> None:
    for s in SOURCES.values():
        con.execute(
            "INSERT INTO sources (id, name, url, licence, attribution, version) "
            "VALUES (?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name, "
            "url=excluded.url, licence=excluded.licence, attribution=excluded.attribution, "
            "version=excluded.version",
            (s.id, s.name, s.url, s.licence, s.attribution, s.version),
        )
    con.commit()
