import copy
import json
import math
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import configuration as C  # noqa: E402
import database as D  # noqa: E402
from tests import synth  # noqa: E402
from weighting import analysis, constraints, ensemble, policies  # noqa: E402

PROTO, _ = C.load_protocol()


def ctx_of(inputs, history=(), slot=1000, at=None, prev=None):
    return dict(asset="BTC", slot=slot, at=at or C.B * (slot + 1) + 1_800_000, inputs=inputs, history=list(history), proto=PROTO, prev=prev)


def inputs(p=0.5, v=1, slot=1000, **over):
    at = C.B * (slot + 1) + 1_800_000
    return {m: dict(p=over.get(m, p), v=v, issued=at - 60_000) for m in C.MEMBERS}


def hist_row(slot, ins, y):
    return dict(slot=slot, at=C.B * (slot + 1), inputs=ins, y=y, scored=C.B * (slot + 4))


class Constraints(unittest.TestCase):
    ALL = list(C.MEMBERS)

    def test_normalized_nonnegative_finite(self):
        w, flags, bad = constraints.apply({m: 1.0 + i for i, m in enumerate(self.ALL)}, self.ALL, [], None, PROTO)
        self.assertIsNone(bad)
        self.assertAlmostEqual(sum(w.values()), 1.0, 9)
        self.assertTrue(all(v >= 0 and math.isfinite(v) for v in w.values()))
        self.assertTrue(constraints.satisfies(w, {m: PROTO["constraints"]["max_member_weight"] for m in self.ALL}, PROTO["constraints"]["max_family_weight"]))

    def test_member_cap_binds(self):
        raw = {m: (100.0 if m == "price" else 1.0) for m in self.ALL}
        w, flags, bad = constraints.apply(raw, self.ALL, [], None, PROTO)
        self.assertLessEqual(w["price"], PROTO["constraints"]["max_member_weight"] + 1e-9)
        self.assertAlmostEqual(sum(w.values()), 1.0, 9)

    def test_family_cap_binds(self):
        raw = {m: (10.0 if C.MEMBERS[m]["family"] == "ml" else 0.01) for m in self.ALL}
        w, flags, bad = constraints.apply(raw, self.ALL, [], None, PROTO)
        self.assertIsNone(bad)
        self.assertLessEqual(constraints.family_totals(w)["ml"], PROTO["constraints"]["max_family_weight"] + 1e-6)

    def test_infeasible_is_reported_not_silently_violated(self):
        two = ["price", "structure"]
        w, flags, bad = constraints.apply({"price": 1.0, "structure": 1.0}, two, [], None, PROTO)
        self.assertIsNotNone(bad)          # two members cannot satisfy a 0.45 member cap
        self.assertIsNone(w)

    def test_rate_limit_and_ineligible_zero(self):
        prev = {m: 1 / 6 for m in self.ALL}
        raw = {m: (50.0 if m == "levels" else 1.0) for m in self.ALL}
        w, flags, bad = constraints.apply(raw, self.ALL, [], prev, PROTO)
        self.assertIsNone(bad)
        self.assertLessEqual(abs(w["levels"] - prev["levels"]), PROTO["constraints"]["max_change_per_decision"] + 1e-6)
        self.assertNotIn("combined", constraints.normalize({"price": 1.0}) or {})

    def test_nonfinite_scores_rejected(self):
        self.assertIsNone(constraints.normalize({"a": float("nan"), "b": 1.0}))
        self.assertIsNone(constraints.normalize({"a": 0.0, "b": 0.0}))
        w, _, bad = constraints.apply({m: float("inf") for m in self.ALL}, self.ALL, [], None, PROTO)
        self.assertIsNone(w)

    def test_intro_cap_limits_new_member_when_feasible(self):
        raw = {m: 1.0 for m in self.ALL}
        w, flags, bad = constraints.apply(raw, self.ALL, ["price"], None, PROTO)
        self.assertLessEqual(w["price"], PROTO["constraints"]["intro_weight_cap"] + 1e-9)
        self.assertIn("INTRO_CAP", flags)

    def test_cold_start_all_new_relaxes_intro_cap(self):
        w, flags, bad = constraints.apply({m: 1.0 for m in self.ALL}, self.ALL, self.ALL, None, PROTO)
        self.assertIsNone(bad)
        self.assertIn("COLD_START_INTRO_CAP_RELAXED", flags)


class Eligibility(unittest.TestCase):
    def test_statuses(self):
        ins = inputs()
        ins["price"]["issued"] = ctx_of(ins)["at"] + 1            # issued after the decision: stale/invalid
        ins["activity"]["p"] = 1.5
        st = ensemble.eligibility(ctx_of(ins))
        self.assertEqual(st["price"][0], C.STALE)
        self.assertEqual(st["activity"][0], C.MISSING)
        self.assertEqual(st["combined"][0], C.NEW_MODEL)
        hist = [hist_row(900 - k, inputs(0.55, slot=900 - k), 1) for k in range(20)]
        st = ensemble.eligibility(ctx_of(inputs(), hist))
        self.assertEqual(st["combined"][0], C.LIMITED)
        hist = [hist_row(900 - k, inputs(0.55, slot=900 - k), 1) for k in range(40)]
        self.assertEqual(ensemble.eligibility(ctx_of(inputs(), hist))["combined"][0], C.ELIGIBLE)

    def test_new_version_inherits_no_skill(self):
        hist = [hist_row(900 - k, inputs(0.9, v=1, slot=900 - k), 1) for k in range(60)]
        st = ensemble.eligibility(ctx_of(inputs(v=2), hist))
        self.assertTrue(all(s == C.NEW_MODEL for s, _ in st.values()))

    def test_too_few_models_abstains_explicitly(self):
        ins = inputs()
        for m in list(C.MEMBERS)[1:]:
            ins[m]["p"] = float("nan")
        d = ensemble.decide(dict(kind="long_term", params={}, constrained=True), ctx_of(ins))
        self.assertEqual(d["action"], "abstain")
        self.assertEqual(d["abstain_reason"], "INSUFFICIENT_ELIGIBLE_MODELS")
        self.assertIsNone(d["p_combined"])


class Policies(unittest.TestCase):
    def test_cold_start_equals_incumbent_and_is_finite(self):
        d = ensemble.decide(dict(kind="central_replica", params={}), ctx_of(inputs(0.52)))
        for kind in policies.KINDS:
            r = ensemble.decide(dict(kind=kind, params=dict(half_life_slots=24, eta=1.0, strength=0.5, blend=0.5, prior_n=32, ridge_lambda=0.5)), ctx_of(inputs(0.52)))
            self.assertTrue(0 <= r["p_combined"] <= 1, kind)
            self.assertAlmostEqual(sum(r["weights"].values()), 1.0, 9, kind)
            self.assertTrue(all(math.isfinite(v) and v >= 0 for v in r["weights"].values()), kind)
        self.assertAlmostEqual(d["p_combined"], 0.52, 9)

    def test_superior_model_gains_weight_and_idempotent(self):
        g = __import__("random").Random(3)
        hist = []
        for k in range(150):
            y = 1 if g.random() < 0.5 else 0
            good = 0.8 if y else 0.2
            ins = inputs(0.5, slot=800 - k)
            ins["combined"]["p"] = good
            hist.append(hist_row(800 - k, ins, y))
        ctx = ctx_of(inputs(0.5), hist)
        a = ensemble.decide(dict(kind="long_term", params={"prior_n": 32}, constrained=True), ctx)
        b = ensemble.decide(dict(kind="long_term", params={"prior_n": 32}, constrained=True), ctx)
        self.assertEqual(a["weights"], b["weights"])           # idempotent: same settled evidence, same weights
        self.assertGreater(a["weights"]["combined"], max(v for k, v in a["weights"].items() if k != "combined"))
        dup = ensemble.decide(dict(kind="long_term", params={"prior_n": 32}, constrained=True), ctx_of(inputs(0.5), hist + hist[:1]))
        self.assertTrue(dup["weights"])                         # duplicate rows cannot crash; the engine de-duplicates by primary key

    def test_identical_variants_share_one_vote_under_diversity(self):
        """Price and Activity are near-copies; Combined is an independent signal of equal skill. Diversity must favour the independent one."""
        g = __import__("random").Random(4)
        hist = []
        clip = lambda x: min(0.95, max(0.05, x))
        for k in range(200):
            y = 1 if g.random() < 0.5 else 0
            signal = lambda: clip(0.5 + (0.1 if y else -0.1) + g.gauss(0, 0.08))
            base = signal()
            ins = inputs(0.5, slot=800 - k)
            ins["price"]["p"] = clip(base + g.gauss(0, 0.001))
            ins["activity"]["p"] = clip(base + g.gauss(0, 0.001))
            ins["combined"]["p"] = signal()
            for m in ("structure", "levels", "volume_reference"):
                ins[m]["p"] = signal()
            hist.append(hist_row(800 - k, ins, y))
        ctx = ctx_of(inputs(0.5), hist)
        lt = ensemble.decide(dict(kind="long_term", params={"prior_n": 32}, constrained=False), ctx)
        dv = ensemble.decide(dict(kind="diversity", params={"strength": 1.0, "prior_n": 32}, constrained=False), ctx)
        self.assertLess(dv["weights"]["price"], lt["weights"]["price"])
        self.assertGreater(dv["weights"]["combined"] / dv["weights"]["price"], lt["weights"]["combined"] / lt["weights"]["price"])

    def test_online_hedge_replay_twice_same_result(self):
        hist = [hist_row(800 - k, inputs(0.6, slot=800 - k), k % 2) for k in range(80)]
        a = ensemble.decide(dict(kind="online_hedge", params={"eta": 2.0}, constrained=True), ctx_of(inputs(), hist))
        b = ensemble.decide(dict(kind="online_hedge", params={"eta": 2.0}, constrained=True), ctx_of(inputs(), hist))
        self.assertEqual(a["weights"], b["weights"])

    def test_perfectly_correlated_models_do_not_break_correlation_estimates(self):
        hist = [hist_row(800 - k, inputs(0.5 + (k % 7) / 100, slot=800 - k), k % 2) for k in range(100)]
        m = analysis.correlation_matrix(list(reversed(hist)), PROTO)
        pair = next(x for x in m["pairs"] if x["a"] == "price" and x["b"] == "activity")
        self.assertAlmostEqual(pair["forecast_correlation"], 1.0, 6)
        self.assertTrue(pair["redundant"])
        none = analysis.correlation_matrix(list(reversed(hist[:10])), PROTO)
        self.assertIsNone(none["pairs"][0]["forecast_correlation"])      # missing evidence is None, never zero
        self.assertEqual(none["pairs"][0]["status"], "INSUFFICIENT_EVIDENCE")

    def test_constant_forecasts_are_degenerate_not_nan(self):
        hist = [hist_row(800 - k, inputs(0.5, slot=800 - k), k % 2) for k in range(100)]
        m = analysis.correlation_matrix(list(reversed(hist)), PROTO)
        self.assertEqual(m["pairs"][0]["status"], "DEGENERATE")

    def test_disagreement_classes(self):
        w = {m: 1 / 6 for m in C.MEMBERS}
        self.assertEqual(ensemble.disagreement(w, {m: 0.5 for m in C.MEMBERS}, PROTO)[1], "STRONG_AGREEMENT")
        spread = dict(zip(C.MEMBERS, [0.1, 0.9, 0.1, 0.9, 0.1, 0.9]))
        self.assertEqual(ensemble.disagreement(w, spread, PROTO)[1], "EXTREME_DISAGREEMENT")
        self.assertEqual(ensemble.disagreement({"a": .5, "b": .5}, {"a": .4, "b": .6}, PROTO)[1], "INSUFFICIENT_MODELS")


class IncumbentReplica(unittest.TestCase):
    def test_replica_reproduces_real_central_over_a_long_synthetic_run(self):
        """The strongest check: Central's real decide() produced the ledger; our replica must give the identical probability and weights."""
        eng, ledger, clock, paths, tmp = synth.make_engine(synth.Market(seed=11, signal=0.2))
        self.addCleanup(eng.close)
        synth.run_slots(eng, ledger, clock, start_slot=1000, n_slots=40, step_min=60)
        rows = eng.db.execute("SELECT * FROM observations ORDER BY asset, slot").fetchall()
        self.assertGreater(len(rows), 60)
        checked = 0
        for o in rows:
            sd = eng.db.execute("SELECT * FROM shadow_decisions WHERE policy_id='central_replica@1' AND asset=? AND slot=?", (o["asset"], o["slot"])).fetchone()
            if sd is None:
                continue
            self.assertEqual(sd["p_combined"], o["central_p"], f"{o['asset']} {o['slot']}")
            recorded = json.loads(o["central_weights"])
            mine = json.loads(sd["weights"])
            for m in C.MEMBERS:
                self.assertAlmostEqual(mine[m], recorded[m], 12)
            checked += 1
        self.assertGreater(checked, 40)
        self.assertEqual(eng.db.execute("SELECT count(*) FROM incidents WHERE kind='replica_mismatch'").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
