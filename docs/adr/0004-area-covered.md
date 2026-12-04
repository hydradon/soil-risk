# 0004. Area covered

## Decision

This version covers Alberta only. A point must be inside Alberta's straight borders (49 to 60 N, 110 to 120 W) and in a polygon with Alberta soil data (1,039 polygons). For polygons without soil data (29, mostly mountain parkland) and border polygons, the point must also be inside a rough outline.

## Why

Some polygons with only Alberta soil data reach past the border, for example past 60 N into the Northwest Territories, so the straight borders apply to every point. The rough outline adds a straight line for the mountain border. It decides for polygons that have no province code, or two.

## What we give up

Near the mountains, the straight line can take in a little of British Columbia or miss a little of Alberta. Points in polygons without soil data get a weather-only score, with a warning.

## When to revisit

When other provinces are added (see `docs/extending.md`). Also when an exact border file is added to replace the outline.
