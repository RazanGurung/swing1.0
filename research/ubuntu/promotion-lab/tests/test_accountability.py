"""Model accountability measured on controlled synthetic ensembles."""
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from promotionlab.evolution import accountability as A  # noqa: E402
from promotionlab.evolution.reuse import Kit  # noqa: E402


def ensemble(n=600, seed=3, copies=False, weak_complement=False):
    """Six members around a latent signal. `copies`: two members are identical (a shared baseline). `weak_complement`: one member is poor alone but carries what the others miss."""
    rnd = random.Random(seed)
    recs = []
    for i in range(n):
        a, b = rnd.gauss(0, 1), rnd.gauss(0, 1)                        # two independent latent factors; the outcome depends on both
        y = 1 if rnd.random() < 1 / (1 + 2.718 ** (-(a + b))) else 0
        sq = lambda z: 1 / (1 + 2.718 ** (-z))
        m = {"m1": sq(0.9 * a + rnd.gauss(0, .4)), "m2": sq(0.9 * a + rnd.gauss(0, .4)), "m3": sq(0.9 * a + rnd.gauss(0, .4)), "m4": sq(0.9 * a + rnd.gauss(0, .4))}
        m["m5"] = sq(0.9 * b + rnd.gauss(0, .4)) if weak_complement else sq(0.9 * a + rnd.gauss(0, .4))
        m["m6"] = m["m1"] if copies else sq(0.9 * a + rnd.gauss(0, .4))
        recs.append(dict(slot=i, y=y, members=m, traded=abs(m["m1"] - .5) > .2, week=i // 100))
    return recs


class Responsiveness(unittest.TestCase):
    def test_a_declared_baseline_may_be_constant_an_undeclared_one_is_frozen(self):
        self.assertEqual(A.responsiveness([0.52] * 50, declared_discrete=True)["classification"], "EXPECTED_STABILITY")
        self.assertEqual(A.responsiveness([0.52] * 50)["classification"], "FROZEN_MODEL")

    def test_few_observations_are_insufficient_evidence_never_a_verdict(self):
        self.assertEqual(A.responsiveness([0.5, 0.6, 0.4])["classification"], "INSUFFICIENT_EVIDENCE")

    def test_a_discrete_output_that_beats_the_base_rate_is_informative(self):
        rnd = random.Random(1)
        ys = [1 if rnd.random() < 0.5 else 0 for _ in range(300)]
        series = [0.7 if y else 0.3 for y in ys]
        series = [s if rnd.random() < 0.8 else 0.5 for s in series]
        self.assertEqual(A.responsiveness(series, ys)["classification"], "INFORMATIVE_DISCRETE_OUTPUT")

    def test_an_output_no_better_than_the_base_rate_is_low_information(self):
        rnd = random.Random(2)
        ys = [rnd.random() < .5 for _ in range(300)]
        series = [rnd.choice([0.45, 0.55, 0.6, 0.4, 0.5, 0.52, 0.48, 0.58]) for _ in range(300)]
        self.assertEqual(A.responsiveness(series, [int(y) for y in ys])["classification"], "LOW_INFORMATION")

    def test_stale_inputs_are_named_before_anything_else(self):
        self.assertEqual(A.responsiveness([0.5 + 0.01 * (i % 7) for i in range(60)], stale_flags=[True] * 40 + [False] * 20)["classification"], "STALE_INPUT")

    def test_a_continuous_output_that_almost_never_moves_is_slow(self):
        s = [0.5 + 0.0001 * (i % 9) for i in range(300)]
        self.assertEqual(A.responsiveness(s)["classification"], "SLOW_RESPONSE")


class Contribution(unittest.TestCase):
    def setUp(self):
        self.kit = Kit()

    def test_identical_sources_are_removed_together_and_reported_once(self):
        recs = ensemble(copies=True)
        groups = A.identity_groups(recs)
        self.assertIn(["m1", "m6"], groups)
        out = A.incremental_contribution(self.kit, recs, resamples=120)
        self.assertEqual(len(out), 5)                                         # six names, five independent sources
        self.assertTrue(any(o["sources"] == ["m1", "m6"] for o in out))

    def test_a_weak_standalone_source_that_carries_missing_information_is_not_discarded(self):
        recs = ensemble(n=900, weak_complement=True)
        out = {tuple(o["sources"]): o for o in A.incremental_contribution(self.kit, recs, resamples=200)}
        m5 = out[("m5",)]
        self.assertEqual(m5["label"], "CONTRIBUTES")                          # it beats the base rate alone AND helps the ensemble
        self.assertGreater(m5["mean_brier_reduction"], 0)

    def test_a_redundant_source_is_not_distinguishable_from_no_contribution(self):
        recs = ensemble(n=900)
        labels = {tuple(o["sources"]): o["label"] for o in A.incremental_contribution(self.kit, recs, resamples=200)}
        self.assertIn("NON_CONTRIBUTING_NOT_DISTINGUISHABLE", labels.values())

    def test_a_short_series_gives_insufficient_evidence(self):
        out = A.incremental_contribution(self.kit, ensemble(n=8), resamples=50)
        self.assertEqual({o["label"] for o in out}, {"INSUFFICIENT_EVIDENCE"})


class Independence(unittest.TestCase):
    def test_every_population_is_reported_separately_and_the_selected_figure_is_not_generalised(self):
        out = {p["population"]: p for p in A.independence_by_population(ensemble(n=500))}
        self.assertIn("ALL_OPPORTUNITIES", out)
        self.assertIn("SELECTED_TRADES_ONLY", out)
        self.assertIn("REJECTED_OPPORTUNITIES", out)
        self.assertIn("WEEK_0", out)
        self.assertEqual(out["ALL_OPPORTUNITIES"]["nominal_members"], 6)
        self.assertIn("shared outcome", out["ALL_OPPORTUNITIES"]["naive_note"])
        self.assertLess(out["ALL_OPPORTUNITIES"]["within_outcome_mean_pairwise"], out["ALL_OPPORTUNITIES"]["naive_mean_pairwise"])

    def test_copies_lower_the_effective_member_count(self):
        indep = {p["population"]: p for p in A.independence_by_population(ensemble(n=500))}["ALL_OPPORTUNITIES"]
        dup = {p["population"]: p for p in A.independence_by_population(ensemble(n=500, copies=True))}["ALL_OPPORTUNITIES"]
        self.assertLess(dup["prediction_effective_members"], indep["prediction_effective_members"])

    def test_a_tiny_population_is_insufficient_evidence(self):
        out = A.independence_by_population(ensemble(n=60))
        self.assertTrue(any(p["status"] == "INSUFFICIENT_EVIDENCE" for p in out if "status" in p))


class Selection(unittest.TestCase):
    def test_recorded_selection_that_the_consumer_ignores_is_a_discrepancy_and_common_baselines_are_one_identity(self):
        batches = [dict(family="ML", choice="frequency", baseline_name="frequency", consumed="RAW") for _ in range(40)] + [dict(family="STRUCTURE", choice="direction", baseline_name="direction", consumed="RAW") for _ in range(42)]
        r = A.selection_discrepancy(batches)
        self.assertTrue(r["discrepancy"])
        self.assertTrue(r["common_baseline_identity"])
        self.assertFalse(r["per_family"]["ML"]["selection_is_authoritative"])

    def test_authoritative_selection_is_not_a_discrepancy(self):
        r = A.selection_discrepancy([dict(family="ML", choice="logit", baseline_name="frequency", consumed="SELECTED")] * 10)
        self.assertFalse(r["discrepancy"])
        self.assertTrue(r["per_family"]["ML"]["selection_is_authoritative"])

    def test_an_unknown_consumer_is_unknown_not_authoritative(self):
        r = A.selection_discrepancy([dict(family="ML", choice="frequency", baseline_name="frequency", consumed="UNKNOWN")] * 5)
        self.assertIsNone(r["per_family"]["ML"]["selection_is_authoritative"])


class Plan(unittest.TestCase):
    def test_the_comparison_request_names_seven_configurations_and_selects_no_winner(self):
        q = A.comparison_request("MODEL_SELECTION_DISCREPANCY", "abc")
        self.assertEqual(len(q["configurations"]), 7)
        self.assertEqual(q["incumbent"], "RAW_MEMBERS")
        self.assertFalse(q["selects_winner"])


if __name__ == "__main__":
    unittest.main()
