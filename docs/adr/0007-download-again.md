# 0007. How we decide to download again

## Decision

Before a download, we ask the server whether the file changed (ETag, Last-Modified, size). After a download, we compare the file fingerprint (sha256) with the last good file and skip the load if they match. A file is recorded as "last good" only after it loads.

## Why

This avoids large downloads when nothing changed. For weather, each station fetches only new days, plus the 14 days before its last real value, because recent values get corrected. Climate normals are fetched once a year.

## What we give up

Corrections older than 14 days are missed, as is a change hidden by wrong server headers (`--force` loads anyway). If the file layout changes, or a new station list has under 80% of the stored stations, the old data stays. A station that returned no rows is asked again only after 30 days.

## When to revisit

When a source publishes version numbers, we can use them. Also revisit if we find corrections older than 14 days.
