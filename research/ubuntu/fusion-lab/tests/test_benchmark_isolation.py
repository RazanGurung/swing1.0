"""Original CI is a benchmark. Changing only its final recommendation, probability or leverage must not change any JEV Brain decision output. The Brain still RECORDS Central's fields (comparison only);
those fields, and the one stage that records them, are the only things allowed to differ. Pure unit tests of the real decision function with isolated synthetic inputs."""
import copy
import unittest

import common  # noqa: F401
import pipeline as P
from test_pipeline import MEMBERS, PRIMARY, PROTO, ctx, inp

CI_VARIANTS = {
    "long": dict(p=0.80, decision="long"),
    "short": dict(p=0.20, decision="short"),
    "no trade": dict(p=0.50, decision="no trade"),
    "weak consensus": dict(p=0.51, decision="weak consensus"),
    "family disagreement": dict(p=0.52, decision="family disagreement"),
    "final probability changed": dict(p=0.93, decision="long"),
    "selected leverage changed": dict(p=0.60, decision="long", leverage=20),
    "selected leverage minimal": dict(p=0.60, decision="long", leverage=1),
    "missing": None,
}
# Brain outputs that must not depend on Central. central_* are the recorded comparison fields.
COMPARISON_FIELDS = ("central_p", "central_decision", "central_leverage")


def decide(c, params=None):
    return P.decide(c, "primary@1", dict(PRIMARY, **(params or {})), PROTO, "fusion-primary")


def brain_view(r):
    """Everything the Brain decided, minus the comparison fields and the stage that records Central for comparison."""
    out = {k: v for k, v in r.items() if k not in COMPARISON_FIELDS and k not in ("stages", "decision_id")}
    out["stages"] = [s for s in r["stages"] if s["stage"] != "CENTRAL_CONTEXT"]
    return out


SCENARIOS = {
    "strong long evidence": ctx(0.72),
    "strong short evidence": ctx(0.28),
    "weak evidence (no trade)": ctx(0.51),
    "no forecasts": ctx(forecasts=None),
    "specialists disagree": ctx(forecasts=dict(zip(MEMBERS, [0.75, 0.70, 0.30, 0.28, 0.65, 0.35]))),
}


class Isolation(unittest.TestCase):
    def test_no_central_variant_changes_any_brain_output(self):
        for sname, base in SCENARIOS.items():
            ref = brain_view(decide(copy.deepcopy(dict(base, central=dict(p=0.6, decision="long")))))
            for vname, central in CI_VARIANTS.items():
                with self.subTest(scenario=sname, central=vname):
                    got = brain_view(decide(copy.deepcopy(dict(base, central=central))))
                    self.assertEqual(got, ref)

    def test_named_outputs_are_unchanged(self):
        base = SCENARIOS["strong long evidence"]
        ref = decide(dict(base, central=dict(p=0.6, decision="long")))
        for vname, central in CI_VARIANTS.items():
            r = decide(dict(base, central=central))
            for field in ("p_fused", "uncertainty", "ev_usd", "score_usd", "side", "action", "leverage", "margin_usd", "risk_budget_usd", "plan", "alternatives", "no_trade_reason"):
                self.assertEqual(r[field], ref[field], (vname, field))

    def test_a_decision_is_only_ever_the_brains_own(self):
        for sname, base in SCENARIOS.items():
            actions = {decide(dict(base, central=c))["action"] for c in CI_VARIANTS.values()}
            self.assertEqual(len(actions), 1, (sname, actions))              # never LONG under one CI and NO_TRADE under another

    def test_the_benchmark_is_recorded_for_comparison_but_never_as_an_input_or_a_seventh_member(self):
        r = decide(dict(ctx(0.72), central=dict(p=0.91, decision="short", leverage=7)))
        self.assertEqual(r["central_p"], 0.91)
        self.assertEqual(r["central_decision"], "short")                      # recorded, and the Brain still decides for itself
        self.assertEqual(r["action"], "TRADE")
        self.assertEqual(r["side"], 1)
        self.assertEqual(len(PROTO["decision"]["model_members"]), 6)
        self.assertNotIn("central", PROTO["decision"]["model_members"])
        self.assertEqual(sorted(PROTO["decision"]["model_members"]), sorted(["price", "activity", "combined", "structure", "levels", "volume_reference"]))
        stage = next(s for s in r["stages"] if s["stage"] == "CENTRAL_CONTEXT")
        self.assertIn("decides independently", stage["summary"])

    def test_the_central_context_stage_cannot_block_or_gate_a_trade(self):
        for central in CI_VARIANTS.values():
            r = decide(dict(ctx(0.72), central=central))
            stage = next(s for s in r["stages"] if s["stage"] == "CENTRAL_CONTEXT")
            self.assertIn(stage["status"], ("OK", "UNAVAILABLE"))
            self.assertNotIn(stage["status"], ("BLOCKED", "REJECTED", "VETO"))


if __name__ == "__main__":
    unittest.main()
