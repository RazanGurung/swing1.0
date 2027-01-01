"""Controlled synthetic experiments proving the independent evaluation recognises good, bad and spurious candidates.
Synthetic results exist only in these tests and never reach a production report."""
import dataclasses
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import synth  # noqa: E402
import configuration as C  # noqa: E402
from backtesting import splits  # noqa: E402
from candidates import library  # noqa: E402
from configuration import B, WEEK  # noqa: E402
from evaluation import pairs, review as R  # noqa: E402
from source_adapters.base import Opp  # noqa: E402
from validation import walk_forward as wf  # noqa: E402

PROTO = C.load_protocol()[0]
START = 20_000 * 86_400_000 // 86_400_000 * 86_400_000     # an exact UTC day boundary
NOW = START + 12 * WEEK + 4 * B + 2 * 3_600_000
sig = synth.sig


def make_rows(parent_sharp=3.0, cand_fn=None, weeks=12, per_week=42, seed=3, signal=0.4, labels=True):
    g = random.Random(seed)
    rows = []
    for k in range(weeks * per_week):
        z = g.gauss(0, 1.5)
        q = sig(signal * z)
        y = int(g.random() < q)
        pp = min(.999, max(.001, sig(parent_sharp * signal * z)))
        pc = cand_fn(z, q, y, g) if cand_fn else pp
        rows.append(dict(slot=k, target_open_ms=START + k * B, y=y, p_parent=pp, p_cand=min(.999, max(.001, pc)), p_base=.5,
                         abstained=False, regime={}, pay=None))
    return rows


def review(rows, family=3, incidents=(), seed="s", now=NOW):
    return R.review(rows, START, now, PROTO, family_size=family, incidents=list(incidents), seed=seed)


class ScientificValidation(unittest.TestCase):
    def test_genuinely_better_candidate_is_recognised(self):
        r = review(make_rows(cand_fn=lambda z, q, y, g: sig(.4 * z)))     # calibrated candidate vs overconfident parent
        self.assertEqual(r["verdict"], C.V_IMPROVED, r["reasons"])
        self.assertGreater(r["summary"]["gain"], PROTO["margin"])

    def test_genuinely_worse_candidate_is_recognised(self):
        r = review(make_rows(parent_sharp=1.0, cand_fn=lambda z, q, y, g: sig(1.4 * z)))
        self.assertEqual(r["verdict"], C.V_DEGRADED, r["reasons"])

    def test_random_variation_is_not_called_an_improvement(self):
        wins = 0
        for seed in range(40):
            rows = make_rows(parent_sharp=1.0, seed=seed, cand_fn=lambda z, q, y, g: sig(.4 * z) + g.gauss(0, .03))
            wins += review(rows, seed=f"n{seed}")["verdict"] == C.V_IMPROVED
        self.assertLessEqual(wins, 2, "false-positive rate far above the family-adjusted level")

    def test_insufficient_observations_cannot_be_declared_anything(self):
        rows = make_rows(cand_fn=lambda z, q, y, g: sig(.4 * z))[:150]
        r = review(rows)
        self.assertEqual(r["verdict"], C.V_INSUFFICIENT)

    def test_interim_window_gives_no_verdict(self):
        r = review(make_rows(cand_fn=lambda z, q, y, g: sig(.4 * z)), now=START + 6 * WEEK)
        self.assertEqual(r["verdict"], C.V_SHADOW)

    def test_integrity_incident_blocks_success(self):
        r = review(make_rows(cand_fn=lambda z, q, y, g: sig(.4 * z)), incidents=["parent_prediction_revised: slot 5"])
        self.assertEqual(r["verdict"], C.V_INTEGRITY)

    def test_more_candidates_make_the_threshold_stricter(self):
        rows = make_rows(cand_fn=lambda z, q, y, g: sig(.4 * z) * .6 + sig(3.0 * .4 * z) * .4)   # modest improvement
        r1, r5 = review(rows, family=1), review(rows, family=5)
        self.assertLess(r5["alpha_adjusted"], r1["alpha_adjusted"])

    def test_selective_coverage_cannot_manufacture_success(self):
        def cand(z, q, y, g):
            return .999 if (y == 1 and g.random() < .1) else .5     # looks perfect when it speaks, silent otherwise
        rows = make_rows(cand_fn=cand)
        for r in rows:
            r["abstained"] = r["p_cand"] == .5
            if r["abstained"]:
                r["p_cand"] = r["p_base"]
        out = review(rows)
        self.assertNotEqual(out["verdict"], C.V_IMPROVED, out["reasons"])
        self.assertLess(out["summary"]["coverage"], PROTO["shadow"]["min_coverage"])

    def test_accuracy_gain_with_worse_financial_risk_is_not_accepted(self):
        s = dict(logloss_gain=0.01, bias_parent=0.0, bias_candidate=0.0, regimes={},
                 financial=dict(available=True, sufficient=True, parent=dict(net=50.0, trades=80, max_drawdown=10.0),
                                candidate=dict(net=-5.0, trades=90, max_drawdown=25.0)))
        bad = pairs.protected_failures(s, PROTO)
        self.assertIn("max_drawdown", bad)
        self.assertIn("net_paper_result", bad)

    def test_regime_deterioration_is_a_protected_failure(self):
        s = dict(logloss_gain=0.0, bias_parent=0.0, bias_candidate=0.0, regimes={"volatility:HIGH_VOL": dict(n=80, gain=-0.03)}, financial={})
        self.assertIn("regime:volatility:HIGH_VOL", pairs.protected_failures(s, PROTO))

    def test_overfitted_candidate_fails_walk_forward(self):
        # strong in-sample gain, negative out-of-sample gain in every fold -> judged as failed
        g = random.Random(1)
        folds = []
        for k in range(4):
            rows = []
            for i in range(80):
                y = int(g.random() < .5)
                rows.append(dict(slot=k * 100 + i, y=y, p_parent=.5, p_cand=.9 if g.random() < .5 else .1, p_base=.5, abstained=False,
                                 regime={}, pay=None))
            folds.append(dict(fold=k, rows=rows, train_n=300, first_slot=k * 100, last_slot=k * 100 + 79))
        verdict = wf.judge(folds, PROTO, "x")
        self.assertFalse(verdict["passed"])
        self.assertTrue(verdict["reasons"])

    def test_candidates_cannot_read_outcomes(self):
        spec = library.validate({"strategy": "probability_shrinkage", "params": {}})
        train = [Opp(slot=i, issued_ms=0, version=1, p=.7, base=.5, y=i % 2) for i in range(200)]
        fitted = library.fit(spec, train)
        a = library.predict(spec, fitted, Opp(slot=1, issued_ms=0, version=1, p=.8, base=.5, y=1, pay={"1": 5}))
        b = library.predict(spec, fitted, Opp(slot=1, issued_ms=0, version=1, p=.8, base=.5, y=0, pay={"1": -5}))
        self.assertEqual(a, b)

    def test_splits_purge_label_overlap_and_never_shuffle(self):
        opps = [Opp(slot=1000 + i, issued_ms=0, version=1, p=.5, base=.5, y=1) for i in range(1000)]
        seg = splits.split(opps, PROTO["historical"]["fractions"], PROTO["historical"]["purge_slots"], PROTO["historical"]["embargo_slots"])
        order = ["train", "development", "selection", "holdout"]
        gap = PROTO["historical"]["purge_slots"] + PROTO["historical"]["embargo_slots"]
        for a, b in zip(order, order[1:]):
            self.assertLess(seg[a][-1].slot + gap - 1, seg[b][0].slot)
            self.assertEqual([o.slot for o in seg[a]], sorted(o.slot for o in seg[a]))
        self.assertTrue(all(seg[n] for n in order))

    def test_exposed_holdout_is_never_called_untouched(self):
        import database as D
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            db = D.open_engine_db(Path(t) / "x.db")
            ok, _ = splits.holdout_available(db, "m", 10, 20, "cycleA")
            self.assertTrue(ok)
            splits.record_exposure(db, 1, "m", 10, 20, "holdout", "cycleA")
            self.assertTrue(splits.holdout_available(db, "m", 10, 20, "cycleA")[0])       # same cycle family may re-use it
            self.assertFalse(splits.holdout_available(db, "m", 15, 25, "cycleB")[0])       # a later cycle may not
            splits.record_exposure(db, 2, "m", 100, 110, "diagnosis", "cycleC")
            self.assertFalse(splits.holdout_available(db, "m", 100, 110, "cycleC")[0])
            db.close()


if __name__ == "__main__":
    unittest.main()
