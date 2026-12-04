# 0011. Reading the soil map without extra tools

## Decision

The soil map comes as a GeoPackage file, which is a SQLite file. We read it with Python's sqlite3 module and the shapely library, instead of installing GDAL or geopandas.

## Why

GDAL is large and can be hard to install. Our reader is short (`src/soilrisk/geo/gpkg.py`). Every load checks the map projection (NAD83, or WGS84) and stops if it is something else.

## What we give up

The reader supports only the plain GeoPackage geometry format. It cannot read other map file types, and it cannot convert between projections.

## When to revisit

When we need other map formats or projection changes. This may happen when SLC v2.2 or elevation data is added.
