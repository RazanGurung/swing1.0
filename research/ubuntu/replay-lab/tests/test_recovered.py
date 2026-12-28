"""The recovered Hyperliquid extension through the read-only adapter. SYNTHETIC files in the documented layout; nothing here is market data."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import synth
from replaylab import config as C
from replaylab import recovered as R
from replaylab import sources as S

B = synth.B
T0 = synth.EPOCH_4H
H = 3_600_000


def make(n_live=40, n_rec=50, with_recovered=True, **kw):
    """Canonical BTC 4h from bar 10 on; recovered BTC 4h bars 0..n_rec-1 (so bars 10.. overlap); live funding from hour 100."""
    allrows = synth.candles("BTC", "4h", T0, 10 + n_live)
    live_rows = allrows[10:]
    rates = {"BTC": [(T0 + h * H, T0 + h * H + 5000, 0.0001) for h in range(100, 140)]}
    home = synth.build_home(hot={("BTC", "4h"): live_rows}, rates=rates)
    if with_recovered:
        rec = Path(home) / "hl-history-20261228"
        rec.mkdir()
        db = sqlite3.connect(rec / "history.sqlite")
        db.execute("create table bars(k,t,row,retrieved_ms,prospective,primary key(k,t))")
        db.execute("create table funding(c,t,h,rate,premium,retrieved_ms,live_rule_exception,prospective,primary key(c,t))")
        db.execute("create table pages(id,body)")
        db.execute("create table verified(series,boundary,overlap)")
        for i, r in enumerate(allrows[:n_rec]):
            row = list(r)
            if i == 12:
                row[5] = round(row[5] * 1.01, 2)                    # disagrees with the live record
                row[3] = max(row[3], row[5])
            db.execute("insert into bars values(?,?,?,?,0)", ("BTC:4h", r[0], json.dumps(row), 1_800_000_000_000))
        w = synth.candles("BTC", "1w", T0, 3)
        for r in w:
            db.execute("insert into bars values(?,?,?,?,0)", ("BTC:1w", r[0] + 3 * 86_400_000, json.dumps([r[0] + 3 * 86_400_000] + r[1:]), 1))   # Thursday-anchored: off JEV's grid
        db.execute("insert into bars values(?,?,?,?,1)", ("BTC:4h", T0 - B, json.dumps([T0 - B, T0 - 1, 1, 2, 1, 2, 1, 1]), 1))   # prospective flag set
        db.execute("insert into bars values(?,?,?,?,0)", ("BTC:4h", T0 - 2 * B, "not json", 1))
        for h in (10, 20, 99, 100, 120):
            db.execute("insert into funding values(?,?,?,?,?,?,0,0)", ("BTC", T0 + h * H + 1, T0 + h * H, "0.00002", "0.0001", 5))
        db.execute("insert into funding values(?,?,?,?,?,?,1,0)", ("BTC", T0 + 30 * H + 1, T0 + 30 * H, "0.00003", "0.0", 5))     # live_rule_exception
        db.execute("insert into funding values(?,?,?,?,?,?,0,0)", ("BTC", T0 + 40 * H + 7, T0 + 40 * H, "0.00004", "0.0", 5))
        db.execute("insert into funding values(?,?,?,?,?,?,0,0)", ("BTC", T0 + 40 * H + 9, T0 + 40 * H, "0.00005", "0.0", 5))     # a second event for the same settlement hour
        db.commit()
        db.close()
    return Path(home)


def sources(home):
    return S.Sources(synth.paths_for(home))


class Recovered(unittest.TestCase):
    def test_without_the_file_nothing_changes(self):
        home = make(with_recovered=False)
        s = sources(home)
        self.assertIsNone(s.recovered)
        self.assertIs(s.funding, s.feed)
        self.assertEqual(len(list(s.candles.rows("BTC", "4h"))), 40)

    def test_recovered_bars_are_merged_only_before_the_canonical_first_open_without_duplicates(self):
        s = sources(make())
        rows = list(s.candles.rows("BTC", "4h"))
        opens = [r["open_ms"] for r in rows]
        self.assertEqual(opens, sorted(opens))
        self.assertEqual(len(opens), len(set(opens)), "a timestamp must appear once")
        self.assertEqual(opens[0], T0)
        self.assertEqual(len(rows), 50)                                  # 10 recovered + 40 canonical
        self.assertEqual({r["origin"] for r in rows[:10]}, {R.ORIGIN})
        self.assertTrue(all(r["origin"] != R.ORIGIN for r in rows[10:]))
        self.assertEqual({r["venue"] for r in rows[:10]}, {"HYPERLIQUID"})
        self.assertEqual({r["evidence"] for r in rows[:10]}, {"HISTORICAL_RECOVERED"})

    def test_the_live_record_wins_an_overlap_and_a_disagreement_is_quarantined(self):
        s = sources(make())
        list(s.candles.rows("BTC", "4h"))
        rep = s.candles.report[("BTC", "4h")]
        self.assertEqual(rep["merged"], 10)
        self.assertEqual(rep["overlap_agreeing"], 39)
        reasons = dict(rep["quarantined"])
        self.assertEqual(reasons[T0 + 12 * B], "OVERLAP_DISAGREES_WITH_LIVE_RECORD")
        canon = {r["open_ms"]: r for r in S.CandleSource(synth.paths_for(make()).history_dir).rows("BTC", "4h")}
        self.assertEqual(len(canon), 40)

    def test_prospective_malformed_and_off_grid_rows_are_quarantined_not_merged(self):
        s = sources(make())
        list(s.candles.rows("BTC", "4h"))
        reasons = dict(s.candles.report[("BTC", "4h")]["quarantined"])
        self.assertEqual(reasons[T0 - B], "PROSPECTIVE_FLAG_SET")
        self.assertEqual(reasons[T0 - 2 * B], "MALFORMED_ROW")
        list(s.candles.rows("BTC", "1w"))
        weekly = s.candles.report[("BTC", "1w")]
        self.assertEqual(weekly["merged"], 0)
        self.assertEqual(len(weekly["quarantined"]), 3)
        self.assertTrue(all(r == "OFF_GRID_OPEN" for _, r in weekly["quarantined"]))

    def test_the_first_recovered_bar_is_flagged_possibly_partial(self):
        s = sources(make())
        first = next(iter(s.candles.rows("BTC", "4h")))
        self.assertIn("EARLIEST_BAR_MAY_BE_PARTIAL", first["flags"])

    def test_the_boundary_is_rechecked_on_every_read(self):
        home = make()
        s = sources(home)
        self.assertEqual(len(list(s.candles.rows("BTC", "4h"))), 50)
        # the live store now extends further back: the recovered rows it covers must stop being merged, with no cached boundary
        earlier = synth.candles("BTC", "4h", T0, 5)
        store = Path(home) / "jev-lab" / "history" / "state" / "history.sqlite"
        db = sqlite3.connect(store)
        for r in earlier:
            db.execute("insert or replace into cold values(?,?,?,?,?)", ("BTC:4h", r[0], json.dumps(r), "archive", 1))
        db.commit()
        db.close()
        s2 = sources(home)
        rows = list(s2.candles.rows("BTC", "4h"))
        self.assertEqual(len({r["open_ms"] for r in rows}), len(rows))
        self.assertEqual(sum(r["origin"] == R.ORIGIN for r in rows), 0)           # nothing precedes the new first open any more
        rep = s2.candles.report[("BTC", "4h")]
        self.assertEqual(rep["canonical_first_open_ms"], T0)
        self.assertEqual(rep["inside_live_range_not_merged"], 5)                  # bars 5..9 now sit in a live-range gap: reported, never silently filled

    def test_the_recovered_file_is_opened_read_only_and_never_modified(self):
        home = make()
        path = Path(home) / "hl-history-20261228" / "history.sqlite"
        before = path.read_bytes()
        s = sources(home)
        list(s.candles.rows("BTC", "4h"))
        list(s.funding.rates("BTC"))
        self.assertEqual(path.read_bytes(), before)
        with self.assertRaises(sqlite3.OperationalError):
            c = S.ro(path)
            c.execute("insert into bars values('x',1,'[]',1,0)")

    def test_funding_uses_only_hours_below_the_live_minimum_and_never_a_rate_twice(self):
        s = sources(make())
        got = list(s.funding.rates("BTC"))
        rec = [r for r in got if r["recovered"]]
        hours = sorted((r["hour"] - T0) // H for r in rec)
        self.assertEqual(hours, [10, 20, 40, 99])                       # 100 and 120 are not below the live minimum (hour 100); the exception row is skipped
        self.assertEqual(len(hours), len(set(hours)), "one rate per settlement hour")
        rep = s.funding.report
        self.assertEqual(rep["skipped_live_rule_exception"], 1)
        self.assertEqual(rep["skipped_not_below_live"], 2)
        self.assertEqual(rep["skipped_duplicate_settlement"], 1)
        live = [r for r in got if not r["recovered"]]
        self.assertEqual(len(live), 40)
        self.assertEqual(min(r["hour"] for r in live), T0 + 100 * H)
        self.assertTrue(all(r["seen_basis"] == "EVENT_TIME_ASSUMED" and r["seen"] == r["event_ms"] for r in rec))
        self.assertTrue(all(r["retrieved_ms"] == 5 for r in rec))        # kept, but never used as availability

    def test_funding_availability_is_respected_as_of_a_cutoff_and_no_zero_is_invented(self):
        s = sources(make())
        early = list(s.funding.rates("BTC", asof_ms=T0 + 15 * H))
        self.assertEqual([(r["hour"] - T0) // H for r in early if r["recovered"]], [10])
        self.assertEqual(list(s.funding.rates("ETH")), [])               # an asset with no events yields none, not zeros
        missing_hour = {(r["hour"] - T0) // H for r in s.funding.rates("BTC")}
        self.assertNotIn(11, missing_hour)

    def test_an_unrecognised_layout_is_refused_instead_of_guessed(self):
        home = make(with_recovered=False)
        rec = Path(home) / "hl-history-20261228"
        rec.mkdir()
        db = sqlite3.connect(rec / "history.sqlite")
        db.execute("create table something(a,b)")
        db.commit()
        db.close()
        with self.assertRaises(S.SourceUnavailable):
            sources(home)

    def test_coverage_reports_the_recovered_prefix_as_a_separate_origin_with_a_mixed_venue(self):
        from replaylab import coverage as CV
        rep = CV.candle_series(sources(make()).candles, "BTC", "4h", T0 + 100 * B)
        self.assertEqual(rep["actual"], 50)
        self.assertEqual(rep["missing"], 0)
        self.assertEqual(rep["origins"], {"HYPERLIQUID/recovered": 10, "UNRECORDED/canonical": 40})

    def test_the_content_digest_is_stable_and_covers_the_merged_view(self):
        a = sources(make()).candles.digest("BTC", "4h")
        b = sources(make()).candles.digest("BTC", "4h")
        self.assertEqual(a, b)
        c = sources(make(with_recovered=False)).candles.digest("BTC", "4h")
        self.assertNotEqual(a[0], c[0])
        self.assertEqual(a[1], 50)


if __name__ == "__main__":
    unittest.main()
