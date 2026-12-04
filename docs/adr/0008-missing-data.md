# 0008. How we treat missing or unclear data

## Decision

Values marked "not applicable" (-9 or "-") and values flagged missing ("M") are stored empty, never as 0. Trace amounts ("T") count as 0 mm, and codes not on the official code lists count as unknown. A year counts only if 80% of its days have data, and a value needs at least 3 such years.

## Why

A missing value stored as 0 would make a place look safer. Environment Canada only records gusts of 31 km/h or more, so smaller gusts are invalid. The load found 45,629 of them; one airport station reported 0 km/h on 301 days in 2018.

## What we give up

Some places have fewer values. The score then uses only the parts that have data, and lowers its confidence.

## When to revisit

When Environment Canada changes its flags or its gust rule. Also when the 80% rule leaves out too many stations.
