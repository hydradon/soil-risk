"""Turn cleaned soil tables into one row of scoring inputs per component."""

from __future__ import annotations

from soilrisk.scoring import codes

TOP_CM = 0.0
BOTTOM_CM = 100.0


def layer_texture(layers: list[dict]) -> dict[str, float | None]:
    """Thickness-weighted clay %, sand % and bulk density over mineral layers in 0-100 cm.

    Organic surface layers have negative depths in the SLC layer table and are
    left out here; organic soils are handled by the soil kind.
    Each value is averaged only over layers that have it.
    """
    sums = {"clay": 0.0, "sand": 0.0, "bd": 0.0}
    weights = {"clay": 0.0, "sand": 0.0, "bd": 0.0}
    for layer in layers:
        top, bottom = layer.get("udepth"), layer.get("ldepth")
        if top is None or bottom is None or bottom <= top:
            continue
        top, bottom = max(top, TOP_CM), min(bottom, BOTTOM_CM)
        thickness = bottom - top
        if thickness <= 0:
            continue
        for key, column in (("clay", "tclay"), ("sand", "tsand"), ("bd", "bd")):
            value = layer.get(column)
            if value is not None:
                sums[key] += value * thickness
                weights[key] += thickness
    return {k: (sums[k] / weights[k] if weights[k] else None) for k in sums}


def component_features(component: dict, name_row: dict | None, crt_row: dict | None,
                       layers: list[dict]) -> dict:
    """Build the soil_component_features row for one component."""
    texture = layer_texture(layers)
    restriction = None
    if name_row is not None:
        restriction = name_row.get("restr_type")
    if restriction is None and crt_row is not None:
        # Fallback: the component table also has a restriction column in the CSV,
        # although the official page does not list it.
        restriction = crt_row.get("restr_type")
    locsf = component.get("locsf")
    return {
        "poly_id": component["poly_id"],
        "cmp": component["cmp"],
        "soil_id": component["soil_id"],
        "soil_name": name_row.get("soil_name") if name_row else None,
        "percent": component.get("percent"),
        "kind": name_row.get("kind") if name_row else None,
        "drainage": _known(name_row, "drainage", codes.DRAINAGE),
        "watertbl": _known(name_row, "watertbl", codes.WATER_TABLE),
        "wetland": 1 if codes.is_wetland(locsf) else 0,
        "clay_pct": texture["clay"],
        "sand_pct": texture["sand"],
        "bd": texture["bd"],
        "depth_class": crt_row.get("depth_class") if crt_row else None,
        "restr_type": restriction if restriction in codes.RESTRICTION else None,
        "slope": component.get("slope") if component.get("slope") in codes.SLOPE else None,
        "locsf": locsf,
    }


def _known(row: dict | None, key: str, allowed: dict) -> str | None:
    """Keep only codes on the official list. Anything else is unknown (None)."""
    if row is None:
        return None
    value = row.get(key)
    return value if value in allowed else None
