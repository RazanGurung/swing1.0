"""Phase 1: automated, read-only coverage and integrity audit of the canonical stores for BTC and ETH.

For every candle series it reports first/last observation, expected and actual unique counts, missing intervals, duplicate and conflicting rows, invalid rows, recoverable and
permanently unavailable gaps, the replay fidelity the series can support and the research it is suitable for. Calendar-aware: weekly candles open Monday 00:00 UTC and monthly
candles open on the first of the month. Books, marks and funding get gap-based reports, and a month-by-month capability matrix says which evidence level each period supports.
Nothing is copied: the report stores counts, ranges and content digests."""
import hashlib
import math
from collections import defaultdict

from . import config as C

RECOVERY_WINDOW_BARS = 5000            # the existing recovery source returns the latest 5,000 candles of an interval (history.py coverage())
TRAILING_GRACE_MS = 3_600_000          # the history lab's own one hour grace before a recent absence counts as a gap
MARK_GAP_MS = 35_000                   # the settlement simulator's own limit on mark spacing
BOOK_BUCKET_MS = 5_000
FUNDING_HOUR_MS = 3_600_000
BOOK_LATE_MS = 15_000                  # books received later than this after their stamp (Codex audit, 2026-12-27)
CANDLE_USES = {
    "1m": ["microstructure research", "path reconstruction for liquidation bounds"], "5m": ["path reconstruction for liquidation bounds", "intraday research"],
    "15m": ["intraday research"], "30m": ["intraday research"], "1h": ["intraday research", "funding-hour alignment"],
    "4h": ["directional forecasting", "market structure", "regime analysis", "model accuracy", "Fusion decision research (4h slots)"],
    "1d": ["regime analysis", "long-horizon context"], "1w": ["long-horizon context"], "1M": ["long-horizon context"]}


def validate_candle(interval, r):
    """None when the candle is internally valid on JEV's calendar grid, otherwise the reason."""
    try:
        if interval == "1M":
            # the deployed archive stamps monthly candles with its own 30 day source timestamps, which are not calendar months: only day-aligned opens and a later close are required
            if r["open_ms"] % 86_400_000 or r["close_ms"] <= r["open_ms"]:
                return "OFF_GRID_OPEN" if r["open_ms"] % 86_400_000 else "WRONG_CLOSE"
        elif not C.on_grid(interval, r["open_ms"]):
            return "OFF_GRID_OPEN"
        elif r["close_ms"] != C.close_ms(interval, r["open_ms"]):
            return "WRONG_CLOSE"
        vals = (r["o"], r["h"], r["l"], r["c"], r["v"])
        if not all(math.isfinite(x) for x in vals):
            return "NON_FINITE"
        if not 0 < r["l"] <= min(r["o"], r["c"]) <= max(r["o"], r["c"]) <= r["h"]:
            return "OHLC_INCONSISTENT"
        if r["v"] < 0 or r["n"] < 0:
            return "NEGATIVE_VOLUME_OR_COUNT"
    except (KeyError, TypeError):
        return "MALFORMED"
    return None


def _count_cells(interval, first_ms, last_ms):
    if interval == "1M":
        n, t = 0, C.grid_start("1M", first_ms)
        while t <= last_ms:
            n, t = n + 1, C.next_month(t)
        return n
    s = C.INTERVAL_MS[interval]
    return (C.grid_start(interval, last_ms) - C.grid_start(interval, first_ms)) // s + 1


def _fingerprint(r):
    return (r["close_ms"], r["o"], r["h"], r["l"], r["c"], r["v"], r["n"])


def candle_series(source, asset, interval, as_of_ms):
    """One streaming pass. Returns the report dict (no candle values)."""
    if interval == "1M":
        return _native_monthly(source, asset, as_of_ms)
    first = last = None
    dup = conflict = invalid = 0
    gaps = []                                    # (first_missing_open, last_missing_open)
    prev = None
    n_unique = 0
    reasons = defaultdict(int)
    origins = defaultdict(int)
    h = hashlib.sha256()
    for r in source.rows(asset, interval):
        bad = validate_candle(interval, r)
        if bad:
            invalid += 1
            reasons[bad] += 1
            continue
        if prev is not None and r["open_ms"] == prev["open_ms"]:
            if _fingerprint(r) == _fingerprint(prev):
                dup += 1
            else:
                conflict += 1
            continue
        if prev is not None:
            expect = C.next_open(interval, prev["open_ms"])
            if r["open_ms"] > expect:
                gaps.append((expect, _before(interval, r["open_ms"])))
        if first is None:
            first = r["open_ms"]
        last = r["open_ms"]
        h.update(C.dump([r["open_ms"], *_fingerprint(r)]).encode())
        h.update(b"\n")
        origins[(r.get("venue") or "UNRECORDED") + "/" + ("recovered" if r.get("recovered") else "canonical")] += 1
        n_unique += 1
        prev = r
    actual = n_unique
    expected = _count_cells(interval, first, last) if first is not None else 0
    missing = sum(_count_cells(interval, a, b) for a, b in gaps)
    # a closed candle after the last stored one (up to as_of minus availability) is also missing; it is reported separately as `trailing_missing`
    trailing = 0
    if last is not None:
        horizon = as_of_ms - TRAILING_GRACE_MS             # candles closed less than the grace ago are not yet "missing"
        t = C.next_open(interval, last)
        if interval == "1M":
            while C.close_ms(interval, t) + 1 <= horizon:
                trailing, t = trailing + 1, C.next_open(interval, t)
        elif C.close_ms(interval, t) + 1 <= horizon:
            trailing = (horizon - (C.close_ms(interval, t) + 1)) // C.INTERVAL_MS[interval] + 1
    window_start = as_of_ms - RECOVERY_WINDOW_BARS * (C.INTERVAL_MS.get(interval) or 30 * 86_400_000)
    recoverable = unrecoverable = 0
    for a, b in gaps:
        if a >= window_start:
            recoverable += 1
        else:
            unrecoverable += 1
    return dict(asset=asset, interval=interval, first_ms=first, last_ms=last, expected=expected, actual=actual, missing=missing, duplicates=dup, conflicts=conflict, late=0,
                invalid=invalid, invalid_reasons=dict(reasons), gaps=len(gaps), recoverable_gaps=recoverable, unrecoverable_gaps=unrecoverable, trailing_missing=trailing,
                origins=dict(origins), gap_ranges=[[a, b] for a, b in gaps[:50]], gap_ranges_truncated=len(gaps) > 50, digest=h.hexdigest(),
                lateness="NOT_ASSESSABLE: the store records one save time per snapshot, not a per-candle receipt time",
                completeness=(actual / expected) if expected else 0.0)


def _native_monthly(source, asset, as_of_ms):
    """Monthly candles carry the SOURCE's own timestamps (the archive steps them by 30 days, which drifts from the calendar and is discontinuous at known points). They are not reinterpreted
    as calendar months, so no completeness is claimed: the report lists the spacing actually observed and every discontinuity, and says the grid is not assessed."""
    from datetime import datetime, timezone
    first = last = prev = None
    invalid = dup = conflict = n = aligned = 0
    reasons, spacing, breaks = defaultdict(int), defaultdict(int), []
    h = hashlib.sha256()
    for r in source.rows(asset, "1M"):
        bad = validate_candle("1M", r)
        if bad:
            invalid += 1
            reasons[bad] += 1
            continue
        if prev is not None and r["open_ms"] == prev["open_ms"]:
            dup += _fingerprint(r) == _fingerprint(prev)
            conflict += _fingerprint(r) != _fingerprint(prev)
            continue
        if prev is not None:
            d = (r["open_ms"] - prev["open_ms"]) / 86_400_000
            spacing[d] += 1
            if d != 30:
                breaks.append([prev["open_ms"], r["open_ms"], d])
        d0 = datetime.fromtimestamp(r["open_ms"] / 1000, timezone.utc)
        aligned += d0.day == 1
        first = r["open_ms"] if first is None else first
        last = r["open_ms"]
        h.update(C.dump([r["open_ms"], *_fingerprint(r)]).encode())
        h.update(b"\n")
        n += 1
        prev = r
    return dict(asset=asset, interval="1M", first_ms=first, last_ms=last, expected=n, actual=n, missing=0, duplicates=dup, conflicts=conflict, late=0, invalid=invalid,
                invalid_reasons=dict(reasons), gaps=0, recoverable_gaps=0, unrecoverable_gaps=0, trailing_missing=0, gap_ranges=[], gap_ranges_truncated=False, digest=h.hexdigest(),
                lateness="NOT_ASSESSABLE: the store records one save time per snapshot, not a per-candle receipt time", completeness=None,
                grid="NATIVE_SOURCE_TIMESTAMPS", grid_assessment="NOT_ASSESSED: native monthly timestamps are not calendar months, so missing months cannot be counted",
                spacing_days={str(k): v for k, v in sorted(spacing.items())}, discontinuities=breaks[:50], discontinuities_total=len(breaks), calendar_month_start_opens=int(aligned))


def _before(interval, open_ms):
    """Open time of the candle immediately before `open_ms` on the calendar grid."""
    if interval == "1M":
        t = C.grid_start("1M", open_ms - 1)
        return t
    return open_ms - C.INTERVAL_MS[interval]


def fidelity_of(interval, completeness):
    if completeness is None:
        return "NATIVE_GRID_NOT_ASSESSED"
    if completeness == 0:
        return "NONE"
    return "LEVEL_1_CANDLE" if completeness >= 0.99 else "LEVEL_1_CANDLE_WITH_GAPS"


def stream_gaps(times, tolerance_ms, cadence_ms):
    """Gap list for an irregular stream: (start, end, missing_cells)."""
    prev, out, n, first, last = None, [], 0, None, None
    for t in times:
        n += 1
        first = t if first is None else first
        last = t
        if prev is not None and t - prev > tolerance_ms:
            out.append((prev, t, max(1, round((t - prev) / cadence_ms) - 1)))
        prev = t
    return n, first, last, out


def _stream_report(asset, name, times, tolerance_ms, cadence_ms, as_of_ms, late=0):
    n, first, last, gaps = stream_gaps(times, tolerance_ms, cadence_ms)
    missing = sum(g[2] for g in gaps)
    return dict(asset=asset, interval=name, first_ms=first, last_ms=last, expected=n + missing, actual=n, missing=missing, duplicates=0, conflicts=0, late=late, invalid=0,
                invalid_reasons={}, gaps=len(gaps), recoverable_gaps=0, unrecoverable_gaps=len(gaps), trailing_missing=0, gap_ranges=[[g[0], g[1]] for g in gaps[:50]],
                gap_ranges_truncated=len(gaps) > 50, digest=None, longest_gap_ms=max([g[1] - g[0] for g in gaps], default=0),
                lateness=f"{late} observations received more than {BOOK_LATE_MS} ms after their stamp" if late else "none observed",
                completeness=(n / (n + missing)) if n else 0.0)


def event_reports(sources, as_of_ms):
    out = []
    if sources.events.available():
        for a in C.ASSETS:
            times, late = [], 0
            for b in sources.events.books(a, asof_ms=as_of_ms):
                times.append(b["t"])
                late += b["seen"] - b["t"] > BOOK_LATE_MS
            rep = _stream_report(a, "books_5s", times, 6 * BOOK_BUCKET_MS, BOOK_BUCKET_MS, as_of_ms, late)
            if rep["actual"]:
                out.append(("events", rep))
    if sources.feed.available():
        for a in C.ASSETS:
            marks = [m["t"] for m in sources.feed.marks(a, asof_ms=as_of_ms)]
            rep = _stream_report(a, "marks_10s", marks, MARK_GAP_MS, 10_000, as_of_ms)
            if rep["actual"]:
                out.append(("feed", rep))
            hours = [r["hour"] for r in sources.feed.rates(a, asof_ms=as_of_ms)]
            rep = _stream_report(a, "funding_1h", hours, FUNDING_HOUR_MS * 1, FUNDING_HOUR_MS, as_of_ms)
            if rep["actual"]:
                out.append(("feed", rep))
    return out


def _month(ms):
    return C.iso(C.grid_start("1M", ms))[:7]


def capability_matrix(sources, as_of_ms, candle_interval="4h", min_fraction=0.95):
    """Month by month evidence level per asset, from what the stores actually contain: LEVEL_3 needs books, a gapless-enough mark path and funding in that month; LEVEL_2 needs marks or
    funding; LEVEL_1 needs the 4h candles. The fractions are completeness of each stream inside the month."""
    out = {}
    for a in C.ASSETS:
        per = defaultdict(lambda: dict(candles=0, books=0, marks=0, funding=0))
        for r in sources.candles.rows(a, candle_interval):
            per[_month(r["open_ms"])]["candles"] += 1
        if sources.events.available():
            for b in sources.events.books(a, asof_ms=as_of_ms):
                per[_month(b["t"])]["books"] += 1
        if sources.feed.available():
            for m in sources.feed.marks(a, asof_ms=as_of_ms):
                per[_month(m["t"])]["marks"] += 1
            for r in sources.feed.rates(a, asof_ms=as_of_ms):
                per[_month(r["hour"])]["funding"] += 1
        rows = {}
        for month, c in sorted(per.items()):
            start = C.grid_start("1M", _month_ms(month))
            span = C.next_month(start) - start
            exp = dict(candles=span // C.INTERVAL_MS[candle_interval], books=span // BOOK_BUCKET_MS, marks=span // 10_000, funding=span // FUNDING_HOUR_MS)
            frac = {k: min(1.0, c[k] / exp[k]) if exp[k] else 0.0 for k in c}
            if frac["books"] >= min_fraction and frac["marks"] >= min_fraction and frac["funding"] >= min_fraction:
                level = "LEVEL_3_EXECUTION"
            elif frac["marks"] >= min_fraction or frac["funding"] >= min_fraction or frac["books"] >= min_fraction:
                level = "LEVEL_2_ENHANCED"
            elif frac["candles"] >= min_fraction:
                level = "LEVEL_1_CANDLE"
            else:
                level = "INSUFFICIENT" if c["candles"] else "NONE"
            rows[month] = dict(level=level, fractions={k: round(v, 4) for k, v in frac.items()}, counts=c)
        out[a] = rows
    return out


def _month_ms(month):
    y, m = int(month[:4]), int(month[5:7])
    from datetime import datetime, timezone
    return int(datetime(y, m, 1, tzinfo=timezone.utc).timestamp() * 1000)


def run(sources, db, now, as_of_ms=None, intervals=None, protocol=None):
    """Audit, then record one immutable coverage run plus a reference manifest per series. Returns the run summary."""
    from . import db as DB
    as_of = int(as_of_ms if as_of_ms is not None else now)
    intervals = intervals or (protocol["intervals"] if protocol else list(C.ALL_INTERVALS))
    series = []
    if sources.candles.available():
        for a in C.ASSETS:
            for iv in intervals:
                rep = candle_series(sources.candles, a, iv, as_of)
                rep["source"] = "candles"
                rep["fidelity"] = fidelity_of(iv, rep["completeness"]) if rep["actual"] else "NONE"
                rep["uses"] = CANDLE_USES.get(iv, []) if rep["actual"] else []
                series.append(rep)
    for src, rep in event_reports(sources, as_of):
        rep["source"] = src
        rep["fidelity"] = "LEVEL_2_OR_3_INPUT" if rep["actual"] else "NONE"
        rep["uses"] = {"books_5s": ["spread and depth for execution-grade research"], "marks_10s": ["liquidation path", "mark price research"], "funding_1h": ["funding cost research"]}[rep["interval"]]
        series.append(rep)
    matrix = capability_matrix(sources, as_of) if sources.candles.available() else {}
    summary = dict(as_of_ms=as_of, as_of=C.iso(as_of), stores=sources.status(), series=len(series), venue=sources.candles.venue, market_type=sources.candles.market_type,
                   venue_note=None if sources.candles.venue != "UNRECORDED" else "the canonical store does not record the venue; confirm before treating series as one market",
                   monthly_candle_note="monthly candles keep the archive's native 30 day source timestamps and are NOT reinterpreted as calendar months; their grid is reported (spacing, discontinuities) but not assessed for completeness",
                   totals=dict(missing=sum(s["missing"] for s in series), duplicates=sum(s["duplicates"] for s in series), conflicts=sum(s["conflicts"] for s in series),
                               invalid=sum(s["invalid"] for s in series), recoverable_gaps=sum(s["recoverable_gaps"] for s in series),
                               unrecoverable_gaps=sum(s["unrecoverable_gaps"] for s in series)))
    body = dict(summary=summary, series=series, matrix=matrix)
    dig = C.digest(body)
    run_id = "COV-" + dig[:16]
    with DB.tx(db):
        if db.execute("SELECT 1 FROM rp_coverage_runs WHERE run_id=?", (run_id,)).fetchone():
            return dict(run_id=run_id, duplicate=True, summary=summary)
        db.execute("INSERT INTO rp_coverage_runs VALUES(?,?,?,?,?)", (run_id, as_of, int(now), dig, C.dump(dict(summary=summary, matrix=matrix))))
        for s in series:
            db.execute("INSERT INTO rp_coverage VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (run_id, s["source"], s["asset"], s["interval"], s["first_ms"], s["last_ms"], s["expected"], s["actual"],
                       s["missing"], s["duplicates"], s["conflicts"], s["late"], s["invalid"], s["recoverable_gaps"], s["unrecoverable_gaps"], s["fidelity"], C.dump(s["uses"]),
                       C.dump({k: v for k, v in s.items() if k not in ("asset", "interval", "source")})))
            if s["actual"]:
                mid = "M-" + C.sha(C.dump([s["source"], s["asset"], s["interval"], s["first_ms"], s["last_ms"], s["actual"], s.get("digest")]).encode())[:20]
                db.execute("INSERT OR IGNORE INTO rp_manifests VALUES(?,?,?,?,?,?,?,?,?,?,?)", (mid, "SERIES_REFERENCE", s["source"], s["asset"], s["interval"], s["first_ms"], s["last_ms"], s["actual"],
                           s.get("digest") or "STREAM_NOT_DIGESTED", C.dump(dict(venue=sources.candles.venue, market_type=sources.candles.market_type, run_id=run_id)), int(now)))
    return dict(run_id=run_id, duplicate=False, summary=summary)
