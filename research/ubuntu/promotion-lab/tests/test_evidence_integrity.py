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
