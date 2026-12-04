# 0013. What raises the score, and how to read it

## Decision

Every input is turned into a number from 0 to 1, where a higher number is worse for a pole. So a lower final score means lower risk, and a higher score means higher risk. The inputs were chosen from known causes of pole failure: wet or weak ground, shallow rock, slope, wind, ice and frost. The full method is in `docs/scoring.md`.

## Why

One direction for every input makes the score easy to read and to explain. Each response lists every input with its score, weight and share of the final score.

## What we give up

The score ranks places. It is not a probability, and 0 does not mean safe. Small gaps, such as 0.01 or 0.02, mean little, because the soil map and the station data are coarse.

## When to revisit

When failure or outage records can test which inputs really matter.
