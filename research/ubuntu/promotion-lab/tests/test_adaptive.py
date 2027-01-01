"""Adaptive historical learning: scenarios B (harmful method), C (asset-specific), D (regime with unknown fallback), K-style repeat/resume, M (nothing to learn) and the holdout guard.
All rows are synthetic and labelled so; the code under test is the production code."""
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import FUSION, UBUNTU  # noqa: E402,F401

from promotionlab import db as DB  # noqa: E402
from promotionlab.evolution import adaptive as AD, methods as M  # noqa: E402
from promotionlab.evolution.reuse import Kit  # noqa: E402

W = AD.DEFAULTS["width"]
FIRST = 122142


def world(blocks, seed, bias_btc=0.0, bias_eth=0.0, regime_bias=None, start=FIRST):
    """Blocks of W slots, two assets per slot. The forecast p is noisy around 0.5; the truth is p + the stated bias, so a method that learns the bias helps and one that does not cannot."""
    rnd = random.Random(seed)
    out = []
    for b in range(blocks):
        lo, rows = start + b * W, []
        for s in range(lo, lo + W):
            for a, bias in (("BTC", bias_btc), ("ETH", bias_eth)):
                p = 0.5 + (rnd.random() - 0.5) * 0.1
                reg = rnd.choice(["TREND", "RANGE", None]) if regime_bias else None
                extra = (regime_bias or {}).get(reg, 0.0) if regime_bias else 0.0
                q = min(0.99, max(0.01, p + bias + extra))
                rows.append(dict(slot=s, asset=a, p=p, up=1 if rnd.random() < q else 0, regime=reg))
        out.append((lo, rows))
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = DB.open_db(Path(self.tmp.name) / "p.db")
        DB.migrate(self.db, 1)
        self.kit = Kit(FUSION, UBUNTU / "economics-lab")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def run_exp(self, blocks, exp="E1", **kw):
        return AD.run(self.db, 1000, self.kit, AD.ListSource(blocks), exp, **kw)

    def rows(self, table, exp="E1"):
        return self.db.execute(f"SELECT * FROM {table} WHERE experiment_id=?", (exp,)).fetchall()


class Reproduction(Base):
    def test_pooled_bias_is_the_v1_rule(self):
        rows = [dict(slot=i, asset="BTC", p=0.5 + (i % 7 - 3) * 0.01, up=1 if i % 3 else 0) for i in range(500)]
        p = M.registry()
        pooled = next(m for m in p if m.id == "pooled-bias-1")
        par = pooled.fit(rows, dict(kit=self.kit, economics_protocol={}))
        want = max(-0.02, min(0.02, sum(r["up"] - r["p"] for r in rows) / (len(rows) + 168)))     # V1: learn.py pooled-bias-1
        self.assertAlmostEqual(par["adj"], want, 12)
        self.assertAlmostEqual(pooled.apply(par, rows[0]), min(1, max(0, rows[0]["p"] + want)), 12)


class Learning(Base):
    def test_M_nothing_to_learn_keeps_the_incumbent(self):
        s = self.run_exp(world(24, 1))
        self.assertIn(s["selector"]["verdict"], ("NO_MEASURABLE_IMPROVEMENT", "INSUFFICIENT_EVIDENCE"))
        self.assertEqual(s["next"], "RETAIN_INCUMBENT")
        self.assertFalse(s["promotion_eligible"])
        self.assertGreater(s["selector"]["choices"].get("incumbent", 0), 0.7 * s["blocks_scored"])

    def test_C_asset_specific_bias_is_discovered_and_chosen_only_after_evidence(self):
        s = self.run_exp(world(30, 2, bias_btc=0.02, bias_eth=-0.02))
        ch = s["selector"]["choices"]
        self.assertEqual(sum(ch.values()), s["blocks_scored"])
        early = self.db.execute("SELECT method_id FROM ev_commitments WHERE experiment_id='E1' ORDER BY block LIMIT 5").fetchall()
        self.assertTrue(all(r[0] == "incumbent" for r in early), "no method may be chosen before min_select_blocks of matured evidence")
        self.assertGreater(s["methods"]["asset-bias-1"]["mean_brier_improvement"], s["methods"]["pooled-bias-1"]["mean_brier_improvement"])
        self.assertGreater(s["selector"]["blocks_not_incumbent"], 0, "a real, persistent per-asset bias should eventually be learned")
        self.assertLessEqual(s["selector"]["mean_brier_improvement"], s["hindsight_upper_bound"]["mean_brier_improvement"] + 1e-12)
        self.assertEqual(s["hindsight_upper_bound"]["label"], "HINDSIGHT_UPPER_BOUND_NOT_ACHIEVABLE")
        for a in ("BTC", "ETH"):
            self.assertIn("by_asset_" + a, s["selector"])

    def test_B_a_method_that_harms_is_never_credited(self):
        bad = type("Bad", (M.Method,), dict(id="always-up", fit=lambda s, r, c: {}, apply=lambda s, p, row: 0.99))
        s = self.run_exp(world(24, 3), methods=[M.Incumbent(), bad()])
        self.assertEqual(s["methods"]["always-up"]["verdict"], "HISTORICAL_DETERIORATION")
        self.assertEqual(s["selector"]["blocks_not_incumbent"], 0)
        st = {r["status"] for r in self.rows("ev_method_events")}
        self.assertTrue(st & {"REDUCED", "SUSPENDED", "RETIRED"})

    def test_D_regime_method_falls_back_when_regime_is_unknown(self):
        known = world(24, 4, regime_bias={"TREND": 0.03, "RANGE": -0.03, None: 0.0})
        s = self.run_exp(known)
        self.assertIn("regime-bias-1", s["methods"])
        none = [(lo, [dict(r, regime=None) for r in rows]) for lo, rows in known]
        t = AD.run(self.db, 1000, self.kit, AD.ListSource(none), "E2")
        pooled = t["methods"]["pooled-bias-1"]["mean_brier_improvement"]
        self.assertAlmostEqual(t["methods"]["regime-bias-1"]["mean_brier_improvement"], pooled, 9)

    def test_scores_use_identical_rows_for_every_method(self):
        self.run_exp(world(12, 5))
        for b in {r["block"] for r in self.rows("ev_block_scores")}:
            ns = {r["n"] for r in self.rows("ev_block_scores") if r["block"] == b}
            self.assertEqual(len(ns), 1)


class Governance(Base):
    def test_holdout_is_refused_and_recorded(self):
        blocks = world(20, 6)
        sealed = blocks[15][0]
        s = self.run_exp(blocks, sealed_from=sealed)
        self.assertEqual(s["last_block"], blocks[14][0])
        refused = [r for r in self.rows("ev_exposure") if r["role"] == "HOLDOUT_REFUSED"]
        self.assertEqual(len(refused), 5)
        self.assertFalse([r for r in self.rows("ev_block_scores") if r["block"] >= sealed])
        self.assertFalse([r for r in self.rows("ev_exposure") if r["role"] in ("TRAINING", "EVALUATION") and r["range_end"] > sealed + W])

    def test_training_stops_a_gap_before_each_block(self):
        self.run_exp(world(14, 7))
        for c in self.rows("ev_commitments"):
            self.assertLess(c["training_cutoff"], c["block"] - AD.DEFAULTS["gap"] + 1)

    def test_rerun_is_idempotent_and_changed_evidence_is_refused(self):
        blocks = world(14, 8)
        a = self.run_exp(blocks)
        n = self.db.execute("SELECT count(*) FROM ev_commitments").fetchone()[0]
        b = self.run_exp(blocks)
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))
        self.assertEqual(n, self.db.execute("SELECT count(*) FROM ev_commitments").fetchone()[0])
        tampered = [(lo, [dict(r, up=1 - r["up"]) if r["slot"] == blocks[3][0] else r for r in rows]) for lo, rows in blocks]
        with self.assertRaises(AD.ProtocolBreach):
            self.run_exp(tampered)

    def test_commitments_are_immutable(self):
        self.run_exp(world(10, 9))
        with self.assertRaises(Exception):
            self.db.execute("UPDATE ev_commitments SET method_id='x'")

    def test_interrupted_run_resumes_to_the_same_result(self):
        blocks = world(16, 10)
        full = self.run_exp(blocks, exp="F")
        part = self.run_exp(blocks, exp="G", max_blocks=5)
        self.assertLess(part["blocks_scored"], full["blocks_scored"])
        done = self.run_exp(blocks, exp="G")
        full["evidence_class"] = done["evidence_class"]
        self.assertEqual(done["blocks_scored"], full["blocks_scored"])
        self.assertEqual(done["selector"]["choices"], full["selector"]["choices"])


class Verdicts(unittest.TestCase):
    def test_historical_evidence_never_validates(self):
        from promotionlab.evolution import improvement as IM
        v = IM.verdict([0.01 + 0.001 * i for i in range(20)], 0.001, "HISTORICAL_RECONSTRUCTION", False)
        self.assertEqual(v, "HISTORICAL_IMPROVEMENT")
        self.assertNotIn(v, ("PROSPECTIVE_IMPROVEMENT", "VALIDATED_IMPROVEMENT"))
        self.assertEqual(IM.verdict([0.01] * 3, 0.0, "x", False), "INSUFFICIENT_EVIDENCE")
        self.assertEqual(IM.verdict([-0.01 - 0.001 * i for i in range(20)], 0.5, "x", False), "HISTORICAL_DETERIORATION")

    def test_a_single_lucky_block_is_not_improvement(self):
        from promotionlab.evolution import improvement as IM
        self.assertEqual(IM.verdict([0.5] + [-0.001] * 19, 0.001, "x", False), "NO_MEASURABLE_IMPROVEMENT")


if __name__ == "__main__":
    unittest.main()
