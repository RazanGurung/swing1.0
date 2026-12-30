"""An observation counts once. Repeating evidence must not raise training or evaluation counts; contradictory versions are quarantined with an explanation. Synthetic rows."""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_adaptive import Base, world, W  # noqa: E402

from promotionlab.evolution import evidence as EVD  # noqa: E402


def counts(db, exp):
    tr = [r["n_train"] for r in db.execute("SELECT n_train FROM ev_commitments WHERE experiment_id=? ORDER BY block", (exp,))]
    ev = [r["n"] for r in db.execute("SELECT n FROM ev_block_scores WHERE experiment_id=? AND method_id='incumbent' ORDER BY block", (exp,))]
    return tr, ev


class Integrity(Base):
    def test_repeating_every_observation_changes_nothing(self):
        once = world(8, 1)
        twice = [(s, rows + copy.deepcopy(rows)) for s, rows in once]
        a = self.run_exp(once, "ONCE")
        b = self.run_exp(twice, "TWICE")
        self.assertEqual(counts(self.db, "ONCE"), counts(self.db, "TWICE"))
        self.assertEqual(b["evidence_integrity"][EVD.IDENTICAL], sum(len(r) for _, r in once))
        self.assertEqual(a["evidence_integrity"][EVD.IDENTICAL], 0)

    def test_the_same_observation_in_a_later_block_is_not_new_evidence(self):
        blocks = world(8, 2)
        dup = copy.deepcopy(blocks)
        dup[5] = (dup[5][0], dup[5][1] + copy.deepcopy(blocks[1][1]))     # block 1's rows reappear inside block 5
        self.run_exp(blocks, "BASE")
        out = self.run_exp(dup, "DUP")
        self.assertEqual(counts(self.db, "BASE"), counts(self.db, "DUP"))
        self.assertEqual(out["evidence_integrity"][EVD.IDENTICAL], len(blocks[1][1]))

    def results(self, exp):
        """Everything a decision could rest on: what was trained on, the parameters chosen, the method selected, the scores and the verdict inputs."""
        com = [(r["block"], r["method_id"], r["params"], r["training_digest"], r["n_train"]) for r in self.db.execute("SELECT * FROM ev_commitments WHERE experiment_id=? ORDER BY block,method_id", (exp,))]
        sc = [(r["block"], r["method_id"], r["n"], r["metrics"]) for r in self.db.execute("SELECT * FROM ev_block_scores WHERE experiment_id=? ORDER BY block,method_id", (exp,))]
        return com, sc

    def test_a_dataset_repeated_one_hundred_times_changes_nothing_that_could_change_a_decision(self):
        once = world(8, 11)
        many = [(s, rows * 100) for s, rows in once]
        a = self.run_exp(once, "X1")
        b = self.run_exp(many, "X100")
        self.assertEqual(self.results("X1"), self.results("X100"))                       # training digests, parameters, method selection, Brier scores
        for k in ("verdict", "conclusion", "promotion_eligible"):
            self.assertEqual(a.get(k), b.get(k))

    def test_ordering_and_restarts_do_not_matter(self):
        import random
        once = world(8, 12)
        shuffled = [(s, random.Random(7).sample(rows + copy.deepcopy(rows), len(rows) * 2)) for s, rows in once]
        self.run_exp(once, "ORD")
        self.run_exp(shuffled, "SHUF")
        com_a, sc_a = self.results("ORD")
        com_b, sc_b = self.results("SHUF")
        self.assertEqual([c[4] for c in com_a], [c[4] for c in com_b])                  # the same number of independent observations in every block
        self.assertEqual([x[2] for x in sc_a], [x[2] for x in sc_b])
        for _ in range(3):                                                              # repeated restart / resume cycles
            self.run_exp(shuffled, "SHUF")
        self.assertEqual(self.results("SHUF"), (com_b, sc_b))

    def test_52_repeated_observations_stay_52(self):
        rows = world(1, 3)[0][1][:52]
        blocks, events = EVD.clean([(0, rows * 2)])
        self.assertEqual(len(blocks[0][1]), 52)
        self.assertEqual(len(events), 52)

    def test_conflicting_versions_are_all_excluded_and_explained(self):
        blocks = world(8, 4)
        bad = copy.deepcopy(blocks)
        victim = dict(bad[3][1][0])
        victim["up"] = 1 - victim["up"]
        bad[3] = (bad[3][0], bad[3][1] + [victim])
        out = self.run_exp(bad, "CONF")
        self.assertEqual(out["evidence_integrity"][EVD.CONFLICT], 2)       # the original and the contradiction
        q = self.rows("ev_evidence_quarantine", "CONF")
        self.assertEqual(len(q), 2)
        self.assertTrue(all("different versions" in r["explanation"] for r in q))
        self.run_exp(blocks, "CLEAN")
        tr_bad, ev_bad = counts(self.db, "CONF")
        tr_ok, ev_ok = counts(self.db, "CLEAN")
        self.assertEqual(sum(ev_bad), sum(ev_ok) - 1)                      # exactly one observation fewer evaluated, neither version

    def test_quarantine_is_append_only_and_rerun_is_idempotent(self):
        once = world(6, 5)
        twice = [(s, rows + copy.deepcopy(rows)) for s, rows in once]
        self.run_exp(twice, "R")
        n = len(self.rows("ev_evidence_quarantine", "R"))
        self.run_exp(twice, "R")
        self.assertEqual(len(self.rows("ev_evidence_quarantine", "R")), n)
        import sqlite3
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.execute("DELETE FROM ev_evidence_quarantine")

    def test_rows_without_identity_dedupe_by_content_only(self):
        blocks, events = EVD.clean([(0, [dict(p=.5, up=1), dict(p=.5, up=1), dict(p=.5, up=0)])])
        self.assertEqual(len(blocks[0][1]), 2)
        self.assertEqual(len(events), 1)


if __name__ == "__main__":
    unittest.main()
