"""Virtual clock determinism, point-in-time access and future-data poisoning. All data is synthetic."""
import json
import random
import sqlite3
import tempfile
import unittest
from pathlib import Path

import synth
from replaylab import access as A
from replaylab import config as C
from replaylab import db as DB
from replaylab import leakage as L
from replaylab import sources as S
from replaylab.clock import ClockError, VirtualClock, canonical_events

PROTO, _ = C.load_protocol()
T0 = synth.EPOCH_4H
B = synth.B


class Clock(unittest.TestCase):
    def test_same_instant_events_follow_the_protocol_order_whatever_the_insertion_order(self):
        kinds = list(C.EVENT_ORDER)
        for seed in range(5):
            shuffled = kinds[:]
            random.Random(seed).shuffle(shuffled)
            c = VirtualClock(T0)
            seen = []
            for k in kinds:
                c.on(k, lambda clk, e: seen.append(e["kind"]))
            for k in shuffled:
                c.schedule(T0 + 1000, k, "BTC", key="x")
            c.start()
            c.run_until(T0 + 1000)
            self.assertEqual(seen, kinds, seed)

    def test_learning_never_sees_an_outcome_that_matures_at_the_same_instant_as_its_decision(self):
        order = [e["kind"] for e in canonical_events([dict(t=1, kind=k, asset="BTC", key="") for k in ("MODEL_LEARNING", "DECISION_CUTOFF", "OUTCOME_MATURITY", "FORECAST")])]
        self.assertEqual(order, ["FORECAST", "DECISION_CUTOFF", "OUTCOME_MATURITY", "MODEL_LEARNING"])

    def test_duplicate_events_are_processed_once_and_past_events_are_refused(self):
        c = VirtualClock(T0)
        n = []
        c.on("FORECAST", lambda clk, e: n.append(1))
        self.assertTrue(c.schedule(T0 + 5, "FORECAST", "BTC", "k"))
        self.assertFalse(c.schedule(T0 + 5, "FORECAST", "BTC", "k"))
        self.assertTrue(c.schedule(T0 + 5, "FORECAST", "ETH", "k"))
        c.start()
        c.run_until(T0 + 10)
        self.assertEqual(len(n), 2)
        with self.assertRaises(ClockError):
            c.schedule(T0 + 1, "FORECAST", "BTC", "late")
        with self.assertRaises(ClockError):
            c.schedule(T0 + 20, "NOT_AN_EVENT")
        with self.assertRaises(ClockError):
            c.on("NOT_AN_EVENT", lambda *_: None)

    def test_lifecycle_pause_resume_stop_and_stepping(self):
        c = VirtualClock(T0)
        got = []
        c.on("FORECAST", lambda clk, e: got.append(e["t"]))
        for i in range(1, 6):
            c.schedule(T0 + i * 1000, "FORECAST", "BTC", str(i))
        self.assertIsNone(c.run_next_event(), "a clock that has not started processes nothing")
        c.start()
        self.assertEqual(c.run_next_event()["t"], T0 + 1000)
        c.pause()
        self.assertIsNone(c.run_next_event())
        c.resume()
        self.assertEqual(c.step_forward(2000), 2)
        self.assertEqual(c.now, T0 + 3000)
        self.assertEqual(c.run_until(T0 + 9000, max_events=1), 1)
        self.assertEqual(c.pending(), 1)
        c.run_until(T0 + 9000)
        self.assertEqual((got, c.now, c.pending()), ([T0 + i * 1000 for i in range(1, 6)], T0 + 9000, 0))
        c.stop()
        self.assertIsNone(c.run_next_event())
        with self.assertRaises(ClockError):
            c.start()

    def build(self, order_seed=0):
        """A small market-day pipeline: forecast -> decision -> maturity -> learning, each scheduled by the previous handler."""
        c = VirtualClock(T0, seed=42)
        log = []

        def forecast(clk, e):
            log.append(("F", e["asset"], e["t"]))
            clk.schedule(e["t"] + 30_000, "DECISION_CUTOFF", e["asset"], e["key"], dict(p=0.5 + (e["t"] % 100_000) / 1e7))   # a pure function of the event: state outside the clock is not checkpointed

        def decide(clk, e):
            log.append(("D", e["asset"], e["t"], e["payload"]["p"]))
            clk.schedule(e["t"] + 2 * B, "OUTCOME_MATURITY", e["asset"], e["key"])

        def mature(clk, e):
            log.append(("M", e["asset"], e["t"]))
            clk.schedule(e["t"], "MODEL_LEARNING", e["asset"], e["key"])

        def learn(clk, e):
            log.append(("L", e["asset"], e["t"]))

        for k, fn in (("FORECAST", forecast), ("DECISION_CUTOFF", decide), ("OUTCOME_MATURITY", mature), ("MODEL_LEARNING", learn)):
            c.on(k, fn)
        slots = [(a, T0 + i * B) for i in range(6) for a in ("BTC", "ETH")]
        random.Random(order_seed).shuffle(slots)
        for a, t in slots:
            c.schedule(t, "FORECAST", a, str(t))
        c.start()
        return c, log

    def test_identical_inputs_give_an_identical_chain_regardless_of_scheduling_order(self):
        results = []
        for seed in (0, 1, 2):
            c, log = self.build(seed)
            c.run_until(T0 + 20 * B)
            results.append((c.chain, c.processed, [x for x in log if x[0] != "D"]))
        self.assertEqual(len({r[0] for r in results}), 1)
        self.assertEqual(results[0][1], 6 * 2 * 4)

    def test_a_checkpointed_and_restored_run_equals_an_uninterrupted_run(self):
        c, log = self.build()
        c.run_until(T0 + 20 * B)
        full_chain, full_log = c.chain, log
        for stop_after in (1, 7, 20, 33):
            c1, log1 = self.build()
            c1.run_accelerated(T0 + 20 * B, budget_events=stop_after)
            snap = json.loads(json.dumps(c1.checkpoint()))            # survives serialisation
            c2, log2 = self.build()
            c2 = VirtualClock.restore(snap, handlers=c2.handlers)
            c2.run_until(T0 + 20 * B)
            self.assertEqual(c2.chain, full_chain, stop_after)
            self.assertEqual(log1 + log2, full_log, stop_after)

    def test_a_tampered_or_truncated_checkpoint_is_refused(self):
        c, _ = self.build()
        c.run_accelerated(T0 + 20 * B, budget_events=5)
        snap = c.checkpoint()
        bad = json.loads(json.dumps(snap))
        bad["now"] += 1
        with self.assertRaises(ClockError):
            VirtualClock.restore(bad)
        bad = json.loads(json.dumps(snap))
        bad["pending"].pop()
        with self.assertRaises(ClockError):
            VirtualClock.restore(bad)

    def test_acceleration_is_bounded_and_can_yield_to_resource_pressure(self):
        c = VirtualClock(T0)
        c.on("FORECAST", lambda clk, e: None)
        for i in range(1000):
            c.schedule(T0 + i, "FORECAST", "BTC", str(i))
        c.start()
        r = c.run_accelerated(T0 + 5000, budget_events=300)
        self.assertEqual((r["events"], r["finished"]), (300, False))
        calls = []
        r = c.run_accelerated(T0 + 5000, budget_events=10_000, should_yield=lambda: calls.append(1) or len(calls) >= 2)
        self.assertFalse(r["finished"])
        self.assertLess(r["events"], 700)
        r = c.run_accelerated(T0 + 5000)
        self.assertTrue(r["finished"])
        self.assertEqual(c.processed, 1000)


class PointInTime(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        t0 = T0
        cls.rows = {("BTC", "4h"): synth.candles("BTC", "4h", t0, 40), ("ETH", "4h"): synth.candles("ETH", "4h", t0, 40)}
        cls.books = {"BTC": [(t0 + i * 5000, t0 + i * 5000 + (400_000 if i == 50 else 100), 50_000.0 + i) for i in range(200)]}
        cls.marks = {"BTC": [(t0 + i * 10_000, 50_000.0 + i) for i in range(200)]}
        cls.rates = {"BTC": [(t0 + h * 3_600_000, t0 + h * 3_600_000 + 60_000, 0.0001 * (h + 1)) for h in range(8)]}
        cls.home = synth.build_home(hot=cls.rows, books=cls.books, marks=cls.marks, rates=cls.rates)
        cls.sources = S.Sources(synth.paths_for(cls.home))

    def pit(self, cutoff, **kw):
        return A.PointInTime(self.sources, cutoff, PROTO, "EXP-1", **kw)

    def test_a_candle_is_available_exactly_at_close_plus_delay(self):
        delay = PROTO["availability"]["candle_available_delay_ms"]
        k = 5
        avail = T0 + (k + 1) * B + delay
        before = self.pit(avail - 1).candles("BTC", "4h")
        at = self.pit(avail).candles("BTC", "4h")
        self.assertEqual(before[-1]["open_ms"], T0 + (k - 1) * B)
        self.assertEqual(at[-1]["open_ms"], T0 + k * B)
        self.assertEqual(self.pit(avail).latest_open("4h"), T0 + k * B)

    def test_an_explicit_future_request_raises_and_records_an_invalidating_incident(self):
        db = DB.migrate(DB.open_db(Path(tempfile.mkdtemp()) / "r.db"), T0)
        log = []

        def hook(kind, detail, cutoff, exp):
            log.append(kind)
            DB.incident(db, cutoff, kind, exp, detail, exp, invalidates=True)
        pit = self.pit(T0 + 10 * B, on_violation=hook)
        with self.assertRaises(A.FutureAccessError):
            pit.candles("BTC", "4h", end_ms=T0 + 10 * B)                  # opens at the cutoff, closes in the future
        with self.assertRaises(A.FutureAccessError):
            pit.marks("BTC", end_ms=T0 + 11 * B)
        with self.assertRaises(A.FutureAccessError):
            pit.books("BTC", end_ms=T0 + 11 * B)
        self.assertEqual(log, ["FUTURE_CANDLE_REQUEST", "FUTURE_MARK_REQUEST", "FUTURE_BOOK_REQUEST"])
        self.assertTrue(L.is_invalidated(db, "EXP-1"))
        self.assertFalse(L.is_invalidated(db, "EXP-2"))

    def test_open_ended_reads_are_filtered_silently(self):
        cutoff = T0 + 600_000
        pit = self.pit(cutoff)
        self.assertTrue(all(m["t"] <= cutoff for m in pit.marks("BTC")))
        self.assertTrue(all(b["t"] <= cutoff and b["seen"] <= cutoff for b in pit.books("BTC")))
        self.assertEqual(max(m["t"] for m in pit.marks("BTC")), T0 + 600_000)

    def test_a_book_stamped_before_the_cutoff_but_received_after_it_is_not_available(self):
        late = T0 + 50 * 5000
        cutoff = late + 10_000
        got = {b["t"] for b in self.pit(cutoff).books("BTC")}
        self.assertNotIn(late, got, "stamped at 50*5s but received 400 s later")
        self.assertIn(late + 5000, got)
        self.assertIn(late, {b["t"] for b in self.pit(late + 400_100).books("BTC")})

    def test_funding_is_available_when_stored_not_when_settled(self):
        h2 = T0 + 2 * 3_600_000
        self.assertNotIn(h2, [r["hour"] for r in self.pit(h2 + 59_999).funding("BTC")])
        self.assertIn(h2, [r["hour"] for r in self.pit(h2 + 60_000).funding("BTC")])

    def test_the_cutoff_only_moves_forward(self):
        pit = self.pit(T0 + 5 * B)
        pit.advance(T0 + 6 * B)
        with self.assertRaises(A.CutoffError):
            pit.advance(T0 + 5 * B)

    def test_manifest_is_deterministic_references_only_and_blind_to_the_future(self):
        cutoff = T0 + 8 * B + PROTO["availability"]["candle_available_delay_ms"]

        def read(pit):
            pit.candles("BTC", "4h")
            pit.books("BTC")
            pit.marks("BTC")
            pit.funding("BTC")
            return pit.manifest()
        a, b = read(self.pit(cutoff)), read(self.pit(cutoff))
        self.assertEqual(a, b)
        poisoned = read(A.PointInTime(L.PoisonedSources(self.sources, cutoff, PROTO), cutoff, PROTO, "EXP-1"))
        self.assertEqual(a["manifest_id"], poisoned["manifest_id"], "the future is invisible, so the recorded inputs are identical")
        self.assertNotIn("poisoned", json.dumps(a))
        self.assertTrue(a["manifest_id"].startswith("IM-"))
        later = read(self.pit(cutoff + B))
        self.assertNotEqual(a["manifest_id"], later["manifest_id"])
        db = DB.migrate(DB.open_db(Path(tempfile.mkdtemp()) / "r.db"), T0)
        pit = self.pit(cutoff)
        read(pit)
        with DB.tx(db):
            m1 = pit.record_manifest(db, T0)
            m2 = pit.record_manifest(db, T0 + 1)
        self.assertEqual(m1, m2)
        self.assertEqual(db.execute("select count(*) from rp_manifests").fetchone()[0], 1)


class Poisoning(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        t0 = T0
        rows = {("BTC", "4h"): synth.candles("BTC", "4h", t0, 60)}
        cls.home = synth.build_home(hot=rows, books={"BTC": [(t0 + i * 5000, t0 + i * 5000 + 100, 50_000.0 + i) for i in range(400)]},
                                    marks={"BTC": [(t0 + i * 10_000, 50_000.0 + i) for i in range(400)]}, rates={"BTC": [(t0 + h * 3_600_000, t0 + h * 3_600_000 + 5, 0.0001) for h in range(12)]})
        cls.sources = S.Sources(synth.paths_for(cls.home))
        cls.cutoff = t0 + 30 * B + PROTO["availability"]["candle_available_delay_ms"]

    @staticmethod
    def sma_decision(pit):
        bars = pit.candles("BTC", "4h")[-12:]
        books = pit.books("BTC")[-3:]
        marks = pit.marks("BTC")[-3:]
        fund = pit.funding("BTC")
        mid = [(float(b["bid"]) + float(b["ask"])) / 2 for b in books]
        sma = sum(b["c"] for b in bars) / len(bars)
        return dict(sma=round(sma, 6), last=bars[-1]["c"], mid=mid, mark=[m["mark"] for m in marks], funding=[r["rate"] for r in fund], action="LONG" if bars[-1]["c"] > sma else "SHORT")

    def test_a_decision_that_uses_only_the_point_in_time_view_is_unchanged_by_poisoning(self):
        r = L.poison_test(self.sma_decision, self.sources, self.cutoff, PROTO)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["clean_digest"], r["poisoned_digest"])

    def test_the_harness_detects_a_procedure_that_peeks_at_the_raw_stores(self):
        def peeks(sources):
            rows = list(sources.candles.rows("BTC", "4h"))
            return dict(last=rows[-1]["c"], n=len(rows))
        r = L.poison_test_raw(peeks, self.sources, self.cutoff, PROTO)
        self.assertFalse(r["ok"], "the final candle is in the future of the cutoff and was poisoned")

    def test_each_source_is_poisoned_only_after_its_cutoff(self):
        ps = L.PoisonedSources(self.sources, self.cutoff, PROTO)
        raw_future = [r for r in ps.candles.rows("BTC", "4h") if r.get("poisoned")]
        raw_past = [r for r in ps.candles.rows("BTC", "4h") if not r.get("poisoned")]
        self.assertTrue(raw_future and raw_past)
        self.assertTrue(all(S.candle_available_ms("4h", r["open_ms"], PROTO["availability"]["candle_available_delay_ms"]) > self.cutoff for r in raw_future))
        early = T0 + 1_000_000                           # inside the 2,000 s of synthetic books and marks and the first hours of funding
        pe = L.PoisonedSources(self.sources, early, PROTO)
        self.assertTrue(any(b.get("poisoned") for b in pe.events.books("BTC")))
        self.assertTrue(any(m.get("poisoned") for m in pe.feed.marks("BTC")))
        self.assertTrue(any(r.get("poisoned") for r in pe.feed.rates("BTC")))
        self.assertFalse(any(b.get("poisoned") for b in pe.events.books("BTC", asof_ms=early)), "what the real store would have released at the cutoff is untouched")
        self.assertFalse(any(m.get("poisoned") for m in pe.feed.marks("BTC", asof_ms=early)))
        self.assertFalse(any(r.get("poisoned") for r in pe.feed.rates("BTC", asof_ms=early)))

    def test_a_peeking_decision_is_recorded_as_an_invalidating_incident(self):
        db = DB.migrate(DB.open_db(Path(tempfile.mkdtemp()) / "r.db"), T0)
        with DB.tx(db):
            L.record_lookahead(db, T0, "EXP-9", "forecast", "decision changed when post-cutoff candles were replaced")
        self.assertTrue(L.is_invalidated(db, "EXP-9"))
        self.assertEqual(db.execute("select kind,invalidates from rp_incidents").fetchone()[:], ("LOOKAHEAD_DETECTED", 1))
        with self.assertRaises(sqlite3.DatabaseError):
            db.execute("update rp_incidents set invalidates=0")


if __name__ == "__main__":
    unittest.main()
