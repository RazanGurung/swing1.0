"""Causes, behavioural screening, incumbent-reproduction gate and research knowledge. Pure functions over synthetic summaries, plus the screen over the real Fusion decision-path code."""
import json
import tempfile
import unittest
from pathlib import Path

import harness as H  # noqa: F401
from promotionlab import db as DB
from promotionlab.evolution import causes as CA
from promotionlab.evolution import knowledge as KN
from promotionlab.evolution import replaygate as RG

DAY = 86_400_000
NOW = 1_700_000_000_000


def eff(**kw):
    base = dict(evaluated=40, changed=0, by_classification={"NO_DECISION_EFFECT": 40}, original_blockers={"EXPECTED_VALUE_POSITIVE": 40}, remaining_blockers={"EXPECTED_VALUE_POSITIVE": 40},
                cleared_conditions={"MIN_EDGE": 40}, unreachable_stage_decisions=0, changed_decisions=[], insufficient=0)
    base.update(kw)
    return base


DIAG = dict(binding_condition="EXPECTED_VALUE_POSITIVE", calibration=dict(status="INSUFFICIENT_EVIDENCE", n=16, reason="16 of 80"), rejection_audit=dict(verdict="INSUFFICIENT_EVIDENCE"),
            needs=["16 of 80 calibration observations"], assets=["BTC"])


class Causes(unittest.TestCase):
    def test_a_parameter_behind_another_blocker_is_eliminated_without_simulation(self):
        d = CA.dependency_analysis(eff())
        self.assertEqual(d["verdict"], "BLOCKED_BY_ANOTHER_CONDITION")
        self.assertFalse(d["simulate"])
        self.assertEqual(d["binding_condition"], "EXPECTED_VALUE_POSITIVE")

    def test_unreachable_stage(self):
        d = CA.dependency_analysis(eff(unreachable_stage_decisions=30, remaining_blockers={}))
        self.assertEqual(d["verdict"], "ACTS_ON_AN_UNREACHABLE_STAGE")
        names = {c["cause"] for c in CA.failure_causes(eff(unreachable_stage_decisions=30, remaining_blockers={}), None)}
        self.assertIn("UNREACHABLE_DECISION_STAGE", names)

    def test_a_change_that_alters_actions_is_worth_simulating(self):
        d = CA.dependency_analysis(eff(changed=7, by_classification={"DOWNSTREAM_CONSTRAINT_UNKNOWN": 7}))
        self.assertTrue(d["simulate"])
        self.assertEqual(d["verdict"], "CAN_ALTER_ACTION")

    def test_no_decisions_is_not_a_verdict_on_the_change(self):
        self.assertEqual(CA.dependency_analysis(eff(evaluated=0))["verdict"], "NO_DECISIONS_EXAMINED")

    def test_several_causes_each_with_its_support_and_untestable_ones_are_not_findings(self):
        cs = CA.failure_causes(eff(), DIAG, "NO_BEHAVIORAL_EFFECT")
        by = {c["cause"]: c for c in cs}
        self.assertEqual(by["REMAINING_DOWNSTREAM_BLOCKER"]["support"], "SUPPORTED")
        self.assertEqual(by["NONBINDING_PARAMETER"]["support"], "SUPPORTED")
        self.assertEqual(by["EDGE_ESTIMATION_ERROR"]["support"], "NOT_TESTABLE")
        self.assertEqual(by["PAYOFF_ESTIMATION_ERROR"]["support"], "NOT_TESTABLE")
        self.assertGreater(len(cs), 3)


class Reproduction(unittest.TestCase):
    def dec(self, i, action="NO_TRADE", ev=-0.001, reason="EXPECTED_VALUE_POSITIVE", **extra):
        d = dict(asset="BTC", slot=1000 + i, action=action, side=None, reason=reason, stages=[dict(stage="NO_TRADE_ASSESSMENT", data=dict(ev_unit=ev))], decision_id=f"D{i}")
        d.update(extra)
        return d

    def pop(self, n=30, **kw):
        return [self.dec(i, **kw) for i in range(n)]

    def test_reproduced_when_the_replayed_incumbent_matches(self):
        r = RG.reproduction_report(self.pop(), self.pop())
        self.assertEqual(r["status"], "REPRODUCED")
        self.assertEqual(r["ceiling"], "HISTORICAL_ESTIMATE")

    def test_a_mismatch_caps_the_evidence_and_blocks_a_financial_claim(self):
        rep = self.pop()
        rep[3] = self.dec(3, action="TRADE")
        r = RG.reproduction_report(self.pop(), rep)
        self.assertEqual(r["status"], "RECONSTRUCTION_MISMATCH")
        self.assertEqual(r["ceiling"], "DIAGNOSTIC_ONLY")
        out = RG.final_outcome(response=dict(experiment_status="COMPLETED", financial_metrics=dict(net_vs_incumbent=12.5)), reproduction=r)
        self.assertEqual(out["outcome"], "RECONSTRUCTION_MISMATCH")

    def test_expected_value_arithmetic_difference_is_a_mismatch(self):
        rep = self.pop()
        rep[0] = self.dec(0, ev=+0.004)
        self.assertEqual(RG.reproduction_report(self.pop(), rep)["status"], "RECONSTRUCTION_MISMATCH")

    def test_no_overlap_cannot_be_verified(self):
        other = [dict(self.dec(i), slot=9000 + i) for i in range(30)]
        self.assertEqual(RG.reproduction_report(self.pop(), other)["status"], "NOT_APPLICABLE")

    def test_thin_overlap_is_insufficient(self):
        self.assertEqual(RG.reproduction_report(self.pop(5), self.pop(5))["status"], "INSUFFICIENT_OVERLAP")

    def test_a_financial_number_without_a_reproduction_check_says_so(self):
        out = RG.final_outcome(response=dict(experiment_status="COMPLETED", financial_metrics=dict(net_vs_incumbent=3.0)))
        self.assertEqual(out["outcome"], "FINANCIALLY_EVALUATED")
        self.assertEqual(out["evidence_ceiling"], "UNVERIFIED_INCUMBENT")
        self.assertTrue(out["reasons"])

    def test_unavailable_replay_is_unresolved_not_a_result(self):
        out = RG.final_outcome(response=dict(experiment_status="REQUIRES_NEW_CAPABILITY", limitations=["portfolio replay is not available"]))
        self.assertEqual(out["outcome"], "UNRESOLVED_EXECUTION")

    def test_screen_verdicts_map_into_the_shared_vocabulary(self):
        for verdict, expected in (("NO_INCREMENTAL_BEHAVIOR", "NO_DECISION_EFFECT"), ("BEHAVIOR_CHANGED_DOWNSTREAM_UNEVALUATED", "UNRESOLVED_EXECUTION"),
                                  ("BEHAVIOR_CHANGED_FINANCIALLY_UNRESOLVED", "PARTIAL_EVIDENCE")):
            o = RG.final_outcome(screen=dict(verdict=verdict, reason="r"))
            self.assertEqual(o["outcome"], expected)
            self.assertIn(o["outcome"], RG.OUTCOMES)

    def test_fidelity_names_missing_inputs(self):
        f = RG.reconstruction_fidelity(dict(decision_id="D1", stages=[]))
        self.assertEqual(f["fidelity"], "PARTIALLY_RECONSTRUCTED")
        self.assertTrue(f["missing_inputs"])

    def test_escalation_only_when_a_full_replay_is_needed(self):
        self.assertIsNone(RG.escalation_request("Q", None, dict(needs_full_replay=False), "inc", "chal", ["BTC"], 1, 9))
        req = RG.escalation_request("Q", None, dict(needs_full_replay=True, changes={"win_scale": [1.0, 1.6]}), "inc", "chal", ["BTC"], 1000, 2000)
        self.assertEqual(req["challenger_policy"], "chal")
        self.assertEqual(req["decision_parameters"]["changes"], {"win_scale": [1.0, 1.6]})


class Knowledge(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = DB.migrate(DB.open_db(Path(self.tmp.name) / "k.db"), NOW)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.db.close)

    def test_a_failure_teaches_scoped_expiring_knowledge_that_is_not_an_improvement(self):
        n = KN.record(self.db, NOW, {"min_edge": (0.02, 0.015)}, eff(), DIAG, "NO_BEHAVIORAL_EFFECT", reference="F1")
        self.assertGreater(n, 0)
        rep = KN.report(self.db, NOW)
        self.assertFalse(rep["counts_as_trading_improvement"])
        self.assertIsNone(rep["adopted_trading_skills"])
        row = rep["items"][0]
        self.assertTrue(row["limitations"] and row["reconsider"] and row["expires_ms"] > NOW)
        self.assertEqual(row["kind"], "RESEARCH_KNOWLEDGE")

    def test_recording_the_same_lesson_twice_adds_nothing(self):
        KN.record(self.db, NOW, {"min_edge": (0.02, 0.015)}, eff(), DIAG, "x")
        self.assertEqual(KN.record(self.db, NOW + 1, {"min_edge": (0.02, 0.015)}, eff(), DIAG, "x"), 0)

    def test_a_thin_observation_is_observation_only_and_short_lived(self):
        KN.record(self.db, NOW, {"min_edge": (0.02, 0.015)}, eff(evaluated=5), DIAG, "x")
        row = KN.report(self.db, NOW)["items"][0]
        self.assertEqual(row["confidence"], "LOW")
        self.assertLessEqual(row["expires_ms"] - NOW, 14 * DAY)
        self.assertIn("never a rule", " ".join(row["limitations"]))

    def test_knowledge_expires(self):
        KN.record(self.db, NOW, {"min_edge": (0.02, 0.015)}, eff(), DIAG, "x")
        self.assertEqual(KN.report(self.db, NOW + 400 * DAY)["expired"], len(KN.report(self.db, NOW)["items"]))

    def test_specialist_feedback_is_routed_only_for_supported_causes(self):
        supported = dict(DIAG, calibration=dict(status="CALIBRATION_SUPPORTED"))
        kinds = {s["cause"] for s in KN.specialist_findings(eff(), supported, "x")}
        self.assertIn("EDGE_ESTIMATION_ERROR", kinds)
        self.assertEqual(KN.specialist_findings(eff(), DIAG, "x"), [])

    def test_the_store_is_append_only(self):
        KN.record(self.db, NOW, {"min_edge": (0.02, 0.015)}, eff(), DIAG, "x")
        with self.assertRaises(Exception):
            self.db.execute("UPDATE ev_knowledge SET statement='changed'")
        with self.assertRaises(Exception):
            self.db.execute("DELETE FROM ev_knowledge")


if __name__ == "__main__":
    unittest.main()
