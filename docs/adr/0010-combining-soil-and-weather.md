# 0010. Combining soil and weather

## Decision

score = 0.35 x soil + 0.35 x weather + 0.30 x soil x weather. If one part is missing, the same formula is used with the missing part set equal to the known part.

## Why

The last part means weak ground matters most when strong wind or heavy ice is also likely. With both parts known, weak soil with calm weather, or firm soil with strong wind, gives at most 0.35. Setting a missing part equal to the known part keeps the score on the same scale as other places.

## What we give up

The three numbers are guesses, like the other weights (ADR 0002). A missing part is only assumed, so the result comes with a warning and lower confidence.

## When to revisit

When failure records can show whether the combined part helps. The same records can show whether a missing part should be handled in another way.
