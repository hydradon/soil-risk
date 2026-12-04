# 0006. What the score means

## Decision

The score describes the long-term exposure of a place. It is not a forecast. Most weather values are averages over about 10 years of daily data, and freezing rain comes from climate normals.

## Why

Soil changes slowly, and so does the climate, and a ranking of places needs stable values. Recent precipitation is the only short-term part. It compares the last 14 days with the same time of year in the station's own history, and it is only 10% of the weather part.

## What we give up

The score does not warn about a storm next week. A very wet two weeks changes the score only a little.

## When to revisit

When short-term alerts are needed. That would need weather forecasts, which are a separate data source.
