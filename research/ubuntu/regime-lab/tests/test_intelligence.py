import hashlib
import json
import math
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import configuration as C
import consumers as CN
import evaluate as E
import learning as L
import resources
import transitions as T
from classify import Params, classify_series
from synth import B, make_bars
from test_engine import Env

PROTO, _ = C.load_protocol()
P = Params.from_protocol(PROTO)
SEGS = [(300, 0.0, 0.006), (200, 0.004, 0.003), (200, -0.004, 0.012), (300, 0.0, 0.004), (200, 0.003, 0.01)]


def with_prov(rows, prov="HISTORICAL_RECONSTRUCTION"):
    for r in rows:
        r["provenance"] = prov
    return rows


class TransitionTests(unittest.TestCase):
    def setUp(self):
        self.bars = make_bars(0, regimes=SEGS, seed=21)
        self.rows = with_prov(classify_series(self.bars, P))

    def test_transitions_record_raw_first_and_later_confirmation(self):
        trs = T.transitions(self.rows, 3)
        self.assertTrue(trs)
        for t in trs:
            self.assertGreaterEqual(t["delay_bars"], P.confirm_bars - 1 if t["to_regime"] != "unknown" else 0)
            self.assertLessEqual(t["raw_first_open_ms"], t["confirmed_open_ms"])
            self.assertEqual(t["available_ms"], self.rows[t["i"]]["classification_available_ms"])

    def test_false_transition_is_a_revert_within_the_window(self):
        rows = [dict(open_ms=i * B, raw_regime=r, confirmed_regime=c, secondary={}, classification_available_ms=i) for i, (r, c) in enumerate(
            [("sideways_low", "sideways_low"), ("sideways_low", "sideways_low"), ("bullish_low", "sideways_low"), ("bullish_low", "bullish_low"),
             ("sideways_low", "bullish_low"), ("sideways_low", "sideways_low"), ("sideways_low", "sideways_low"), ("sideways_low", "sideways_low"), ("sideways_low", "sideways_low")])]
        trs = T.transitions(rows, 3)
        self.assertEqual([(t["to_regime"], t["reverted"]) for t in trs], [("bullish_low", 1), ("sideways_low", 0)])

    def test_forecasts_use_only_episodes_already_complete(self):
        eps = T.episodes(self.rows)
        f_full = T.issue_forecasts(self.rows, eps, [1, 2, 6], PROTO["transitions"])
        cut = 700
        part_rows = self.rows[:cut]
        f_part = T.issue_forecasts(part_rows, T.episodes(part_rows), [1, 2, 6], PROTO["transitions"])
        for k, v in f_part.items():
            if k[0] < cut - 1:
                self.assertEqual(f_full[k]["p"], v["p"], f"forecast {k} changed when later bars were appended")
        for v in f_full.values():
            self.assertTrue(0 <= v["p"] <= 1)

    def test_forecast_outcome_is_unresolved_until_the_horizon_has_passed(self):
        self.assertIsNone(T.resolve_forecast(self.rows, len(self.rows) - 2, 6))
        self.assertIn(T.resolve_forecast(self.rows, 300, 2), (0, 1))

    def test_calibration_metrics(self):
        pairs = [(0.9, 1), (0.1, 0), (0.8, 1), (0.2, 0), (0.5, 1), (0.5, 0)] * 20
        c = T.calibration(pairs)
        self.assertLess(c["brier"], 0.2)
        self.assertGreater(c["brier_skill"], 0)
        self.assertTrue(c["reliability"])

    def test_duration_stats_exclude_unknown_and_incomplete_episodes(self):
        d = T.duration_stats(T.episodes(self.rows))
        self.assertNotIn("unknown", d)
        for v in d.values():
            self.assertGreaterEqual(v["n"], 1)
            self.assertLessEqual(v["min"], v["median"] <= v["max"] and v["median"])


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.bars = make_bars(0, regimes=SEGS, seed=22)
        self.rows = with_prov(classify_series(self.bars, P))

    def test_forward_outcomes_become_known_only_after_their_last_bar_was_observed(self):
        for r in E.forward_rows(self.bars, self.rows, 6):
            self.assertGreaterEqual(r["outcome_ms"], r["available_ms"])
            self.assertGreater(r["outcome_ms"], r["open_ms"] + 6 * B)

    def test_a_late_shock_after_the_horizon_cannot_change_an_earlier_qlike(self):
        a = E.qlike_series(E.forward_rows(self.bars, self.rows, 6))
        bars2 = [dict(b) for b in self.bars]
        for b in bars2[-50:]:
            b["close"] *= 1.7
            b["high"] *= 1.7
        rows2 = with_prov(classify_series(bars2, P))
        b2 = E.qlike_series(E.forward_rows(bars2, rows2, 6))
        early = [t for t in a if t < self.bars[-120]["open_ms"]]
        self.assertTrue(early)
        for t in early:
            self.assertEqual(a[t], b2[t])

    def test_report_marks_small_samples_insufficient_instead_of_inventing_numbers(self):
        tiny = self.bars[:260]
        rep = E.recognition_report("BTC", tiny, with_prov(classify_series(tiny, P)), PROTO)
        self.assertEqual(rep["volatility_discrimination"]["status"], "INSUFFICIENT_EVIDENCE")
        self.assertIsNone(rep["volatility_discrimination"]["qlike_gain_mean"])

    def test_volatility_classes_discriminate_future_variance(self):
        rep = E.recognition_report("BTC", self.bars, self.rows, PROTO, seed="t")
        ratio = rep["realized_variance_by_class"]["ratio_high_to_low"]
        self.assertIsNotNone(ratio)
        self.assertGreater(ratio, 1.0)
        self.assertGreater(rep["volatility_discrimination"]["qlike_gain_mean"], 0)

    def test_status_rules(self):
        pro = lambda n, vi=None, di=None: dict(volatility_discrimination=dict(n=n, qlike_gain_mean=0.1, interval=vi), directional_edge=dict(n=n, mean_edge=0.1, interval=di))
        self.assertEqual(E.engine_status(pro(10), None, None, 20, PROTO)[0], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(E.engine_status(pro(500), None, None, 3, PROTO)[0], "COLLECTING_EVIDENCE")
        early, late = pro(200), pro(200)
        late["volatility_discrimination"]["qlike_gain_mean"], late["directional_edge"]["mean_edge"] = 0.2, 0.2
        self.assertEqual(E.engine_status(pro(500), early, late, 3, PROTO)[0], "IMPROVING")
        self.assertEqual(E.engine_status(pro(500), late, early, 3, PROTO)[0], "DETERIORATING")
        self.assertEqual(E.engine_status(pro(500), None, None, 20, PROTO)[0], "INCONCLUSIVE")
        self.assertEqual(E.engine_status(pro(500, (-0.1, 0.2), (-0.1, 0.2)), None, None, 20, PROTO)[0], "NO_MEASURABLE_IMPROVEMENT")

    def test_challenger_verdict_guardrails(self):
        good = dict(qlike_delta=-0.02, edge_delta=0.0, qlike_interval=(-0.03, -0.01), edge_interval=(-0.1, 0.1))
        self.assertEqual(E.challenger_verdict(good, 1.0, 1.0, PROTO)[0], "IMPROVED")
        self.assertEqual(E.challenger_verdict(good, 2.0, 1.0, PROTO)[0], "REJECTED")        # switches too often
        self.assertEqual(E.challenger_verdict(good, 1.0, 0.5, PROTO)[0], "REJECTED")        # abstains too much
        flat = dict(qlike_delta=-0.001, edge_delta=0.0, qlike_interval=(-0.01, 0.01), edge_interval=(-0.1, 0.1))
        self.assertEqual(E.challenger_verdict(flat, 1.0, 1.0, PROTO)[0], "NO_MEASURABLE_IMPROVEMENT")
        worse = dict(qlike_delta=0.05, edge_delta=0.0, qlike_interval=(0.02, 0.08), edge_interval=(-0.1, 0.1))
        self.assertEqual(E.challenger_verdict(worse, 1.0, 1.0, PROTO)[0], "REJECTED")


class LearningTests(unittest.TestCase):
    def setUp(self):
        self.env = Env(1500, regimes=SEGS + [(300, 0.0, 0.006)], seed=31)
        self.addCleanup(self.env.close)
        self.e = self.env.make()
        self.e.tick("light")

    def bars_rows(self, asset="BTC"):
        bars = self.env.btc if asset == "BTC" else self.env.eth
        return bars, self.e.stored_rows(asset, self.e.incumbent)

    def test_mistakes_are_recorded_with_the_information_available_at_the_time(self):
        bars, rows = self.bars_rows()
        ms = L.find_mistakes("BTC", bars, rows, self.e.incumbent, PROTO, self.env.now)
        self.assertTrue(ms)
        for m in ms:
            r = next(x for x in rows if x["open_ms"] == m["open_ms"])
            self.assertEqual(m["cutoff"], r["classification_available_ms"])
            self.assertIn(m["kind"], L.PROPOSALS)
        n = L.record_mistakes(self.e.db, self.e.incumbent, "BTC", ms, self.env.now)
        self.assertEqual(n, len(ms))
        self.assertEqual(L.record_mistakes(self.e.db, self.e.incumbent, "BTC", ms, self.env.now), 0)       # idempotent
        mem = self.e.db.execute("SELECT SUM(count) FROM regime_learning_memory").fetchone()[0]
        self.assertEqual(mem, len(ms))

    def test_candidates_are_bounded_unique_and_never_repeat_tried_configs(self):
        c1 = L.candidates(self.e.db, self.e.params, PROTO, ["FALSE_TRANSITION"], 5)
        self.assertLessEqual(len(c1), PROTO["learning"]["max_active_challengers"])
        self.assertNotIn(self.e.params, [p for p, _ in c1])
        first = c1[0][0]
        self.assertGreater(first.confirm_bars, self.e.params.confirm_bars)       # recurring false transitions point to more confirmation
        self.e.register_algorithm(first, "challenger", "BACKTEST")
        again = [p for p, _ in L.candidates(self.e.db, self.e.params, PROTO, ["FALSE_TRANSITION"], 5)]
        self.assertNotIn(first, again)

    def test_experiment_round_is_bounded_records_everything_and_cannot_touch_the_incumbent(self):
        bars = {"BTC": self.env.btc, "ETH": self.env.eth}
        before = self.e.db.execute("SELECT algorithm_id, role FROM regime_algorithms WHERE role='incumbent'").fetchall()
        out = L.run_experiments(self.e.db, bars, self.e.params, PROTO, self.env.now, ["FALSE_TRANSITION"], None)
        self.assertEqual(len(out), PROTO["learning"]["max_new_challengers_per_run"])
        for o in out:
            self.assertIn(o["verdict"], ("IMPROVED", "NO_MEASURABLE_IMPROVEMENT", "REJECTED", "INSUFFICIENT_EVIDENCE"))
            self.assertIn(o["stage"], ("PROSPECTIVE_SHADOW", "REJECTED"))
        self.assertEqual(before, self.e.db.execute("SELECT algorithm_id, role FROM regime_algorithms WHERE role='incumbent'").fetchall())
        n = self.e.db.execute("SELECT COUNT(*) FROM regime_experiments").fetchone()[0]
        self.assertEqual(n, len(out))
        out2 = L.run_experiments(self.e.db, bars, self.e.params, PROTO, self.env.now, ["FALSE_TRANSITION"], None)
        self.assertNotEqual([o["algorithm"] for o in out], [o["algorithm"] for o in out2])     # a tried configuration is never re-tested
        with self.assertRaises(sqlite3.DatabaseError):
            self.e.db.execute("UPDATE regime_experiments SET outcome='IMPROVED'")

    def test_active_challengers_are_capped(self):
        for k in range(5):
            p = Params(**{**self.e.params.as_dict(), "confirm_bars": 3 + k})
            aid = self.e.register_algorithm(p, "challenger", "PROSPECTIVE_SHADOW")
            self.e.db.execute("INSERT OR REPLACE INTO regime_challengers VALUES(?,?,?,?)", (aid, "PROSPECTIVE_SHADOW", self.env.now, None))
        self.assertEqual(L.candidates(self.e.db, self.e.params, PROTO, [], 5), [])

    def test_shadow_challenger_is_classified_on_new_bars_and_never_published_as_the_label(self):
        p = Params(**{**self.e.params.as_dict(), "confirm_bars": 3})
        aid = self.e.register_algorithm(p, "challenger", "PROSPECTIVE_SHADOW")
        self.e.db.execute("INSERT OR REPLACE INTO regime_challengers VALUES(?,?,?,?)", (aid, "PROSPECTIVE_SHADOW", self.env.now, None))
        labels_before = (self.e.paths.publish / "labels.json").read_bytes()
        self.e.tick("light")
        n = self.e.db.execute("SELECT COUNT(*) FROM regime_classifications WHERE algorithm_id=?", (aid,)).fetchone()[0]
        self.assertGreater(n, 1000)
        labels_after = json.loads((self.e.paths.publish / "labels.json").read_text())["data"]["assets"]["BTC"]["labels"]
        inc = [(r[0], r[1], r[2]) for r in self.e.db.execute("SELECT classification_start_ms, classification_available_ms, confirmed_regime FROM regime_classifications WHERE asset='BTC' AND algorithm_id=? ORDER BY open_ms", (self.e.incumbent,))]
        self.assertEqual([(l["start_ms"], l["available_ms"], l["regime"]) for l in labels_after], inc[-len(labels_after):])


class DownstreamTests(unittest.TestCase):
    def setUp(self):
        self.bars = make_bars(0, regimes=SEGS, seed=41)
        self.rows = with_prov(classify_series(self.bars, P))
        self.idx = {"BTC": CN.LabelIndex(self.rows, 12 * 3600 * 1000)}

    def test_label_index_uses_the_newest_label_known_at_decision_time(self):
        r = self.rows[500]
        self.assertEqual(self.idx["BTC"].at(r["classification_available_ms"])["open_ms"], r["open_ms"])
        self.assertEqual(self.idx["BTC"].at(r["classification_available_ms"] - 1)["open_ms"], self.rows[499]["open_ms"])
        self.assertIsNone(self.idx["BTC"].at(self.rows[0]["classification_start_ms"] - 1))
        last = self.rows[-1]
        self.assertIsNone(self.idx["BTC"].at(last["classification_start_ms"] + 13 * 3600 * 1000))          # the newest label is older than 12 hours: no label is used

    def test_trades_below_the_minimum_sample_are_unavailable_not_zero(self):
        t = [dict(asset="BTC", start_ms=0, entry_ms=self.rows[500]["classification_available_ms"] + 1, issued_ms=0, pnl=5.0)]
        rows, recs, unl = CN.trades_by_regime(t, self.idx, None, PROTO)
        self.assertEqual(unl, 0)
        self.assertEqual(rows[0]["status"], "INSUFFICIENT_EVIDENCE")
        self.assertIsNone(rows[0]["mean_net_usd"])
        self.assertEqual(recs[0]["provenance"], "HISTORICAL_RECONSTRUCTION")

    def test_trades_without_a_label_are_counted_as_unlabelled(self):
        t = [dict(asset="BTC", start_ms=0, entry_ms=1, issued_ms=0, pnl=1.0), dict(asset="SOL", start_ms=0, entry_ms=1, issued_ms=0, pnl=1.0)]
        rows, recs, unl = CN.trades_by_regime(t, self.idx, None, PROTO)
        self.assertEqual((rows, recs, unl), ([], [], 2))

    def test_execution_context_lists_only_changes_observable_before_exit(self):
        entry = self.rows[400]["classification_available_ms"] + 1
        exit_ = self.rows[700]["classification_available_ms"] + 1
        ctx = CN.execution_context([dict(asset="BTC", start_ms=1, entry_ms=entry, exit_ms=exit_, pnl=1.0, exit_reason="x")], self.idx, PROTO)
        self.assertEqual(len(ctx), 1)
        for c in ctx[0]["changes_observed_during_position"]:
            self.assertLessEqual(c["at_ms"], exit_)
            self.assertGreater(c["at_ms"], entry)

    def test_risk_context_uses_one_observation_per_trade_and_never_invents_leverage(self):
        ts = [dict(asset="BTC", start_ms=i, entry_ms=self.rows[450]["classification_available_ms"] + 1, exit_ms=None, pnl=1.0, leverage=3, margin=500, exit_reason="") for i in range(40)]
        rows = CN.risk_context(ts, self.idx, PROTO)
        self.assertEqual(rows[0]["n"], 40)
        self.assertEqual(rows[0]["leverage_distribution"], {"3": 40})
        self.assertEqual(rows[0]["status"], "ESTIMATED")
        self.assertEqual(C.MAX_LEVERAGE, 20)


class SafetyTests(unittest.TestCase):
    def setUp(self):
        self.env = Env(700)
        self.addCleanup(self.env.close)
        h = self.env.home
        (h / "central-lab" / "state").mkdir(parents=True)
        led = sqlite3.connect(str(h / "central-lab" / "state" / "ledger.db"))
        led.execute("create table orders(model text, coin text, start integer, issued integer, registered integer, p real, status text, entry text, exit text, pnl real)")
        for i in range(60):
            led.execute("insert into orders values('Central','BTC',?,?,?,?,?,?,?,?)", (self.env.btc[400 + i]["open_ms"] + B, 0, 0, 0.6, "closed",
                        json.dumps(dict(at=self.env.btc[400 + i]["open_ms"] + B + 600000, leverage=2, margin=500)), json.dumps(dict(at=self.env.btc[400 + i]["open_ms"] + 3 * B, reason="time")), 3.0 if i % 2 else -2.0))
        led.commit()
        led.close()
        (h / "weighting-lab" / "state").mkdir(parents=True)
        w = sqlite3.connect(str(h / "weighting-lab" / "state" / "weighting.db"))
        w.execute("create table observations(asset text, slot integer, at_ms integer, inputs text, y integer)")
        for i in range(80):
            w.execute("insert into observations values('BTC',?,?,?,?)", (i, self.env.btc[400 + i]["open_ms"] + B + 600000, json.dumps(dict(price=dict(p=0.6), activity=dict(p=0.4))), i % 2))
        w.commit()
        w.close()

    def digest(self, p):
        return hashlib.sha256(Path(p).read_bytes()).hexdigest()

    def test_sibling_databases_are_never_modified(self):
        paths = [self.env.home / "central-lab" / "state" / "ledger.db", self.env.home / "weighting-lab" / "state" / "weighting.db", self.env.store]
        before = [self.digest(p) for p in paths]
        e = self.env.make()
        e.tick("light")
        e.tick("heavy")
        self.assertEqual(before, [self.digest(p) for p in paths])

    def test_heavy_attribution_reads_central_and_the_existing_models(self):
        e = self.env.make()
        e.tick("light")
        e.tick("heavy")
        perf = json.loads((e.paths.publish / "performance.json").read_text())["data"]["central_trades_by_regime"]
        self.assertEqual(perf["n_trades"], 60)
        self.assertEqual(e.db.execute("SELECT COUNT(*) FROM regime_trade_outcomes").fetchone()[0] + perf["unlabelled"], 60)
        models = json.loads((e.paths.publish / "model-context.json").read_text())["data"]["models_by_regime"]
        self.assertTrue(models["rows"])
        for r in models["rows"]:
            if r["n"] < PROTO["evaluation"]["min_cell_n"]:
                self.assertIsNone(r["skill_vs_coin"])
        self.assertEqual(e.db.execute("SELECT COUNT(*) FROM regime_trade_outcomes WHERE provenance='PROSPECTIVE'").fetchone()[0], 0)

    def test_leverage_ceiling_and_production_activation_cannot_be_enabled_by_the_protocol(self):
        import tempfile
        bad = json.loads(C.PROTOCOL_FILE.read_text())
        bad["hard_limits"]["production_activation"] = True
        f = Path(tempfile.mkdtemp()) / "p.json"
        f.write_text(json.dumps(bad))
        with self.assertRaises(ValueError):
            C.load_protocol(f)
        bad["hard_limits"].update(production_activation=False, max_leverage=21)
        f.write_text(json.dumps(bad))
        with self.assertRaises(ValueError):
            C.load_protocol(f)

    def test_no_write_path_to_central_or_orders_exists_in_the_engine_sources(self):
        banned = ("place_order", "create_order", "INSERT INTO orders", "UPDATE orders", "DELETE FROM orders", "requests.", "urllib.request", "socket.")
        for f in Path(__file__).resolve().parents[1].glob("*.py"):
            txt = f.read_text(encoding="utf-8")
            for b in banned:
                self.assertNotIn(b, txt, f"{f.name} mentions {b}")

    def test_interrupted_publication_leaves_the_previous_manifest_and_the_run_fails_visibly(self):
        e = self.env.make()
        e.tick("light")
        old = (e.paths.publish / "manifest.json").read_bytes()
        import publish
        real = publish._write
        calls = {"n": 0}
        def flaky(path, doc):
            calls["n"] += 1
            if calls["n"] == 5:
                raise OSError("disk full")
            return real(path, doc)
        publish._write = flaky
        self.env.clock[0] += 60_000
        try:
            e2 = self.env.make(now=self.env.now + 60_000)
            with self.assertRaises(OSError):
                e2.tick("light")
        finally:
            publish._write = real
        self.assertEqual((e.paths.publish / "manifest.json").read_bytes(), old)         # commit marker unchanged: readers can see the publication is incomplete
        self.assertEqual(e2.db.execute("SELECT status FROM engine_runs ORDER BY run_id DESC LIMIT 1").fetchone()[0], "FAILED")
        e3 = self.env.make(now=self.env.now + 120_000)
        self.assertEqual(e3.tick("light")["status"], "OK")                              # the next tick recovers completely
        self.assertNotEqual((e.paths.publish / "manifest.json").read_bytes(), old)

    def test_crash_in_the_middle_of_storing_rolls_back_and_a_rerun_completes(self):
        e = self.env.make()
        real = e.db.execute
        state = {"n": 0}
        class Boom(Exception):
            pass
        orig = e.derive
        def broken(*a, **k):
            raise Boom("power loss")
        e.derive = broken
        with self.assertRaises(Boom):
            e.tick("light")
        e.db.close()
        e2 = self.env.make()
        self.assertEqual(e2.tick("light")["status"], "OK")
        self.assertEqual(e2.db.execute("SELECT COUNT(*) FROM regime_classifications").fetchone()[0], 1400)

    def test_duplicate_service_invocations_cannot_overlap(self):
        a = resources.Lock(self.env.dir / "x.lock")
        b = resources.Lock(self.env.dir / "x.lock")
        self.assertTrue(a.acquire())
        self.assertFalse(b.acquire())
        a.release()
        self.assertTrue(b.acquire())
        b.release()

    def test_downtime_backfill_is_historical_and_never_backdated(self):
        e = self.env.make(now=self.env.btc[-1]["observed_ms"] + 5 * 3600 * 1000)       # first run five hours after the last close
        e.tick("light")
        row = e.db.execute("SELECT provenance, classification_available_ms, source_observed_ms, registered_ms FROM regime_classifications WHERE asset='BTC' ORDER BY open_ms DESC LIMIT 1").fetchone()
        self.assertEqual(row[0], "HISTORICAL_RECONSTRUCTION")
        self.assertEqual(row[1], row[2])                              # availability is when the candle was observed, not when the label was computed
        self.assertGreater(row[3], row[1])                            # and the registration time is recorded separately


if __name__ == "__main__":
    unittest.main()
