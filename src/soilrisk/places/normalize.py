"""Make place names comparable: case, accents, punctuation and common short forms."""

from __future__ import annotations

import re
import unicodedata

_SHORT_FORMS = {
    "st": "saint",
    "ste": "sainte",
    "mt": "mount",
    "ft": "fort",
}

PROVINCES = {
    "AB": "Alberta",
    "BC": "British Columbia",
    "MB": "Manitoba",
    "NB": "New Brunswick",
    "NL": "Newfoundland and Labrador",
    "NS": "Nova Scotia",
    "NT": "Northwest Territories",
    "NU": "Nunavut",
    "ON": "Ontario",
    "PE": "Prince Edward Island",
    "QC": "Quebec",
    "SK": "Saskatchewan",
    "YT": "Yukon",
}


def normalize_name(name: str) -> str:
    text = unicodedata.normalize("NFKD", name)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower().replace("'", "").replace("’", "")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    words = [_SHORT_FORMS.get(w, w) for w in text.split()]
    return " ".join(words)


_PROVINCE_LOOKUP = {code.lower(): code for code in PROVINCES}
_PROVINCE_LOOKUP.update({normalize_name(n): code for code, n in PROVINCES.items()})
_PROVINCE_LOOKUP.update({"nf": "NL", "pei": "PE", "yukon territory": "YT", "quebec": "QC"})


def province_code(value: str | None) -> str | None:
    """Turn 'ab', 'Alberta' or 'AB' into 'AB'. Returns None if unknown."""
    if not value:
        return None
    return _PROVINCE_LOOKUP.get(normalize_name(value))
