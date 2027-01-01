"""End-to-end correction lifecycle across two real engines, on clearly SYNTHETIC evidence and a controlled test clock.

  Decision Evaluation (separate process, real code) publishes a correction proposal -> Fusion consumes, screens and starts a bounded challenger -> the independent evaluator's
  report (stubbed, the only synthetic input besides the decisions) rejects the first challenger -> an identical re-proposal is recognised as a repeat -> a different proposal is
  independently validated but cannot self-promote -> with promotion separately authorised a third is promoted into the isolated paper primary -> deterioration is reported ->
  Fusion rolls back -> Decision Evaluation (again a separate process) mirrors the full, explicitly linked lifecycle.

Real production observation periods are not shortened: the evaluator reports are fixtures that stand in for evidence which can only accumulate in real time. Nothing here is a claim about
profitability."""
import hashlib
import json
import subprocess
import sys
import unittest
from pathlib import Path

import analysis as AN
import common as C
import correction as CR
import database as D
import evaluator as EV
from common import WorldCase, engine, rows
from test_correction import positive_ev_shortfall, record

NOW = 1_000_000_000_000
DE = Path(__file__).resolve().parents[2] / "decision-evaluation"
P1, P2, P3, P1B = "C-1000000000000001", "C-2000000000000002", "C-3000000000000003", "C-1000000000000009"


def bridge(*args):
    r = subprocess.run([sys.executable, "-B", str(DE / "tests" / "e2e_bridge.py"), *map(str, args)], capture_output=True, text=True, timeout=180)
    if r.returncode:
        raise AssertionError(r.stderr[-1500:])
    return json.loads(r.stdout.strip().splitlines()[-1])


@unittest.skipUnless((DE / "tests" / "e2e_bridge.py").exists(),
                     "the decision-evaluation source tree is not beside this release; the cross-engine lifecycle is verified from a full repository checkout")
class Lifecycle(WorldCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.eng = engine(cls.tmp, NOW)
        cls.eng.set_meta("epoch_ms", 0)
        cls.home = cls.tmp / "home"
        for i in range(6):                                         # synthetic: threshold-constrained shortfalls with a positive expectation
            record(cls.eng, 400 + i, 0.52, edit=positive_ev_shortfall(0.0178))
        cls.frozen = rows(cls.eng, "select params from fusion_policies where policy_id='frozen_baseline@1'")

    def report(self, subject, versus, conclusion, matched, weeks):
        return {("MATCHED_SINCE_START", subject, versus): dict(at_ms=NOW, conclusion=conclusion, body=dict(matched=matched, prospective_weeks=weeks, mean_difference=5.0, interval=[1.0, 9.0]))}

    def reviewed(self, pid, t, param_to, qid, source="FUSION"):
        # Fusion's own decisions are the evidence, so the lifecycle proposals are Fusion-sourced; the transfer rule for other engines has its own test
        bridge("publish", self.home, t, pid, qid, "min_edge", 0.02, param_to, source)
        with D.tx(self.eng.db):
            CR.consume(self.eng, t + 1)

    def lifecycle(self, t, reports=None):
        orig = EV.latest_reports
        try:
            EV.latest_reports = (lambda p: reports) if reports is not None else (lambda p: {})
            with D.tx(self.eng.db):
                return AN.lifecycle(self.eng, t)
        finally:
            EV.latest_reports = orig

    def state(self, pid):
        return CR.proposal_state(self.eng.db, pid)

    def test_full_lifecycle(self):
        primary = "fusion-primary"
        # 1. Decision Evaluation proposes; Fusion reviews it on its own recorded decisions and starts a bounded challenger
        self.reviewed(P1, NOW + 10, 0.015, "Q-e2e000000001")
        self.assertEqual(self.state(P1), "ACCEPTED_FOR_EXPERIMENT")
        self.assertEqual(self.lifecycle(NOW + 20), [("cand-001", "SHADOW_STARTED")])
        self.assertEqual(self.eng.meta("primary_portfolio_id"), primary, "starting an experiment never changes the primary")
        # 2. the independent evaluator finds no improvement: rejected, the failure is recorded
        rej = self.report("fusion-challenger-001", primary, "COMPARABLE", 150, 10.0)
        self.assertEqual(self.lifecycle(NOW + 30, rej), [("cand-001", "REJECTED")])
        self.assertEqual(self.state(P1), "REJECTED")
        # 3. an identical re-proposal is a repeat of an unsuccessful experiment
        self.reviewed(P1B, NOW + 40, 0.015, "Q-e2e000000009")
        self.assertEqual(self.state(P1B), "DUPLICATE")
        self.assertEqual(rows(self.eng, "select count(*) n from fusion_candidates")[0]["n"], 1)
        # 4. a different bounded change is validated by the independent evaluator, yet promotion is not enabled in this release
        self.reviewed(P2, NOW + 50, 0.0175, "Q-e2e000000002")
        self.assertEqual(self.lifecycle(NOW + 60), [("cand-002", "SHADOW_STARTED")])
        ok2 = self.report("fusion-challenger-002", primary, "VALIDATED_IMPROVEMENT", 300, 20.0)
        self.assertEqual(self.lifecycle(NOW + 70, ok2), [("cand-002", "PROMOTION_ELIGIBLE")])
        self.assertEqual(self.eng.meta("primary_portfolio_id"), primary, "a correction-derived challenger never self-promotes")
        # 5. promotion explicitly authorised (a separate, human decision): the next validated proposal is promoted into the isolated paper primary
        self.eng.set_meta("correction_promotion_authorised", "1")
        self.reviewed(P3, NOW + 80, 0.0165, "Q-e2e000000003")
        self.assertEqual(self.lifecycle(NOW + 90), [("cand-003", "SHADOW_STARTED")])
        ok3 = self.report("fusion-challenger-003", primary, "VALIDATED_IMPROVEMENT", 300, 20.0)
        self.assertEqual(self.lifecycle(NOW + 100, ok3), [("cand-003", "PROMOTED")])
        self.assertEqual(self.eng.meta("primary_portfolio_id"), "fusion-challenger-003")
        # 6. post-promotion monitoring sees deterioration: automatic rollback, in the same isolated environment
        bad = self.report("fusion-challenger-003", primary, "FUSION_UNDERPERFORMING", 40, 6.0)
        self.assertEqual(self.lifecycle(NOW + 110, bad), [("fusion-challenger-003", "ROLLED_BACK")])
        self.assertEqual(self.eng.meta("primary_portfolio_id"), primary)
        self.assertEqual(rows(self.eng, "select params from fusion_policies where policy_id='frozen_baseline@1'"), self.frozen, "the frozen baseline is never touched")
        for pid, final in ((P1, "REJECTED"), (P2, "PROMOTION_ELIGIBLE"), (P3, "ROLLED_BACK")):
            self.assertEqual(self.state(pid), final, pid)
        # 7. Decision Evaluation reads Fusion's records, read-only, and reconstructs the lineage from explicit identifiers
        self.eng.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        before = hashlib.sha256((self.home / "fusion-lab" / "state" / "fusion.db").read_bytes()).hexdigest()
        out = bridge("sync", self.home, NOW + 200)
        self.assertEqual(hashlib.sha256((self.home / "fusion-lab" / "state" / "fusion.db").read_bytes()).hexdigest(), before, "the evaluation engine never writes to Fusion")
        self.assertEqual(out["sync"]["illegal"], 0, out["sync"])
        states = {p: [s["state"] for s in led["states"]] for p, led in out["ledgers"].items()}
        self.assertEqual(states[P1][0], "PROPOSED")
        self.assertEqual(states[P1][-1], "REJECTED")
        self.assertEqual(states[P1B][-1], "DUPLICATE", "the repeat is closed as a duplicate of the rejected experiment, and never becomes a candidate")
        self.assertEqual(out["standing"][P1B], "CLOSED_WITHOUT_IMPROVEMENT")
        self.assertEqual(states[P2][-1], "PROMOTION_ELIGIBLE")
        self.assertEqual(states[P3][-3:], ["INDEPENDENT_REVIEW", "PROMOTED", "ROLLED_BACK"])
        self.assertEqual(out["standing"][P1], "CLOSED_WITHOUT_IMPROVEMENT")
        self.assertEqual(out["standing"][P2], "INDEPENDENTLY_VALIDATED_NOT_PROMOTED")
        self.assertEqual(out["standing"][P3], "ROLLED_BACK")
        for pid in (P1, P2, P3):
            kinds = {(l["ref_kind"], l["basis"]) for l in out["ledgers"][pid]["links"]}
            self.assertIn(("fusion_candidate", "EXPLICIT"), kinds, pid)
            self.assertNotIn("INFERRED_ASSOCIATION", {b for _, b in kinds}, "origin is recorded, so nothing is inferred")
        self.assertEqual(sorted(out["verified"]), [P2, P3], "chains that reached independent validation by explicit identifiers; the rolled-back one is not an improvement")
