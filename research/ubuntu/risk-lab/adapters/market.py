"""Read-only market context from the public paper feed: the venue's maximum leverage per coin, the last hourly funding rate and the rolling BTC/ETH return
correlation. Nothing is written to the feed. Used only in the heavy lane (which has read access to the feed) and stored with its recording time so a later
decision can only see context recorded at or before its own entry time."""
import math

import database as D

H = 3_600_000


def pearson(a, b):
    n = len(a)
    if n < 3:
        return None
    ma, mb = sum(a) / n, sum(b) / n
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va <= 0 or vb <= 0:
        return None
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb)


def hourly_closes(feed, coin, since_ms):
    rows = feed.execute("select t/3600000, mark, max(t) from marks where c=? and t>=? group by t/3600000 order by t/3600000", (coin, since_ms)).fetchall()
    return {r[0]: r[1] for r in rows}


def read_market(paths, now_ms, alloc, window_hours=168):
    records = {}
    latest = None
    with D.read_only(paths.paper_feed_db) as feed:
        for coin in ("BTC", "ETH"):
            m = feed.execute("select t, mark, maximum from marks where c=? order by t desc limit 1", (coin,)).fetchone()
            rate = feed.execute("select h, rate, seen from rates where c=? order by h desc limit 1", (coin,)).fetchone()
            body = {}
            if m:
                latest = max(latest or 0, m[0])
                body.update(max_venue_leverage=m[2], mark=m[1], mark_t=m[0])
            if rate:
                body.update(funding_rate_hourly=rate[1], funding_hour=rate[0], funding_seen=rate[2])
            records[coin] = body
        since = now_ms - window_hours * H
        a, b = hourly_closes(feed, "BTC", since), hourly_closes(feed, "ETH", since)
        feed.rollback()
    hours = sorted(set(a) & set(b))
    ra = [a[h2] / a[h1] - 1 for h1, h2 in zip(hours, hours[1:]) if h2 == h1 + 1 and a[h1]]
    rb = [b[h2] / b[h1] - 1 for h1, h2 in zip(hours, hours[1:]) if h2 == h1 + 1 and b[h1]]
    k = min(len(ra), len(rb))
    rho = pearson(ra[:k], rb[:k]) if k >= alloc["min_correlation_pairs"] else None
    if rho is None:
        records["BTC-ETH"] = dict(rho=alloc["prior_correlation"], source="PRIOR_INSUFFICIENT_DATA", pairs=k)
    else:
        records["BTC-ETH"] = dict(rho=rho, source="FEED_HOURLY_RETURNS", pairs=k, window_hours=window_hours)
    return dict(records=records, latest_mark_ms=latest)
