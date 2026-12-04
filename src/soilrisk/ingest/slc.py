"""Load Soil Landscapes of Canada v3.2 for one province into SQLite.

All tables are replaced inside one transaction. If any check fails, the
previous data stays as it was.
"""

from __future__ import annotations

import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

import shapely

from soilrisk.geo import coverage, gpkg
from soilrisk.ingest.csvutil import SchemaError, read_dicts
from soilrisk.scoring import codes
from soilrisk.store.db import transaction
from soilrisk.transform.soil import component_features

GPKG = "soil_landscapes_of_canada_v3r2.gpkg"
CMP = "ca_all_slc_v3r2_cmp.csv"
CRT = "ca_all_slc_v3r2_crt.csv"
SNT = "ca_all_slc_v3r2_snt.csv"
SLT = "ca_all_slc_v3r2_slt.csv"

CMP_COLUMNS = ["POLY_ID", "CMP", "PERCENT_", "SLOPE", "STONE", "LOCSF", "PROVINCE", "SOIL_ID",
               "CMP_ID"]
CRT_COLUMNS = ["CMP_ID", "DEPTH"]
SNT_COLUMNS = ["SOIL_ID", "SOILNAME", "KIND", "WATERTBL", "DRAINAGE", "RESTR_TYPE"]
SLT_COLUMNS = ["SOIL_ID", "LAYER_NO", "UDEPTH", "LDEPTH", "TSAND", "TSILT", "TCLAY", "BD",
               "COFRAG", "KSAT", "ORGCARB"]
SLT_NUMBERS = ["udepth", "ldepth", "tsand", "tsilt", "tclay", "bd", "cofrag", "ksat", "orgcarb"]

ACCEPTED_SRS = {"EPSG:4269", "EPSG:4326"}


def _int(value: str | None) -> int | None:
    number = codes.clean_number(value)
    return None if number is None else int(number)


def load(con: sqlite3.Connection, files_dir: Path, province: str) -> tuple[int, dict]:
    """Load the files in `files_dir`. Returns (rows loaded, profiling report)."""
    files_dir = Path(files_dir)
    profile: dict = {"province": province}

    # 1. Map file and projection.
    info = gpkg.read_layer_info(files_dir / GPKG)
    if info["srs"] not in ACCEPTED_SRS:
        raise SchemaError(f"{GPKG}: unexpected projection {info['srs']}")
    profile["projection"] = info["srs"]

    # 2. Components, to find which polygons belong to the province.
    components: list[dict] = []
    poly_provinces: dict[int, set[str]] = defaultdict(set)
    for row in read_dicts(files_dir / CMP, CMP_COLUMNS):
        poly_id = int(row["POLY_ID"])
        prov = codes.clean_text(row["PROVINCE"])
        if prov:
            poly_provinces[poly_id].add(prov)
        components.append(
            {
                "poly_id": poly_id,
                "cmp": int(row["CMP"]),
                "cmp_id": row["CMP_ID"].strip(),
                "soil_id": row["SOIL_ID"].strip(),
                "percent": codes.clean_number(row["PERCENT_"]),
                "slope": codes.clean_text(row["SLOPE"]),
                "stone": codes.clean_text(row["STONE"]),
                "locsf": codes.clean_text(row["LOCSF"]),
                "province": prov,
            }
        )

    # 3. Polygons: keep those with components in the province, and those with
    #    no components that sit inside the rough province outline.
    shape = coverage.outline(province)
    polygons = []
    seen = 0
    for poly_id, geom in gpkg.iter_polygons(files_dir / GPKG):
        seen += 1
        provs = poly_provinces.get(poly_id)
        if provs:
            if province not in provs:
                continue
            prov = province
        elif shape is not None and shape.contains(geom.representative_point()):
            prov = None
        else:
            continue
        minx, miny, maxx, maxy = geom.bounds
        polygons.append((poly_id, prov, minx, miny, maxx, maxy, shapely.to_wkb(geom)))
    kept_ids = {p[0] for p in polygons}
    if not any(p[1] for p in polygons):
        raise SchemaError(f"no soil polygons found for province {province}")
    profile["polygons_in_file"] = seen
    profile["polygons_with_soil"] = sum(1 for p in polygons if p[1])
    profile["polygons_without_soil"] = sum(1 for p in polygons if p[1] is None)
    profile["polygons_in_other_provinces_too"] = sum(
        1 for pid in kept_ids if len(poly_provinces.get(pid, ())) > 1
    )

    components = [c for c in components if c["poly_id"] in kept_ids]
    soil_ids = {c["soil_id"] for c in components}
    cmp_ids = {c["cmp_id"] for c in components}

    percent_sums: Counter[int] = Counter()
    for c in components:
        percent_sums[c["poly_id"]] += c["percent"] or 0
    profile["polygons_percent_not_100"] = sum(1 for v in percent_sums.values() if abs(v - 100) > 1)

    # 4. Soil names, restrictions and layers for the soils we use.
    names: dict[str, dict] = {}
    found: dict[str, Counter] = {k: Counter() for k in ("drainage", "watertbl", "kind",
                                                       "restr_type")}
    for row in read_dicts(files_dir / SNT, SNT_COLUMNS):
        soil_id = row["SOIL_ID"].strip()
        if soil_id not in soil_ids:
            continue
        rec = {
            "soil_id": soil_id,
            "soil_name": codes.clean_text(row["SOILNAME"]),
            "kind": codes.clean_text(row["KIND"]),
            "watertbl": codes.clean_text(row["WATERTBL"]),
            "drainage": codes.clean_text(row["DRAINAGE"]),
            "restr_type": codes.clean_text(row["RESTR_TYPE"]),
        }
        names[soil_id] = rec
        for key, counter in found.items():
            counter[row[key.upper()]] += 1

    crt: dict[str, dict] = {}
    for row in read_dicts(files_dir / CRT, CRT_COLUMNS):
        cmp_id = row["CMP_ID"].strip()
        if cmp_id in cmp_ids:
            crt[cmp_id] = {
                "cmp_id": cmp_id,
                "depth_class": _int(row["DEPTH"]),
                "restr_type": codes.clean_text(row.get("RESTR_TYPE")),
            }

    layers: dict[str, list[dict]] = defaultdict(list)
    not_applicable: Counter[str] = Counter()
    layer_count = 0
    for row in read_dicts(files_dir / SLT, SLT_COLUMNS):
        soil_id = row["SOIL_ID"].strip()
        if soil_id not in soil_ids:
            continue
        layer_count += 1
        rec = {"soil_id": soil_id, "layer_no": int(row["LAYER_NO"])}
        for col in SLT_NUMBERS:
            rec[col] = codes.clean_number(row[col.upper()])
            if rec[col] is None:
                not_applicable[col] += 1
        layers[soil_id].append(rec)
    for soil_layers in layers.values():
        soil_layers.sort(key=lambda r: r["layer_no"])

    # 5. Range checks on layer values (percent must be 0-100, density 0-3).
    out_of_range = Counter()
    for soil_layers in layers.values():
        for rec in soil_layers:
            for col in ("tsand", "tsilt", "tclay"):
                if rec[col] is not None and not 0 <= rec[col] <= 100:
                    out_of_range[col] += 1
                    rec[col] = None
            if rec["bd"] is not None and not 0 < rec["bd"] <= 3:
                out_of_range["bd"] += 1
                rec["bd"] = None

    # 6. Scoring inputs per component.
    features = [
        component_features(c, names.get(c["soil_id"]), crt.get(c["cmp_id"]),
                           layers.get(c["soil_id"], []))
        for c in components
    ]

    profile.update(
        {
            "components": len(components),
            "components_without_soil_name": sum(1 for c in components
                                                if c["soil_id"] not in names),
            "components_without_depth_row": sum(1 for c in components
                                                if c["cmp_id"] not in crt),
            "components_non_soil": sum(1 for f in features if f["kind"] == "N"),
            "soil_names": len(names),
            "soil_layers": layer_count,
            "layer_values_not_applicable": {
                k: f"{100 * v / layer_count:.1f}%" for k, v in not_applicable.items()
            } if layer_count else {},
            "layer_values_out_of_range": dict(out_of_range),
            "codes_found": {k: dict(v) for k, v in found.items()},
            "codes_not_on_official_list": {
                "drainage": sorted(k for k in found["drainage"]
                                   if codes.clean_text(k) and k.strip() not in codes.DRAINAGE),
                "watertbl": sorted(k for k in found["watertbl"]
                                   if codes.clean_text(k) and k.strip() not in codes.WATER_TABLE),
                "kind": sorted(k for k in found["kind"]
                               if codes.clean_text(k) and k.strip() not in codes.KIND),
                "restr_type": sorted(k for k in found["restr_type"]
                                     if codes.clean_text(k) and k.strip() not in codes.RESTRICTION),
            },
        }
    )

    # 7. Replace the tables in one transaction.
    with transaction(con):
        for table in ("soil_component_features", "soil_layers", "soil_crt", "soil_names",
                      "soil_components", "soil_polygons"):
            con.execute(f"DELETE FROM {table}")
        con.executemany(
            "INSERT INTO soil_polygons (poly_id, province, min_x, min_y, max_x, max_y, geom_wkb) "
            "VALUES (?,?,?,?,?,?,?)",
            polygons,
        )
        con.executemany(
            "INSERT INTO soil_components (poly_id, cmp, cmp_id, soil_id, percent, slope, stone, "
            "locsf, province) VALUES (:poly_id,:cmp,:cmp_id,:soil_id,:percent,:slope,:stone,"
            ":locsf,:province)",
            components,
        )
        con.executemany(
            "INSERT INTO soil_names (soil_id, soil_name, kind, watertbl, drainage, restr_type) "
            "VALUES (:soil_id,:soil_name,:kind,:watertbl,:drainage,:restr_type)",
            list(names.values()),
        )
        con.executemany(
            "INSERT INTO soil_crt (cmp_id, depth_class, restr_type) "
            "VALUES (:cmp_id,:depth_class,:restr_type)",
            list(crt.values()),
        )
        con.executemany(
            "INSERT INTO soil_layers (soil_id, layer_no, udepth, ldepth, tsand, tsilt, tclay, "
            "bd, cofrag, ksat, orgcarb) VALUES (:soil_id,:layer_no,:udepth,:ldepth,:tsand,"
            ":tsilt,:tclay,:bd,:cofrag,:ksat,:orgcarb)",
            [rec for soil_layers in layers.values() for rec in soil_layers],
        )
        con.executemany(
            "INSERT INTO soil_component_features (poly_id, cmp, soil_id, soil_name, percent, "
            "kind, drainage, watertbl, wetland, clay_pct, sand_pct, bd, depth_class, restr_type, "
            "slope, locsf) VALUES (:poly_id,:cmp,:soil_id,:soil_name,:percent,:kind,:drainage,"
            ":watertbl,:wetland,:clay_pct,:sand_pct,:bd,:depth_class,:restr_type,:slope,:locsf)",
            features,
        )
    return len(polygons) + len(components), profile
