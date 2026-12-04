# 0012. Setting the weather ranges from Alberta data

## Decision

Each weather value is turned into a score from 0 to 1 using a fixed range. The ranges were widened so that Alberta stations spread across 0 to 1. The current values are in `src/soilrisk/scoring/config.py`.

## Why

The first ranges put most Alberta stations at the top. For example, the median for freeze-thaw days is 110 per year, but the first range ended at 100. A value that is the same for almost every place does not help to rank them.

## What we give up

The ranges describe Alberta, not a physical limit for poles. A score of 1 means "high for Alberta", not "unsafe".

## When to revisit

When other provinces are added, because ranges set on Alberta may not fit elsewhere. The ranges should then be checked against the new stations.
