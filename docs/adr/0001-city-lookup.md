# 0001. How a city name becomes a location

## Decision

A city name is looked up in a local list of populated places in Canada, from GeoNames (licence CC BY 4.0). An online lookup, OpenStreetMap Nominatim, is off unless `GEOCODER_ENABLED=true` is set. Each online answer, including "not found", is cached and asked again only after 90 days.

## Why

The local list is fast, works offline and sends no data out. The online lookup sends at most 1 request per second, with only the place name and province. Places it finds stay in the local list, so they still work after the lookup is turned off.

## What we give up

The local list misses some neighbourhoods and small places. If no province is given and a name matches places in several provinces, Alberta comes first, and the others are listed in a warning.

## When to revisit

When "city not found" is common, the local list may need more places. When more provinces are covered, "Alberta first" will no longer fit.
