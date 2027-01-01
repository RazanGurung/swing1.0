"""Read-only adapter for the Hyperliquid historical extension recovered on Ubuntu (a one-time prefix: native BTC and ETH perpetuals, candleSnapshot and fundingHistory).

Nothing is copied into a second market archive. The recovered file is opened with SQLite `mode=ro` and merged at read time, re-checked against the canonical stores on EVERY call (the
canonical first open and the live funding minimum hour move whenever the live collectors extend their history; nothing about the boundary is cached).

Rules, from the recovery note:
  candles   merged only BEFORE the canonical series' first open; the canonical (live) record is retained on any overlap and a disagreeing recovered row is quarantined, not emitted.
            Rows outside JEV's calendar grid (Hyperliquid weeklies start on Thursday, JEV's on Monday) are quarantined as OFF_GRID, never shifted. The earliest bar of a series may be partial.
  funding   (c, t) at the exact exchange timestamp; only events strictly below the live rates' minimum hour for that asset; `live_rule_exception=1` rows are skipped (strict research);
            a rate is never counted twice for one settlement; no zeros are synthesised.
  time      `retrieved_ms` is the receipt time of the backfill and is NOT availability. Candle availability keeps JEV's own close + delay rule. A funding rate's availability is ASSUMED to be its
            exchange timestamp (the original receipt time is unknown) and every such row says so. Every row is prospective=0: HISTORICAL_RECOVERED evidence only, never live or prospective.
Table names are discovered from column signatures and the adapter refuses a file whose layout it does not recognise (SourceUnavailable) instead of guessing."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from . import config as C
from .coverage import validate_candle
from .sources import SourceUnavailable, ro

VENUE = "HYPERLIQUID"
ORIGIN = "recovered_hyperliquid"
EVIDENCE = "HISTORICAL_RECOVERED"
BAR_COLS = {"k", "t"}
FUND_COLS = {"c", "t", "h", "rate", "premium"}
JSON_COLS = ("row", "body", "data", "json")


def _columns(db, table):
    return [r[1] for r in db.execute(f'pragma table_info("{table}")')]


class RecoveredHistory:
    def __init__(self, path):
        self.path = Path(path)
        self.bars_table = self.funding_table = self.row_col = None
        self.has_prospective = self.has_exception = False
        if self.path.is_file():
            self._discover()

    def available(self):
        return self.bars_table is not None

    def _discover(self):
        with closing(ro(self.path)) as db:
            for (t,) in db.execute("select name from sqlite_master where type='table'"):
                cols = _columns(db, t)
                if BAR_COLS <= set(cols) and any(c in cols for c in JSON_COLS) and "rate" not in cols:
                    self.bars_table, self.row_col = t, next(c for c in JSON_COLS if c in cols)
                    self.has_prospective = "prospective" in cols
                elif FUND_COLS <= set(cols):
                    self.funding_table = t
                    self.has_exception = "live_rule_exception" in cols
                    self.funding_has_prospective = "prospective" in cols
        if self.path.is_file() and self.bars_table is None:
            raise SourceUnavailable(f"{self.path.name}: no table with the recovered bar layout (k, t, JSON row) was found; refusing to guess")

    def keys(self):
        if not self.available():
            return []
        with closing(ro(self.path)) as db:
            return [r[0] for r in db.execute(f'select distinct k from "{self.bars_table}"')]

    # ---- candles --------------------------------------------------------------------------------------------------------------------
    def rows(self, asset, interval, before_ms=None):
        """Recovered rows of one series, oldest first, as (row dict | None, reason, retrieved_ms). Nothing is filtered by the canonical boundary here."""
        if not self.available():
            return
        sql = f'select t,"{self.row_col}",retrieved_ms{",prospective" if self.has_prospective else ""} from "{self.bars_table}" where k=?'
        args = [f"{asset}:{interval}"]
        if before_ms is not None:
            sql, args = sql + " and t<?", args + [before_ms]
        with closing(ro(self.path)) as db:
            retrieved = "retrieved_ms" in _columns(db, self.bars_table)
            if not retrieved:
                sql = sql.replace(",retrieved_ms", ",NULL")
            for rec in db.execute(sql + " order by t", args):
                t, raw, got = rec[0], rec[1], rec[2]
                if self.has_prospective and rec[3] != 0:
                    yield None, "PROSPECTIVE_FLAG_SET", got, t
                    continue
                try:
                    r = json.loads(raw)
                    row = dict(asset=asset, interval=interval, open_ms=int(r[0]), close_ms=int(r[1]), o=float(r[2]), h=float(r[3]), l=float(r[4]), c=float(r[5]), v=float(r[6]), n=int(r[7]),
                               origin=ORIGIN, first_seen_ms=got, revision=0, venue=VENUE, market_type="PERPETUAL", evidence=EVIDENCE, recovered=True, flags=[])
                except (ValueError, TypeError, IndexError):
                    yield None, "MALFORMED_ROW", got, t
                    continue
                if row["open_ms"] != t:
                    yield None, "KEY_OPEN_MISMATCH", got, t
                    continue
                why = validate_candle(interval, row)
                yield (row, None, got, t) if why is None else (None, why, got, t)


class MergedCandles:
    """The canonical CandleSource with the recovered prefix merged in front of it. Same interface as CandleSource; canonical rows are never altered or duplicated."""

    def __init__(self, canonical, recovered):
        self.canonical, self.recovered = canonical, recovered
        self.venue, self.market_type = canonical.venue, canonical.market_type
        self.report = {}                                 # (asset, interval) -> what the last read merged and quarantined

    def available(self):
        return self.canonical.available() or self.recovered.available()

    @property
    def generation(self):
        return self.canonical.generation

    def pin(self):
        return self.canonical.pin()

    def check_generation(self):
        return self.canonical.check_generation()

    def keys(self):
        return sorted(set(self.canonical.keys()) | set(self.recovered.keys()))

    def rows(self, asset, interval, start_ms=None, end_ms=None):
        first = next((r["open_ms"] for r in self.canonical.rows(asset, interval)), None)      # recomputed on every call: the live boundary moves
        rep = dict(canonical_first_open_ms=first, merged=0, quarantined=[], overlap_agreeing=0, inside_live_range_not_merged=0)
        self.report[(asset, interval)] = rep
        if self.recovered.available():
            live = {}
            first_bar = True
            for row, why, got, t in self.recovered.rows(asset, interval):
                if row is None:
                    rep["quarantined"].append((t, why))
                    continue
                if first is not None and t >= first:
                    live = live or {r["open_ms"]: r for r in self.canonical.rows(asset, interval, first, None)}
                    mine = live.get(t)
                    if mine is None:
                        rep["inside_live_range_not_merged"] += 1
                    elif all(mine[k] == row[k] for k in ("o", "h", "l", "c", "v", "n")):
                        rep["overlap_agreeing"] += 1                 # the live record is the one that is kept
                    else:
                        rep["quarantined"].append((t, "OVERLAP_DISAGREES_WITH_LIVE_RECORD"))
                    continue
                if first_bar:
                    row["flags"].append("EARLIEST_BAR_MAY_BE_PARTIAL")
                    first_bar = False
                if (start_ms is not None and t < start_ms) or (end_ms is not None and t > end_ms):
                    continue
                rep["merged"] += 1
                yield row
        yield from self.canonical.rows(asset, interval, start_ms, end_ms)

    def digest(self, asset, interval, start_ms=None, end_ms=None):
        from .sources import content_digest
        return content_digest(([r[k] for k in ("open_ms", "close_ms", "o", "h", "l", "c", "v", "n")] for r in self.rows(asset, interval, start_ms, end_ms)))


class RecoveredFunding:
    """Funding events from the recovered extension, filtered to what strict research may use. Availability of a rate is its exchange timestamp (assumed; the original receipt time is unknown)."""

    def __init__(self, recovered, feed):
        self.recovered, self.feed = recovered, feed

    #: hours the exchange itself returned no event for, after independent direct re-checks (both assets), as reported with the recovery. They are reported as source gaps, never filled.
    KNOWN_UNAVAILABLE_AT_SOURCE_MS = (1_688_330_400_000, 1_692_820_800_000, 1_723_726_800_000)       # 2023-07-02T20Z, 2023-08-23T20Z, 2024-08-15T13Z

    def spacing(self, asset, known_unavailable_ms=None, below_ms=None):
        """What the recovered funding actually looks like: the observed spacing (early settlements are eight hours apart, later ones hourly), the hours the source confirmed it never published,
        and every other gap, which stays unexplained. Nothing is interpolated and no zero is synthesised; availability is the ASSUMED exchange timestamp, which no check has verified."""
        known = set(self.KNOWN_UNAVAILABLE_AT_SOURCE_MS if known_unavailable_ms is None else known_unavailable_ms)
        ts = sorted(r["hour"] for r in self.rates(asset, end_ms=below_ms) if r["recovered"])
        spacing, unexplained, hour = {}, [], 3_600_000
        for a, b in zip(ts, ts[1:]):
            d = b - a
            spacing[str(d / hour)] = spacing.get(str(d / hour), 0) + 1
            if d in (hour, 8 * hour):
                continue                                      # the two cadences the source has used; anything else is a gap
            missing = [t for t in range(a + hour, b, hour) if t not in known]
            if missing:
                unexplained.append([missing[0], missing[-1]])
        confirmed = sorted(t for t in known if ts and ts[0] < t < ts[-1])
        return dict(asset=asset, events=len(ts), first_ms=ts[0] if ts else None, last_ms=ts[-1] if ts else None, spacing_hours=spacing, known_unavailable_at_source=confirmed,
                    unexplained_gaps=unexplained, synthesised_rows=0, availability_basis="EVENT_TIME_ASSUMED: the original receipt time is unknown and retrieved_ms is the backfill time",
                    availability_verified=False)

    def live_min_hour(self, asset):
        return min((r["hour"] for r in self.feed.rates(asset)), default=None) if self.feed.available() else None

    def rates(self, asset, start_ms=None, end_ms=None, asof_ms=None):
        """Recovered events (oldest first) plus the live hourly rates, never both for one settlement hour. Same dict shape as FeedSource.rates."""
        live_min = self.live_min_hour(asset)                    # re-read on every call
        report = dict(live_min_hour_ms=live_min, merged=0, skipped_live_rule_exception=0, skipped_not_below_live=0, skipped_duplicate_settlement=0, skipped_prospective=0)
        self.report = report
        if self.recovered.funding_table:
            used, sql = set(), f'select c,t,h,rate,premium,retrieved_ms{",live_rule_exception" if self.recovered.has_exception else ",0"}{",prospective" if self.recovered.funding_has_prospective else ",0"} from "{self.recovered.funding_table}" where c=? order by t'
            with closing(ro(self.recovered.path)) as db:
                for c, t, h, rate, premium, got, exc, prosp in db.execute(sql, (asset,)):
                    if prosp:
                        report["skipped_prospective"] += 1
                    elif exc:
                        report["skipped_live_rule_exception"] += 1
                    elif live_min is not None and h >= live_min:
                        report["skipped_not_below_live"] += 1
                    elif (c, h) in used:
                        report["skipped_duplicate_settlement"] += 1
                    elif (start_ms is not None and h < start_ms) or (end_ms is not None and h > end_ms) or (asof_ms is not None and t > asof_ms):
                        continue
                    else:
                        used.add((c, h))
                        report["merged"] += 1
                        yield dict(asset=c, hour=h, event_ms=t, source=ORIGIN, seen=t, seen_basis="EVENT_TIME_ASSUMED", retrieved_ms=got, rate=float(rate), premium=float(premium) if premium is not None else None,
                                   venue=VENUE, evidence=EVIDENCE, recovered=True)
        for r in self.feed.rates(asset, start_ms, end_ms, asof_ms):
            yield dict(r, seen_basis="RECORDED", recovered=False)
