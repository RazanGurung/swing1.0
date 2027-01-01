"""Monday calendar weeks DERIVED from complete daily history. The native weekly candles (Thursday-anchored, from the exchange and the deployed archive) are never shifted or replaced;
a Monday-based week exists only when all seven daily candles are present, contiguous and from one venue, and it always says it was derived."""
from . import config as C

DAY = 86_400_000
ORIGIN = "derived_from_1d"


def monday_weeks(daily_rows):
    """`daily_rows`: 1d candle dicts (any order). Yields one week per COMPLETE Monday..Sunday; partial weeks and any week with a gap, a duplicate-conflict or a mixed venue are omitted."""
    by_open = {}
    for r in sorted(daily_rows, key=lambda r: r["open_ms"]):
        by_open.setdefault(r["open_ms"], r)
    weeks = {}
    for t in by_open:
        weeks.setdefault((t - C.MONDAY_WEEK_ANCHOR_MS) // (7 * DAY) * (7 * DAY) + C.MONDAY_WEEK_ANCHOR_MS, []).append(t)
    for start in sorted(weeks):
        days = [by_open.get(start + i * DAY) for i in range(7)]
        if not all(days) or len({d["venue"] for d in days}) != 1:
            continue
        yield dict(asset=days[0]["asset"], interval="1w_monday", open_ms=start, close_ms=start + 7 * DAY - 1, o=days[0]["o"], h=max(d["h"] for d in days), l=min(d["l"] for d in days),
                   c=days[-1]["c"], v=sum(d["v"] for d in days), n=sum(d["n"] for d in days), origin=ORIGIN, venue=days[0]["venue"], market_type=days[0]["market_type"],
                   derived=True, derived_from="1d", components=7, first_seen_ms=max(d["first_seen_ms"] or 0 for d in days) or None, revision=0,
                   flags=["DERIVED_NOT_NATIVE", "MONDAY_CALENDAR_WEEK"] + sorted({f for d in days for f in d.get("flags", [])}))
