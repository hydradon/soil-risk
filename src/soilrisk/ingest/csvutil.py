"""CSV reading with a column check, so that a changed file layout stops the load."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Iterator
from pathlib import Path


class SchemaError(ValueError):
    """The file does not have the columns we expect. Nothing is loaded."""


def _decode(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def check_columns(name: str, header: Iterable[str], required: Iterable[str]) -> None:
    missing = [c for c in required if c not in set(header)]
    if missing:
        raise SchemaError(f"{name}: missing expected columns {missing}")


def read_dicts(
    path: Path, required: Iterable[str], skip_lines: int = 0
) -> Iterator[dict[str, str]]:
    """Yield rows as dicts after checking the header has the required columns."""
    text = _decode(Path(path).read_bytes())
    stream = io.StringIO(text)
    for _ in range(skip_lines):
        stream.readline()
    reader = csv.DictReader(stream)
    check_columns(Path(path).name, reader.fieldnames or [], required)
    yield from reader
