"""The member-probability adapter against the REAL contract: a replay on the synthetic home writes Fusion's own `fusion_decision_inputs`, and the adapter reads them back read-only. Synthetic candles:
mechanics only, never skill."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
UBUNTU = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(UBUNTU / "replay-lab" / "tests"))
sys.path.insert(0, str(UBUNTU / "replay-lab"))
from harness import FUSION  # noqa: E402,F401

import test_runner as TR  # noqa: E402
from promotionlab.evolution import accountability as AC, memberarchive as MA  # noqa: E402
from promotionlab.evolution.reuse import Kit  # noqa: E402

B = TR.synth.B


class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = TR.build()
        cls.exp, cls.rdb = TR.experiment(cls.home, name="EXP-MA")
        cls.first = TR.FIRST + 100
        cls.exp.run(cls.first, cls.first + 40)
        cls.db_path = cls.exp.eng.paths.db
        rows = TR.synth.candles("BTC", "4h", TR.synth.EPOCH_4H, 400, vol=0.02), TR.synth.candles("ETH", "4h", TR.synth.EPOCH_4H, 400, seed=11, vol=0.02)
        cls.bars = {}
        for asset, rs in zip(("BTC", "ETH"), rows):
            for r in rs:
                cls.bars[(asset, r[0] // B)] = dict(o=r[2], c=r[5])
        cls.y_of = staticmethod(MA.outcome_from_bars(cls.bars))

    def test_reads_all_six_members_per_decision_from_fusions_own_table(self):
        recs, rep = MA.records(self.db_path, self.y_of)
        self.assertGreater(len(recs), 0)
        self.assertTrue(all(set(r["members"]) == set(MA.MEMBERS) for r in recs))
        self.assertEqual(rep["incomplete_members"], 0)
        self.assertEqual(rep["duplicates_dropped"], 0)
        self.assertEqual(len({(r["asset"], r["slot"]) for r in recs}), len(recs))

    def test_outcomes_use_the_trackb_label_and_unmatured_slots_are_counted_not_guessed(self):
        recs, rep = MA.records(self.db_path, self.y_of)
        r = recs[0]
        a, b = self.bars[(r["asset"], r["slot"] + 2)], self.bars[(r["asset"], r["slot"] + 3)]
        self.assertEqual(r["y"], int(b["c"] > a["o"]))
        none = MA.records(self.db_path, lambda asset, slot: None)
        self.assertEqual(none[0], [])
        self.assertEqual(none[1]["outcome_unavailable"], none[1]["decisions"])

    def test_the_holdout_is_refused_and_counted(self):
        cut = self.first + 20
        recs, rep = MA.records(self.db_path, self.y_of, sealed_from=cut)
        self.assertTrue(all(r["slot"] < cut for r in recs))
        self.assertGreater(rep["refused_holdout"], 0)

    def test_selected_and_rejected_opportunities_are_separated(self):
        recs, _ = MA.records(self.db_path, self.y_of)
        trades = [r for r in recs if r["traded"]]
        self.assertTrue(trades and len(trades) < len(recs), "the replay should both trade and abstain so that populations can be separated")
        pops = {p["population"]: p for p in AC.independence_by_population(recs)}
        self.assertIn("SELECTED_TRADES_ONLY", pops)
        self.assertIn("REJECTED_OPPORTUNITIES", pops)

    def test_the_accountability_measurements_run_on_the_adapters_records(self):
        recs, _ = MA.records(self.db_path, self.y_of)
        pops = AC.independence_by_population(recs)
        self.assertEqual(pops[0]["population"], "ALL_OPPORTUNITIES")
        self.assertIn(pops[0]["status"] if "status" in pops[0] else "OK", ("OK", "INSUFFICIENT_EVIDENCE"))
        series = [r["members"]["price"] for r in recs if r["asset"] == "BTC"]
        self.assertIn("classification", AC.responsiveness(series, [r["y"] for r in recs if r["asset"] == "BTC"]))
        groups = AC.identity_groups(recs)
        self.assertEqual(len(groups), 1)                           # the stand-in provider gives all six members one value: ONE source of information, never six
        self.assertEqual(AC.incremental_contribution(Kit(), recs), [])

    def test_reading_never_writes(self):
        before = hashlib.sha256(Path(self.db_path).read_bytes()).hexdigest()
        MA.records(self.db_path, self.y_of)
        self.assertEqual(hashlib.sha256(Path(self.db_path).read_bytes()).hexdigest(), before)

    def test_a_repeated_observation_counts_once(self):
        recs, _ = MA.records(self.db_path, self.y_of)
        from promotionlab.evolution import evidence as EVD
        again, events = EVD.clean([(0, recs + recs[:5])])
        self.assertEqual(len(again[0][1]), len(recs))
        self.assertEqual(len(events), 5)

    def test_selection_metadata_is_unavailable_unless_recorded_in_a_recognised_shape(self):
        d = Path(tempfile.mkdtemp())
        (d / "122142.json").write_text(json.dumps(dict(scores=[])))
        b, st = MA.selection_batches(d)
        self.assertEqual((b, st["status"]), ([], "UNAVAILABLE"))
        (d / "122184.json").write_text(json.dumps(dict(scores=[], selection=dict(ml=dict(choice="frequency", baseline="frequency"), structure=dict(choice="direction", baseline="frequency")))))
        b, st = MA.selection_batches(d)
        self.assertEqual(st["status"], "AVAILABLE")
        out = AC.selection_discrepancy(b)
        self.assertTrue(out["discrepancy"])                       # the ML engine selected its baseline while the consumer reads the raw output
        self.assertEqual(out["per_family"]["ml"]["consumed_raw"], 1)


if __name__ == "__main__":
    unittest.main()
