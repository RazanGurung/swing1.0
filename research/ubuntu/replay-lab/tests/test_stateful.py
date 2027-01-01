"""Chronological stateful accounting across chunk (week) boundaries on the synthetic home. Mechanics only: nothing here is evidence of skill."""
import json
import tempfile
import unittest
from pathlib import Path

import synth
from replaylab import stateful as SF
from test_runner import FIRST, Strong, build, experiment

F0 = FIRST + 100


def decisions(exp):
    return sorted((r["portfolio_id"], r["asset"], r["slot"], r["action"], r["leverage"], r["side"]) for r in exp.eng.db.execute("select portfolio_id,asset,slot,action,leverage,side from fusion_decisions"))


class Stateful(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = build()

    def make(self, name, root=None):
        root = root or tempfile.mkdtemp(prefix="stateful-")
        return experiment(self.home, name=name, root=root), root

    def test_chunking_the_range_gives_exactly_the_same_account_as_one_continuous_run(self):
        (one, _), _ = self.make("EXP-ONE")
        one.run(F0, F0 + 17)
        (many, _), _ = self.make("EXP-MANY")
        rep = SF.run_continuous(many, F0, F0 + 17, size=6)
        self.assertEqual(len(rep["chunks"]), 3)
        self.assertEqual(decisions(one), decisions(many))
        self.assertEqual(SF.snapshot(one), SF.snapshot(many))                    # a boundary resets nothing

    def test_a_boundary_that_cuts_through_an_open_position_changes_nothing(self):
        """The trading cycle on this synthetic home is three slots; a chunk of four cuts through open positions at every boundary. Before the runner could leave positions open, the chunked run
        traded where the continuous run was still ALREADY_EXPOSED."""
        (one, _), _ = self.make("EXP-ONE4")
        one.run(F0, F0 + 17)
        (many, _), _ = self.make("EXP-MANY4")
        SF.run_continuous(many, F0, F0 + 17, size=4)
        self.assertEqual(decisions(one), decisions(many))
        self.assertEqual(SF.snapshot(one), SF.snapshot(many))
        exposed = [r[0] for r in many.eng.db.execute("select count(*) from fusion_decisions where no_trade_reason='ALREADY_EXPOSED'")]
        self.assertGreater(exposed[0], 0)

    def test_every_boundary_starts_from_the_state_the_previous_chunk_ended_in(self):
        (exp, _), _ = self.make("EXP-BOUND")
        rep = SF.run_continuous(exp, F0, F0 + 17, size=6)
        self.assertEqual(len(rep["boundary_checks"]), 2)
        self.assertTrue(all(c["state_matches_previous_end"] for c in rep["boundary_checks"]))

    def test_positions_opened_before_a_boundary_are_carried_across_it(self):
        (exp, _), _ = self.make("EXP-CARRY")
        rep = SF.run_continuous(exp, F0, F0 + 11, size=4)
        carried = [len(v["open_positions"]) for c in rep["chunks"][:-1] for v in c["end_state"].values()]
        self.assertTrue(any(n > 0 for n in carried), "with a 2-bar horizon a position is open at a chunk boundary")
        for c in rep["boundary_checks"]:
            self.assertTrue(c["state_matches_previous_end"])

    def test_an_interrupted_run_resumes_without_duplicates_and_reaches_the_same_state(self):
        (full, _), _ = self.make("EXP-FULL")
        SF.run_continuous(full, F0, F0 + 17, size=6)
        (part, rdb), root = self.make("EXP-RES")
        r1 = SF.run_continuous(part, F0, F0 + 17, size=6, stop_after=1)
        self.assertEqual(len(r1["chunks"]), 1)
        self.assertIn("interrupted_before", r1)
        (again, _), _ = self.make("EXP-RES", root=root)                          # a new process over the same state directory
        r2 = SF.run_continuous(again, F0, F0 + 17, size=6)
        self.assertEqual(r2["resumed"], [(F0, F0 + 5)])
        self.assertEqual(len(r2["chunks"]), 2)
        self.assertEqual(decisions(full), decisions(again))
        n = again.eng.db.execute("select count(*) from fusion_decisions").fetchone()[0]
        self.assertEqual(n, again.eng.db.execute("select count(distinct decision_id) from fusion_decisions").fetchone()[0])

    def test_refit_is_called_once_per_new_chunk_before_that_chunk_and_never_for_a_finished_one(self):
        (exp, _), root = self.make("EXP-REFIT")
        calls = []
        SF.run_continuous(exp, F0, F0 + 11, size=6, refit=calls.append, stop_after=1)
        self.assertEqual(calls, [F0])
        (exp2, _), _ = self.make("EXP-REFIT", root=root)
        SF.run_continuous(exp2, F0, F0 + 11, size=6, refit=calls.append)
        self.assertEqual(calls, [F0, F0 + 6])

    def test_the_report_keeps_the_evaluation_modes_apart_and_a_candle_range_is_never_confirmable(self):
        (exp, _), _ = self.make("EXP-REPORT")
        SF.run_continuous(exp, F0, F0 + 17, size=6)
        rep = SF.report(exp)
        modes = rep["evaluation_modes"]
        self.assertEqual(set(modes), {"opportunity_level", "stateful_portfolio", "matched_decisions", "non_overlapping", "evidence_completeness"})
        self.assertTrue(rep["never_combined"])
        self.assertFalse(modes["evidence_completeness"]["confirmable"])
        sp = modes["stateful_portfolio"]["fusion-primary"]
        self.assertGreaterEqual(sp["max_drawdown_fraction"], 0.0)
        self.assertEqual(modes["matched_decisions"]["matched"], modes["matched_decisions"]["identical_decisions"] + modes["matched_decisions"]["different_decisions"])
        self.assertLessEqual(modes["non_overlapping"]["non_overlapping"], modes["non_overlapping"]["positions"])

    def test_the_ledger_reconciles_after_a_chunked_run(self):
        (exp, _), _ = self.make("EXP-LEDGER")
        SF.run_continuous(exp, F0, F0 + 17, size=4)
        for p in exp.eng.active_portfolios():
            r = exp.kit.PF.reconcile(exp.eng.sim, exp.eng.db, p["portfolio_id"], p["initial_equity_usd"])
            self.assertTrue(r["ok"], r["problems"])
            self.assertEqual(r["reserved"], 0)                              # the final chunk drained: nothing is left reserved

    def test_chunks_cover_the_range_exactly(self):
        self.assertEqual(list(SF.chunks(10, 25, 6)), [(10, 15), (16, 21), (22, 25)])
        self.assertEqual(list(SF.chunks(5, 4, 6)), [])


if __name__ == "__main__":
    unittest.main()
