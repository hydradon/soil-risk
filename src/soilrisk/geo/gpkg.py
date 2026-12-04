"""Read polygons from a GeoPackage file with the standard sqlite3 module.

A GeoPackage is a SQLite database. Each geometry value is a small header
followed by standard WKB. See the OGC GeoPackage specification, section 2.1.3.
This lets us avoid installing GDAL (docs/adr/0011).
"""

from __future__ import annotations

import sqlite3
import struct
from collections.abc import Iterator
from pathlib import Path

from shapely import wkb
from shapely.geometry.base import BaseGeometry

# Size in bytes of the optional envelope, by envelope indicator code.
_ENVELOPE_SIZES = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}


class GeoPackageError(ValueError):
    pass


def gpkg_blob_to_wkb(blob: bytes) -> bytes:
    """Strip the GeoPackage header and return the plain WKB bytes."""
    if len(blob) < 8 or blob[:2] != b"GP":
        raise GeoPackageError("not a GeoPackage geometry (missing 'GP' magic)")
    flags = blob[3]
    if flags & 0b0010_0000:
        raise GeoPackageError("extended GeoPackage geometry is not supported")
    envelope_code = (flags >> 1) & 0b111
    if envelope_code not in _ENVELOPE_SIZES:
        raise GeoPackageError(f"invalid envelope code {envelope_code}")
    return blob[8 + _ENVELOPE_SIZES[envelope_code] :]


def gpkg_blob_srs_id(blob: bytes) -> int:
    flags = blob[3]
    fmt = "<i" if flags & 1 else ">i"
    return struct.unpack(fmt, blob[4:8])[0]


def read_layer_info(path: Path) -> dict:
    """Return the table name, geometry column and SRS of the first feature layer."""
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        row = con.execute(
            "SELECT g.table_name, g.column_name, g.srs_id, s.organization, "
            "s.organization_coordsys_id "
            "FROM gpkg_geometry_columns g JOIN gpkg_spatial_ref_sys s USING (srs_id) LIMIT 1"
        ).fetchone()
    finally:
        con.close()
    if row is None:
        raise GeoPackageError("no feature layer found")
    table, column, srs_id, org, org_id = row
    return {"table": table, "column": column, "srs_id": srs_id, "srs": f"{org}:{org_id}"}


def iter_polygons(path: Path, id_column: str = "POLY_ID") -> Iterator[tuple[int, BaseGeometry]]:
    """Yield (polygon id, shapely geometry) for every row of the first feature layer."""
    info = read_layer_info(path)
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        cur = con.execute(f'SELECT "{id_column}", "{info["column"]}" FROM "{info["table"]}"')
        for poly_id, blob in cur:
            if blob is None:
                continue
            yield int(poly_id), wkb.loads(gpkg_blob_to_wkb(blob))
    finally:
        con.close()
