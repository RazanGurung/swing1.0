"""Independent improvement verification, benchmarks and the sealed holdout. Pure arithmetic on recorded outcomes: synthetic numbers, no market claims."""
import random
import unittest

import synth
from replaylab import benchmarks as BM
from replaylab import config as C
from replaylab import db as DB
from replaylab import sources as S
from replaylab import verify as V

PROTO, _ = C.load_protocol()


def sides(n, shift=0.0, noise=5.0, seed=1, skip=()):
    rnd = random.Random(seed)
    base = {("BTC", s): rnd.gauss(0, noise) for s in range(n)}
    chal = {k: v + shift + rnd.gauss(0, noise / 5) for k, v in base.items() if k[1] not in skip}
    return chal, base


class Verify(unittest.TestCase):
    def test_too_few_paired_opportunities_is_insufficient_evidence_whatever_the_gain(self):
        c, i = sides(60, shift=50.0)
        r = V.compare(c, i, PROTO)
        self.assertEqual(r["classification"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(r["opportunities"], 60)

    def test_a_large_consistent_gain_is_a_historical_improvement_and_diagnostic_when_bounded(self):
        c, i = sides(300, shift=3.0)
        r = V.compare(c, i, PROTO, confirmable_fraction=0.0)
        self.assertEqual(r["classification"], "HISTORICAL_IMPROVEMENT")
        self.assertTrue(r["diagnostic_only"])
        self.assertGreater(r["ci95"][0], 0)

    def test_the_ladder_stops_at_awaiting_prospective_validation(self):
        c, i = sides(300, shift=3.0)
        r = V.compare(c, i, PROTO, confirmable_fraction=1.0, walk_forward_ok=True)
        self.assertEqual(r["classification"], "AWAITING_PROSPECTIVE_VALIDATION")
        self.assertNotIn(r["classification"], ("PROSPECTIVE_IMPROVEMENT", "VALIDATED_IMPROVEMENT"))
        self.assertIn("16", r["prospective_requirement"])

    def test_noise_is_no_measurable_improvement_and_a_loss_is_a_regression(self):
        c, i = sides(400, shift=0.0, noise=5.0, seed=4)
        self.assertEqual(V.compare(c, i, PROTO)["classification"], "NO_MEASURABLE_IMPROVEMENT")
        c2, i2 = sides(300, shift=-3.0)
        self.assertEqual(V.compare(c2, i2, PROTO)["classification"], "HISTORICAL_REGRESSION")

    def test_a_skipped_opportunity_counts_as_no_exposure_not_as_a_missing_pair(self):
        c, i = sides(200, shift=0.0, skip=set(range(0, 200, 2)))
        pairs = V.paired(c, i)
        self.assertEqual(len(pairs), 200)
        self.assertEqual(sum(1 for _, d in pairs if d == -i[("BTC", 0)]), 1)

    def test_the_bootstrap_is_deterministic_for_a_seed_and_the_multiple_comparison_adjustment_is_applied(self):
        c, i = sides(300, shift=1.2)
        a, b = V.compare(c, i, PROTO, seed=9, n_comparisons=1), V.compare(c, i, PROTO, seed=9, n_comparisons=1)
        self.assertEqual(a, b)
        many = V.compare(c, i, PROTO, seed=9, n_comparisons=40)
        self.assertGreaterEqual(many["p_adjusted"], a["p_adjusted"])
        self.assertEqual(V.holm({"a": 0.001, "b": 0.02, "c": 0.5}), {"a": True, "b": True, "c": False})
        self.assertEqual(V.holm({"a": 0.03, "b": 0.04}), {"a": False, "b": False})

    def test_the_protocol_cannot_be_weakened(self):
        import json
        raw = json.load(open(C.PROTOCOL_FILE))
        raw["improvement"]["min_independent_opportunities"] = 10
        import tempfile
        from pathlib import Path
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(raw, f)
        with self.assertRaises(ValueError):
            C.load_protocol(f.name)
        Path(f.name).unlink()


class Holdout(unittest.TestCase):
    def test_the_split_is_chronological_with_an_embargo_and_the_holdout_is_last(self):
        w = V.windows(1000, 1999, PROTO)
        self.assertEqual(w["holdout"][1], 1999)
        self.assertEqual(w["holdout"][1] - w["holdout"][0] + 1, 200)
        self.assertEqual(w["embargo"][1] - w["embargo"][0] + 1, 12)
        self.assertEqual(w["development"][1] + 1, w["embargo"][0])
        self.assertEqual(w["embargo"][1] + 1, w["holdout"][0])
        self.assertIsNone(V.windows(1000, 1020, PROTO), "too little history to seal a holdout")

    def test_opening_the_holdout_for_development_is_refused_and_every_open_is_recorded_for_good(self):
        db = DB.open_db(":memory:") if False else None
        import tempfile
        from pathlib import Path
        db = DB.open_db(Path(tempfile.mkdtemp()) / "r.db")
        DB.migrate(db, 1)
        period = (1800, 1999)
        with self.assertRaises(V.HoldoutSealed):
            V.open_holdout(db, 5, "EXP-1", period, "TUNING")
        self.assertEqual(V.exposure(db, period), {})
        V.open_holdout(db, 6, "EXP-1", period, "FINAL_EVALUATION")
        V.open_holdout(db, 7, "EXP-2", (1900, 1950), "FINAL_EVALUATION")
        self.assertEqual(V.exposure(db, period), {"FINAL_EVALUATION": 2})
        import sqlite3
        with self.assertRaises(sqlite3.DatabaseError):
            db.execute("DELETE FROM rp_holdout_access")


class Benchmarks(unittest.TestCase):
    def test_buy_and_hold_pays_costs_once_each_way_and_no_trade_is_flat(self):
        rows = synth.candles("BTC", "4h", synth.EPOCH_4H, 20, drift=0.001)
        home = synth.build_home(hot={("BTC", "4h"): rows, ("ETH", "4h"): synth.candles("ETH", "4h", synth.EPOCH_4H, 20, seed=11)})
        src = S.Sources(synth.paths_for(home))
        out = BM.summary(src, rows[0][0], rows[-1][0], PROTO)
        self.assertEqual(out["no-trade"]["pnl_usd"], 0.0)
        gross = 10_000 * (rows[-1][5] / rows[0][2] - 1)
        self.assertLess(out["btc-buy-and-hold"]["pnl_usd"], gross)
        self.assertGreater(out["btc-buy-and-hold"]["pnl_usd"], gross - 40)       # about 12 bp of fees and slippage on 10,000
        gap = BM.series(src, "BTC", rows[0][0], rows[-1][0] + 5 * synth.B, PROTO)
        self.assertIsNone(gap, "a window running past the data is reported unavailable, never padded")


if __name__ == "__main__":
    unittest.main()
