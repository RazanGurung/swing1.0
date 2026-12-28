"""Foundation: protocol, leverage ceiling, calendar grid, read-only sources, canonical identity and the coverage audit. All data is synthetic."""
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import synth
from replaylab import config as C
from replaylab import coverage as COV
from replaylab import db as DB
from replaylab import sources as S

NOW = synth.EPOCH_4H + 400 * synth.B


def tree_hash(root):
    h = hashlib.sha256()
    for p in sorted(Path(root).rglob("*")):
        if p.is_file() and "replay-lab" not in p.parts:
            h.update(str(p.relative_to(root)).encode())
            h.update(p.read_bytes())
    return h.hexdigest()


class Config(unittest.TestCase):
    def test_protocol_loads_and_refuses_weakening(self):
        proto, sha = C.load_protocol()
        self.assertEqual(proto["hard_limits"]["max_leverage"], 20)
        self.assertEqual(len(sha), 64)
        for edit in (lambda p: p["hard_limits"].update(max_leverage=25), lambda p: p["hard_limits"].update(real_funds=True),
                     lambda p: p["hard_limits"].update(production_activation=True), lambda p: p["hard_limits"].update(writes_to_production_databases=True),
                     lambda p: p["improvement"].update(min_prospective_weeks_validated=8), lambda p: p["improvement"].update(min_independent_opportunities=50),
                     lambda p: p["event_order"].pop()):
            doc = json.loads(C.PROTOCOL_FILE.read_text())
            edit(doc)
            f = Path(tempfile.mkdtemp()) / "p.json"
            f.write_text(json.dumps(doc))
            with self.assertRaises(ValueError, msg=str(edit)):
                C.load_protocol(f)

    def test_leverage_is_checked_never_clamped(self):
        self.assertEqual(C.check_leverage(20), 20)
        self.assertEqual(C.check_leverage(5.0), 5)
        for bad in (21, -1, 1.5, None, True, "5", float("nan"), 100):
            with self.assertRaises(C.LeverageError, msg=repr(bad)):
                C.check_leverage(bad)
        with self.assertRaises(C.LeverageError):
            C.check_leverage(0, allow_zero=False)

    def test_event_order_is_total_and_matches_the_protocol(self):
        proto, _ = C.load_protocol()
        self.assertEqual(tuple(proto["event_order"]), C.EVENT_ORDER)
        self.assertLess(C.EVENT_RANK["DECISION_CUTOFF"], C.EVENT_RANK["ORDER_SUBMISSION"])
        self.assertLess(C.EVENT_RANK["FUNDING"], C.EVENT_RANK["LIQUIDATION_CHECK"])
        self.assertLess(C.EVENT_RANK["OUTCOME_MATURITY"], C.EVENT_RANK["MODEL_LEARNING"])

    def test_native_weekly_candles_open_on_thursday_and_calendar_months_on_the_first(self):
        jan1_2024 = 1_704_067_200_000                      # Monday 2024-01-01 00:00 UTC
        thu = jan1_2024 + 3 * 86_400_000                   # Thursday 2024-01-04
        self.assertEqual(C.grid_start("1w", thu + 2 * 86_400_000), thu)
        self.assertTrue(C.on_grid("1w", thu))
        self.assertTrue(C.on_grid("1w", 1_735_776_000_000), "2025-01-02 is the Thursday the deployed canonical weekly series starts on")
        self.assertFalse(C.on_grid("1w", jan1_2024), "a Monday open is not a native weekly candle")
        feb = C.next_month(jan1_2024)
        self.assertEqual(C.iso(feb), "2024-02-01T00:00:00Z")
        self.assertEqual(C.iso(C.next_month(feb)), "2024-03-01T00:00:00Z")
        self.assertEqual((C.next_month(feb) - feb) // 86_400_000, 29, "2024 is a leap year")
        self.assertEqual(C.iso(C.close_ms("1M", feb)), "2024-02-29T23:59:59Z")
        self.assertEqual(C.iso(C.next_month(C.grid_start("1M", 1_735_689_600_000 - 1))), "2025-01-01T00:00:00Z")      # year boundary
        self.assertEqual(len(list(C.expected_opens("1M", jan1_2024, jan1_2024 + 400 * 86_400_000))), 14)


class Sources(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hot = {("BTC", "4h"): synth.candles("BTC", "4h", synth.EPOCH_4H, 30)}
        cls.cold = {("BTC", "4h"): synth.candles("BTC", "4h", synth.EPOCH_4H - 20 * synth.B, 20, seed=3)}
        cls.home = synth.build_home(hot=cls.hot, cold=cls.cold)
        cls.paths = synth.paths_for(cls.home)

    def test_rows_merge_hot_and_archive_in_order_without_copying(self):
        src = S.CandleSource(self.paths.history_dir, venue="TESTVENUE")
        rows = list(src.rows("BTC", "4h"))
        self.assertEqual(len(rows), 50)
        self.assertEqual([r["open_ms"] for r in rows], sorted(r["open_ms"] for r in rows))
        self.assertEqual({r["origin"] for r in rows}, {"hot", "archive"})
        self.assertEqual(rows[0]["venue"], "TESTVENUE")
        self.assertEqual(rows[0]["market_type"], "PERPETUAL")
        self.assertEqual(S.CandleSource(self.paths.history_dir).venue, "UNRECORDED", "an unrecorded venue is reported, not guessed")

    def test_range_reads_and_digests_are_stable(self):
        src = S.CandleSource(self.paths.history_dir)
        a = src.digest("BTC", "4h", synth.EPOCH_4H, synth.EPOCH_4H + 9 * synth.B)
        self.assertEqual(a, src.digest("BTC", "4h", synth.EPOCH_4H, synth.EPOCH_4H + 9 * synth.B))
        self.assertEqual(a[1], 10)
        self.assertNotEqual(a[0], src.digest("BTC", "4h", synth.EPOCH_4H, synth.EPOCH_4H + 8 * synth.B)[0])

    def test_availability_is_close_plus_delay_not_first_seen(self):
        proto, _ = C.load_protocol()
        t = synth.EPOCH_4H
        avail = S.candle_available_ms("4h", t, proto["availability"]["candle_available_delay_ms"])
        self.assertEqual(avail, t + synth.B + 1_800_000)
        self.assertGreater(avail, C.close_ms("4h", t))

    def test_sources_never_write_anything(self):
        before = tree_hash(self.home)
        src = S.CandleSource(self.paths.history_dir)
        list(src.rows("BTC", "4h"))
        src.keys()
        with self.assertRaises(sqlite3.OperationalError):
            S.ro(self.paths.history_db).execute("insert into hot values('x',1,2)")
        self.assertEqual(tree_hash(self.home), before)

    def test_a_missing_store_is_reported_not_invented(self):
        s = S.Sources(synth.paths_for(tempfile.mkdtemp()))
        self.assertEqual(s.status(), dict(candles=False, events=False, feed=False))


class Coverage(unittest.TestCase):
    def audit(self, hot=None, cold=None, **kw):
        home = synth.build_home(hot=hot, cold=cold, **kw)
        return S.Sources(synth.paths_for(home)), home

    def test_gaps_are_found_and_split_into_recoverable_and_unrecoverable(self):
        rows = synth.candles("BTC", "4h", synth.EPOCH_4H, 40)
        rows = rows[:10] + rows[13:25] + rows[26:]          # 3 missing, then 1 missing
        src, _ = self.audit(hot={("BTC", "4h"): rows})
        rep = COV.candle_series(src.candles, "BTC", "4h", rows[-1][1] + 1)
        self.assertEqual(rep["actual"], 36)
        self.assertEqual(rep["expected"], 40)
        self.assertEqual(rep["missing"], 4)
        self.assertEqual(rep["gaps"], 2)
        self.assertEqual(rep["gap_ranges"][0], [rows[9][0] + synth.B, rows[10][0] - synth.B])
        self.assertEqual(rep["recoverable_gaps"] + rep["unrecoverable_gaps"], 2)
        far = COV.candle_series(src.candles, "BTC", "4h", rows[-1][1] + 1 + 6000 * synth.B)
        self.assertEqual((far["recoverable_gaps"], far["unrecoverable_gaps"]), (0, 2), "outside the recovery window a gap is permanent")

    def test_duplicates_and_conflicts_between_stores_are_distinguished(self):
        base = synth.candles("BTC", "4h", synth.EPOCH_4H, 10)
        altered = [list(r) for r in base]
        altered[4][5] = round(altered[4][5] * 1.01, 2)
        altered[4][3] = max(altered[4][3], altered[4][5])
        src, _ = self.audit(hot={("BTC", "4h"): base}, cold={("BTC", "4h"): altered})
        rep = COV.candle_series(src.candles, "BTC", "4h", base[-1][1] + 1)
        self.assertEqual(rep["actual"], 10)
        self.assertEqual(rep["duplicates"], 9)
        self.assertEqual(rep["conflicts"], 1)

    def test_invalid_rows_are_counted_with_reasons_not_silently_dropped(self):
        rows = synth.candles("BTC", "4h", synth.EPOCH_4H, 6)
        bad = [list(r) for r in rows]
        bad[1][0] += 60_000                                  # off the grid
        bad[2][3], bad[2][4] = bad[2][4] - 1, bad[2][3] + 1  # high below low
        src, _ = self.audit(cold={("BTC", "4h"): bad})
        rep = COV.candle_series(src.candles, "BTC", "4h", rows[-1][1] + 1)
        self.assertEqual(rep["invalid"], 2)
        self.assertEqual(set(rep["invalid_reasons"]), {"OFF_GRID_OPEN", "WRONG_CLOSE", "OHLC_INCONSISTENT"} & set(rep["invalid_reasons"]))
        self.assertEqual(sum(rep["invalid_reasons"].values()), 2)
        self.assertEqual(rep["actual"], 4)

    def test_weekly_series_are_native_thursday_and_monthly_series_are_not_reinterpreted(self):
        months = synth.candles("BTC", "1M", 1_704_067_200_000, 14)               # 2024-01 .. 2025-02
        weeks = synth.candles("BTC", "1w", 1_704_067_200_000, 60)
        src, _ = self.audit(cold={("BTC", "1M"): months, ("BTC", "1w"): weeks})
        m = COV.candle_series(src.candles, "BTC", "1M", months[-1][1] + 1)
        self.assertEqual((m["actual"], m["invalid"], m["missing"]), (14, 0, 0))
        self.assertIsNone(m["completeness"], "native monthly timestamps are not calendar months: no completeness may be claimed")
        self.assertEqual(m["grid"], "NATIVE_SOURCE_TIMESTAMPS")
        self.assertIn("NOT_ASSESSED", m["grid_assessment"])
        self.assertEqual(COV.fidelity_of("1M", m["completeness"]), "NATIVE_GRID_NOT_ASSESSED")
        self.assertGreater(m["discontinuities_total"], 0, "calendar months are not 30 days apart and the report must show it")
        w = COV.candle_series(src.candles, "BTC", "1w", weeks[-1][1] + 1)
        self.assertEqual((w["expected"], w["actual"], w["missing"], w["invalid"]), (60, 60, 0, 0))
        self.assertEqual({r[0] % (7 * 86_400_000) for r in weeks}, {0}, "native weeks open on Thursday, the epoch's weekday, and are never shifted")

    def test_stream_reports_find_gaps_and_late_books(self):
        t0 = synth.EPOCH_4H
        books = {"BTC": [(t0 + i * 5000, t0 + i * 5000 + (20_000 if i == 3 else 200), 50_000.0) for i in range(40) if i not in range(10, 20)]}
        marks = {"BTC": [(t0 + i * 10_000, 50_000.0) for i in range(60) if i not in (20, 21, 22)]}
        rates = {"BTC": [(t0 // 3_600_000 * 3_600_000 + h * 3_600_000, t0 + h * 3_600_000, 0.0001) for h in range(6)]}
        src, _ = self.audit(hot={("BTC", "4h"): synth.candles("BTC", "4h", t0, 4)}, books=books, marks=marks, rates=rates)
        reps = {r["interval"]: r for _, r in COV.event_reports(src, t0 + 10 * 3_600_000) if r["asset"] == "BTC"}
        self.assertEqual(reps["books_5s"]["late"], 1)
        self.assertEqual(reps["books_5s"]["gaps"], 1)
        self.assertEqual(reps["books_5s"]["missing"], 10)
        self.assertEqual(reps["marks_10s"]["missing"], 3)
        self.assertEqual(reps["funding_1h"]["missing"], 0)

    def test_capability_matrix_follows_the_evidence_actually_present(self):
        t0 = 1_704_067_200_000                                                   # 2024-01-01
        month = C.next_month(t0) - t0
        candles = {("BTC", "4h"): synth.candles("BTC", "4h", t0, int(month // synth.B) + 10)}
        books = {"BTC": [(t0 + i * 5000, t0 + i * 5000, 50_000.0) for i in range(2000)]}
        marks = {"BTC": [(t0 + i * 10_000, 50_000.0) for i in range(2000)]}
        rates = {"BTC": [(t0 + h * 3_600_000, t0 + h * 3_600_000, 0.0001) for h in range(800)]}
        src, _ = self.audit(hot=candles, books=books, marks=marks, rates=rates)
        strict = COV.capability_matrix(src, t0 + 40 * 86_400_000)
        self.assertEqual(strict["BTC"]["2024-01"]["level"], "LEVEL_2_ENHANCED", "funding covers the month; books and marks do not")
        self.assertEqual(strict["BTC"]["2024-02"]["level"], "INSUFFICIENT")
        only = COV.capability_matrix(synth_sources(candles=candles), t0 + 40 * 86_400_000)
        self.assertEqual(only["BTC"]["2024-01"]["level"], "LEVEL_1_CANDLE")
        relaxed = COV.capability_matrix(src, t0 + 40 * 86_400_000, min_fraction=0.0001)
        self.assertEqual(relaxed["BTC"]["2024-01"]["level"], "LEVEL_3_EXECUTION")

    def test_run_records_an_immutable_idempotent_report_and_references_only(self):
        rows = synth.candles("BTC", "4h", synth.EPOCH_4H, 20) + []
        src, home = self.audit(hot={("BTC", "4h"): rows, ("ETH", "4h"): synth.candles("ETH", "4h", synth.EPOCH_4H, 20)})
        before = tree_hash(home)
        db = DB.migrate(DB.open_db(Path(tempfile.mkdtemp()) / "replay.db"), NOW)
        proto, _ = C.load_protocol()
        r1 = COV.run(src, db, NOW, as_of_ms=rows[-1][1] + 1, intervals=["4h"], protocol=proto)
        r2 = COV.run(src, db, NOW + 5, as_of_ms=rows[-1][1] + 1, intervals=["4h"], protocol=proto)
        self.assertFalse(r1["duplicate"])
        self.assertTrue(r2["duplicate"])
        self.assertEqual(r1["run_id"], r2["run_id"])
        self.assertEqual(db.execute("select count(*) from rp_coverage_runs").fetchone()[0], 1)
        self.assertEqual(db.execute("select count(*) from rp_coverage").fetchone()[0], 2)
        man = db.execute("select * from rp_manifests").fetchall()
        self.assertEqual(len(man), 2)
        self.assertTrue(all(len(m["content_digest"]) == 64 for m in man))
        self.assertNotIn("\"o\"", " ".join(m["body"] for m in man), "manifests reference observations, they do not contain them")
        for t in ("rp_coverage_runs", "rp_coverage", "rp_manifests"):
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute(f"delete from {t}")
        self.assertEqual(tree_hash(home), before, "the audit wrote nothing to the canonical stores")
        self.assertEqual(r1["summary"]["venue"], "UNRECORDED")
        self.assertIsNotNone(r1["summary"]["venue_note"])


def synth_sources(candles):
    home = synth.build_home(hot=candles)
    return S.Sources(synth.paths_for(home))


if __name__ == "__main__":
    unittest.main()
