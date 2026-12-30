"""The seven forecast configurations on a stand-in base provider with recorded candidate sets. Synthetic: mechanics only, never skill."""
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from replaylab import variants as V  # noqa: E402

B = V.B


def bars(n, seed=1):
    rnd, out, px = random.Random(seed), [], 100.0
    for i in range(n):
        o = px
        px = o * (1 + (rnd.random() - 0.5) * 0.02)
        out.append(dict(open_ms=i * B, o=o, c=px))
    return out


class Pit:
    def __init__(self, all_bars, slot):
        self._b = [b for b in all_bars if b["open_ms"] // B <= slot]       # a bar is visible once its slot has been reached (the stand-in does not model the availability delay)

    def candles(self, asset, interval):
        return self._b


class Base:
    """Recorded candidate sets in the real engines' shape: ML candidates incl. the frequency baseline, structure candidates with 'detailed' and a selected model."""

    def __init__(self, skilled=("price",), choice="combined"):
        self.calls, self.skilled, self.choice = 0, set(skilled), choice

    def forecast(self, pit, asset, slot):
        self.calls += 1
        rnd = random.Random(slot * 7 + 1)
        ml = {"frequency": 0.5, "coin": 0.5, "price": 0.3 + 0.4 * rnd.random(), "activity": 0.3 + 0.4 * rnd.random(), "combined": 0.3 + 0.4 * rnd.random()}
        st = {k: dict(candidates={"frequency": 0.5, "direction": 0.52, "coin": 0.5, "simple": 0.55, "detailed": 0.4 + 0.2 * rnd.random()}, selected="direction") for k in V.STRUCTURE}
        p = {m: ml[m] for m in V.ML}
        p.update({k: st[k]["candidates"]["detailed"] for k in V.STRUCTURE})
        return dict(asset=asset, slot=slot, p=p, status="OK", versions={"engine": "stub"}, candidates=dict(ml=dict(candidates=ml, choice=self.choice), structure=st))


class Variants(unittest.TestCase):
    def setUp(self):
        self.bars = bars(400)

    def run_cfg(self, cfg, slots=range(200, 215), shared=None):
        shared = shared or V.Shared(Base())
        v = V.Variant(shared, cfg, min_matured=8)
        return [v.forecast(Pit(self.bars, s), "BTC", s) for s in slots], shared

    def test_raw_members_is_the_incumbent_unchanged(self):
        out, sh = self.run_cfg("RAW_MEMBERS")
        raw = sh.base.forecast(None, "BTC", 200)["p"]
        self.assertEqual(out[0]["p"], raw)

    def test_each_configuration_maps_the_recorded_candidate_sets(self):
        fc = {c: self.run_cfg(c)[0][0] for c in V.CONFIGURATIONS}
        raw = fc["RAW_MEMBERS"]["p"]
        self.assertTrue(all(abs(fc["BASELINES_ONLY"]["p"][m] - 0.5) < 1e-12 for m in V.MEMBERS))
        sel = fc["SELECTED_FORECASTS"]["p"]
        self.assertEqual([sel[m] for m in V.ML], [raw["combined"]] * 3)          # the ML engine's recorded choice, for each of its three members
        self.assertEqual([sel[m] for m in V.STRUCTURE], [0.52] * 3)               # each structure model's recorded 'direction'
        a = fc["SELECTED_ML_DETAILED_STRUCTURE"]["p"]
        self.assertEqual([a[m] for m in V.ML], [raw["combined"]] * 3)
        self.assertEqual([a[m] for m in V.STRUCTURE], [raw[m] for m in V.STRUCTURE])
        b = fc["RAW_ML_SELECTED_STRUCTURE"]["p"]
        self.assertEqual([b[m] for m in V.ML], [raw[m] for m in V.ML])
        self.assertEqual([b[m] for m in V.STRUCTURE], [0.52] * 3)
        self.assertEqual(len({round(v, 12) for v in fc["INCREMENTAL_CONTRIBUTION_WEIGHTED"]["p"].values()}), 1)
        for c in V.CONFIGURATIONS:
            self.assertEqual(fc[c]["versions"]["forecast_configuration"], c)

    def test_a_variant_never_changes_the_shared_record(self):
        out, sh = self.run_cfg("BASELINES_ONLY")
        again = sh.forecast(None, "BTC", 200)
        self.assertNotEqual(again["p"], out[0]["p"])

    def test_the_base_provider_is_asked_once_per_slot_whatever_the_number_of_configurations(self):
        shared = V.Shared(Base())
        for c in V.CONFIGURATIONS:
            self.run_cfg(c, slots=range(200, 206), shared=shared)
        self.assertEqual(shared.base.calls, 6)

    def test_reliability_uses_only_matured_outcomes(self):
        """A forecast at slot s must not change when bars after s (not yet matured) change."""
        alt = [dict(b) for b in self.bars]
        for b in alt:
            if b["open_ms"] // B > 212:
                b["c"] = b["o"] * 3
        v1 = V.Variant(V.Shared(Base()), "RELIABILITY_CONDITIONED", min_matured=8)
        v2 = V.Variant(V.Shared(Base()), "RELIABILITY_CONDITIONED", min_matured=8)
        for s in range(200, 213):
            p1 = v1.forecast(Pit(self.bars, s), "BTC", s)["p"]
            p2 = v2.forecast(Pit(alt, s), "BTC", s)["p"]
            self.assertEqual(p1, p2, f"slot {s} depended on a later bar")

    def test_insufficient_evidence_means_the_baseline_not_the_raw_member(self):
        v = V.Variant(V.Shared(Base()), "RELIABILITY_CONDITIONED", min_matured=10_000)
        p = v.forecast(Pit(self.bars, 210), "BTC", 210)["p"]
        self.assertTrue(all(abs(x - 0.5) < 1e-12 for x in p.values()))

    def test_weights_follow_marginal_contribution_and_equal_without_evidence(self):
        v = V.Variant(V.Shared(Base()), "INCREMENTAL_CONTRIBUTION_WEIGHTED", min_matured=10_000)
        f = v.forecast(Pit(self.bars, 210), "BTC", 210)
        raw = Base().forecast(None, "BTC", 210)["p"]
        self.assertAlmostEqual(f["p"]["price"], sum(raw.values()) / 6)

    def test_missing_candidate_sets_refuse_instead_of_falling_back(self):
        class NoCand(Base):
            def forecast(self, pit, asset, slot):
                f = super().forecast(pit, asset, slot)
                f.pop("candidates")
                return f
        f = V.Variant(V.Shared(NoCand()), "SELECTED_FORECASTS").forecast(Pit(self.bars, 210), "BTC", 210)
        self.assertIsNone(f["p"])
        self.assertEqual(f["status"], "CANDIDATES_UNAVAILABLE")

    def test_unknown_configuration_is_refused(self):
        with self.assertRaises(ValueError):
            V.Variant(V.Shared(Base()), "BEST_OF_ALL")


if __name__ == "__main__":
    unittest.main()
