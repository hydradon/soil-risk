# 0002. How the score is calculated

## Decision

The score comes from simple rules (version `rules-v1`), not from a trained model. Each soil and weather value gets a score from 0 to 1, and the scores are added with fixed weights. The weights are in `src/soilrisk/scoring/config.py`.

## Why

There are no records of poles that failed, so there is nothing to train a model on. Rules are easy to read and to check by hand.

## What we give up

The weights are guesses. They have not been tested against real failures. So the score is a relative index for ranking places, not a probability of failure.

## When to revisit

When records of pole failures or outages become available. The model sits behind one interface (`RiskModel` in `src/soilrisk/scoring/model.py`), so a trained model can replace the rules without changing the API.
