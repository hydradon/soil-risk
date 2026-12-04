# 0009. Choosing weather stations

## Decision

For each weather value, we use the nearest 3 stations within 150 km that have that value. Closer stations weigh more (1 / distance squared). Two stations within 2 km of each other are treated as one site.

## Why

One station alone may have gaps or be unusual, so we take an average. The distance weight keeps the nearest station the most important. An airport often has an old and a new station at the same place, and it should not count twice.

## What we give up

Hills, valleys and lakes between the place and the station are ignored. A warning appears when the nearest station is more than 50 km away. If no station is in range, the value is left out.

## When to revisit

When weather data on a regular map grid, or elevation data, is added. Either one could give better values between stations.
