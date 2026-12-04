# 0003. Where data is stored

## Decision

All cleaned data is stored in one SQLite file, `data/soilrisk.db`. Each new version of a downloaded file (soil map, station list, city list) is kept in `data/raw/<source>/<time>/`. Weather data from the ECCC API goes straight into the database.

## Why

SQLite needs no server and no setup. One file is easy to copy, back up and delete. The data for Alberta (about 100 MB) is small enough for it.

## What we give up

SQLite is not built for many writers at once, so two ingest runs should not run at the same time. The API cannot be spread over several machines that share one database.

## When to revisit

When the data grows a lot, for example for all of Canada. Also when several processes must write at the same time, or the API must run on more than one machine.
