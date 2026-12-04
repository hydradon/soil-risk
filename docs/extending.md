# Extending soilrisk

This page explains how to grow the project past its first version, and what it cannot do yet.

## Adding all of Canada

1. **Change the province setting and the outline.** The covered province is `province` in [`src/soilrisk/config.py`](../src/soilrisk/config.py) (now `"AB"`). The soil loader and the coverage check use one province at a time. To cover several provinces, change the code to accept a list of provinces. Then add an outline for each one in [`src/soilrisk/geo/coverage.py`](../src/soilrisk/geo/coverage.py). The outline is used for soil map polygons that have no soil data or that cross a border ([ADR 0004](adr/0004-area-covered.md)).
2. **Load the other provinces.** Run `soilrisk ingest run --source slc --force` after the change.
3. **Add SLC v2.2 for the north.** SLC v3.2 covers mainly the farming regions. SLC v2.2 covers the north, but its tables have a different layout. It needs a mapping step that turns its fields into the same soil inputs that v3.2 gives (drainage, water table, texture, depth, slope).
4. **Widen the station area.** Change `station_bbox` in [`src/soilrisk/config.py`](../src/soilrisk/config.py). Expect a much longer first weather download. The Alberta load fetched about 235 stations in about 5 minutes, with a 1-second pause between requests (`SOILRISK_REQUEST_DELAY_S`). The time grows with the number of stations.
5. **Check the weather ranges again.** The ranges were set on Alberta data and may not fit other regions ([ADR 0012](adr/0012-weather-ranges.md)).
6. **Check the "Alberta first" rule for city names.** When a name matches places in several provinces, places in the covered province come first ([ADR 0001](adr/0001-city-lookup.md)).

The database will also grow. See [ADR 0003](adr/0003-data-storage.md) for when SQLite may stop being a good fit.

## Adding a trained model

1. **Keep the `RiskModel` interface** in [`src/soilrisk/scoring/model.py`](../src/soilrisk/scoring/model.py). A model takes `Features` and returns a `RiskResult`. `RiskService` in [`src/soilrisk/service.py`](../src/soilrisk/service.py) accepts any model that follows this interface, so the API does not change.
2. **Record the inputs of each request.** The current version does not do this. Save the `Features` and the result, so they can later be matched with real events.
3. **Collect real failure or outage records**, with location and date.
4. **Train a model** on those records.
5. **Compare it with the rules** on records that the model did not see during training.
6. **Switch only if it is better.** Give the new model its own `model_version`, so results from the two models can be told apart.

## Known limits of this version

- The soil map is at 1:1,000,000. One polygon covers a large area, so it describes the area, not the pole site.
- Weather stations are far apart, and many are at airports.
- There are no pole details, such as age, rot or height.
- There is no elevation check between the pole and the station. We have no elevation data for the pole site yet.
- There is no data on ice thickness or soil moisture.
- The climate normals used for freezing rain are from 1981-2010.
