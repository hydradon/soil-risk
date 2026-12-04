"""Soil code lists from the official AAFC CanSIS pages, checked 2026-12-04.

Sources:
- Drainage:   https://sis.agr.gc.ca/cansis/nsdb/soil/v2/snt/drainage.html
- Water table: https://sis.agr.gc.ca/cansis/nsdb/soil/v2/snt/watertbl.html
- Kind:       https://sis.agr.gc.ca/cansis/nsdb/soil/v2/snt/kind.html
- Restriction: https://sis.agr.gc.ca/cansis/nsdb/soil/v2/snt/restr_type.html
- Depth class: https://sis.agr.gc.ca/cansis/nsdb/slc/v3.2/crt/depth.html
- Slope:      https://sis.agr.gc.ca/cansis/nsdb/slc/v3.2/cmp/slope.html
- Surface form: https://sis.agr.gc.ca/cansis/nsdb/slc/v3.2/cmp/locsf.html
- Layer units: https://sis.agr.gc.ca/cansis/nsdb/soil/v2/slt/index.html

Codes that are not on the official lists (for example a blank drainage value,
or restriction type 'CY') are treated as unknown.
"""

from __future__ import annotations

# Values that mean "no value" in the SLC CSV files. '-' is "not applicable
# (rock, ice, water)". -9 is "not applicable" in the layer table.
NOT_APPLICABLE_TEXT = {"", "-", " "}
NOT_APPLICABLE_NUMBER = -9.0

DRAINAGE = {
    "VR": "very rapidly drained",
    "R": "rapidly drained",
    "W": "well drained",
    "MW": "moderately well drained",
    "I": "imperfectly drained",
    "P": "poorly drained",
    "VP": "very poorly drained",
}

WATER_TABLE = {
    "YB": "water table within 100 cm all year",
    "YG": "water table within 100 cm in the growing season",
    "YN": "water table within 100 cm outside the growing season",
    "YU": "water table within 100 cm, period not given",
    "NO": "no water table within 100 cm",
}

KIND = {
    "M": "mineral soil",
    "O": "organic soil (peat)",
    "U": "unclassified (for example rockland or very shallow soil)",
    "N": "non-soil (for example a lake or an airport)",
}

RESTRICTION = {
    "UN": "undifferentiated",
    "BN": "solonetzic B horizon",
    "SA": "salinity",
    "CT": "compact (basal) till",
    "OR": "ortstein horizon",
    "FP": "fragipan",
    "LI": "bedrock",
    "CR": "frozen (cryic) layer",
    "DU": "duric horizon",
    "PL": "placic horizon",
}

# Depth to bedrock or a root-restricting layer.
DEPTH_CLASS = {1: "under 25 cm", 2: "25 to 49 cm", 3: "50 to 74 cm", 4: "75 to 99 cm",
               5: "100 cm or more"}

SLOPE = {"A": "0-3%", "B": "4-9%", "C": "10-15%", "D": "16-30%", "E": "31-60%", "F": "over 60%"}

# Local surface form: three-character codes are wetlands
# (B bog, F fen, S swamp, M marsh). Single letters are mineral landforms.
WETLAND_PREFIXES = {"B": "bog", "F": "fen", "S": "swamp", "M": "marsh"}
# Bog forms tied to permafrost.
PERMAFROST_FORMS = {"B05", "B07", "B19", "B20"}


def clean_text(value: str | None) -> str | None:
    """Return None for blank and 'not applicable' codes, else the stripped code."""
    if value is None:
        return None
    value = value.strip()
    return None if value in NOT_APPLICABLE_TEXT else value


def clean_number(value: str | None) -> float | None:
    """Return None for blanks, '-' and -9, else the number."""
    text = clean_text(value)
    if text is None:
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return None if number == NOT_APPLICABLE_NUMBER else number


def is_wetland(locsf: str | None) -> bool:
    return bool(locsf) and len(locsf) == 3 and locsf[0] in WETLAND_PREFIXES and locsf[1:].isdigit()
