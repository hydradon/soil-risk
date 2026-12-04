"""Rough province outlines, used only for soil map polygons that have no soil components.

Alberta's borders are straight lines, except the south-west border, which follows
the mountains. Here that part is a straight line from (120 W, 53.9 N) to
(114.06 W, 49 N). This is an approximation (docs/adr/0004). It is used only to
decide whether a polygon without soil data counts as inside the covered area.
"""

from __future__ import annotations

from shapely.geometry import Polygon

OUTLINES = {
    "AB": Polygon(
        [(-110.0, 49.0), (-110.0, 60.0), (-120.0, 60.0), (-120.0, 53.9), (-114.06, 49.0)]
    ),
}

# The straight borders as a box (min lon, min lat, max lon, max lat), with a
# small margin. All of the province is inside it. Points outside it are refused
# for every polygon, because some soil polygons reach past the border.
BOUNDS = {
    "AB": (-120.01, 48.99, -109.99, 60.01),
}


def outline(province: str) -> Polygon | None:
    return OUTLINES.get(province)


def bounds(province: str) -> tuple[float, float, float, float] | None:
    return BOUNDS.get(province)
