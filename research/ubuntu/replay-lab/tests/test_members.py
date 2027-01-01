"""The six forecast members reproduced from point-in-time candles with the production Track B engines. The candles are SYNTHETIC test data: these tests establish mechanics
(no look-ahead, determinism, the production refit cadence, incremental == from-scratch rows), never forecast skill."""
import tempfile
import unittest
from pathlib import Path

import synth
from replaylab import access as A
from replaylab import config as C
from replaylab import leakage as L
from replaylab import members as M
from replaylab import sources as S

PROTO, _ = C.load_protocol()
B = synth.B
UBUNTU = Path(__file__).resolve().parents[2]
BARS = 2500
FIRST = synth.EPOCH_4H // B
WARM = FIRST + 2300                  # a year and a quarter of matured rows: past both engines' 1680 + 3 x 168 requirement


class Members(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = {("BTC", "4h"): synth.candles("BTC", "4h", synth.EPOCH_4H, BARS), ("ETH", "4h"): synth.candles("ETH", "4h", synth.EPOCH_4H, BARS, seed=11)}
        cls.home = synth.build_home(hot=cls.rows)
        cls.sources = S.Sources(synth.paths_for(cls.home))
        cls.reused = M.Reused(UBUNTU / "trackb-ml", UBUNTU / "trackb-structure")

    def pit(self, slot, sources=None):
        return A.PointInTime(sources or self.sources, (slot + 1) * B + self.reused.delay, PROTO, "EXP-M")

    def provider(self):
        return M.MemberProvider(self.reused)

    def test_all_six_members_are_produced_with_valid_probabilities_and_versions(self):
        out = self.provider().forecast(self.pit(WARM), "BTC", WARM)
        self.assertEqual(out["status"], "OK", out["detail"])
        self.assertEqual(set(out["p"]), set(M.MEMBERS))
        self.assertTrue(all(0.0 <= v <= 1.0 for v in out["p"].values()))
        self.assertEqual(out["issued_ms"], (WARM + 1) * B + 1_800_000)
        self.assertEqual(out["training_cutoff_ms"], (WARM + 1) * B)
        self.assertEqual(set(out["versions"]), {"ml_engine", "ml_design", "structure"})
        self.assertEqual(len(out["members"]["ml"]["training_digest"]), 64)

    def test_the_forecast_is_deterministic_and_independent_of_the_other_asset(self):
        a = self.provider().forecast(self.pit(WARM), "BTC", WARM)
        p = self.provider()
        p.forecast(self.pit(WARM), "ETH", WARM)
        b = p.forecast(self.pit(WARM), "BTC", WARM)
        self.assertEqual(C.digest(a), C.digest(b))

    def test_future_candles_cannot_change_a_forecast(self):
        def fn(pit):
            out = self.provider().forecast(pit, "BTC", WARM)
            return dict(p=out["p"], status=out["status"], digest=out["members"]["ml"]["training_digest"])
        r = L.poison_test(fn, self.sources, (WARM + 1) * B + self.reused.delay, PROTO, "EXP-M")
        self.assertTrue(r["ok"], r)
        self.assertIsNotNone(r["clean"]["p"])

    def test_a_request_for_a_slot_the_clock_has_not_reached_is_refused_not_guessed(self):
        out = self.provider().forecast(self.pit(WARM), "BTC", WARM + 1)
        self.assertEqual(out["status"], "STALE_OR_MISSING_CANDLE")
        self.assertIsNone(out["p"])

    def test_too_little_history_is_reported_unavailable_with_the_engines_own_reason(self):
        early = FIRST + 500
        out = self.provider().forecast(self.pit(early), "BTC", early)
        self.assertEqual(out["status"], "MEMBERS_UNAVAILABLE")
        self.assertIsNone(out["p"])
        self.assertIn("Insufficient", out["detail"])
        self.assertEqual(out["members"]["ml"]["status"], "UNAVAILABLE")

    def test_incremental_rows_equal_the_production_samples_function(self):
        p = self.provider()
        for slot in (WARM - 5, WARM - 4, WARM - 2, WARM):          # irregular call cadence
            p.forecast(self.pit(slot), "BTC", slot)
        s = p.state["BTC"]
        bars = self.sources.candles.rows("BTC", "4h", None, (WARM) * B)
        d = p._data(list(bars), self.reused.ml_audit.Bar)
        expected = [(i, x, y) for i, x, y in self.reused.ml.samples(d, WARM + 1)]
        self.assertEqual(len(s.ml_rows), len(expected))
        self.assertEqual([r[0] for r in s.ml_rows], [r[0] for r in expected])
        self.assertEqual(C.digest([[i, x, y] for i, x, y in s.ml_rows]), C.digest([[i, x, y] for i, x, y in expected]))

    def test_models_refit_on_the_production_cadence_not_every_slot(self):
        p = self.provider()
        versions = []
        for slot in range(WARM, WARM + 100):
            out = p.forecast(self.pit(slot), "BTC", slot)
            self.assertEqual(out["status"], "OK", out["detail"])
            versions.append(out["members"]["ml"]["version"])
        self.assertEqual(versions[0], 1)
        self.assertLessEqual(max(versions) - min(versions), 100 // 12)       # at most one refit per 12 new rows even when degraded
        refits = [i for i in range(1, len(versions)) if versions[i] != versions[i - 1]]
        for a, b in zip(refits, refits[1:]):
            self.assertGreaterEqual(b - a, 12)

    def test_missing_engine_files_are_reported_instead_of_substituted(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(M.MembersUnavailable):
                M.Reused(d, UBUNTU / "trackb-structure")

    def test_loading_the_engines_leaves_no_generic_module_names_behind(self):
        import sys
        before = {n: sys.modules.get(n) for n in ("audit", "moves", "structure", "engine", "run")}
        M.Reused(UBUNTU / "trackb-ml", UBUNTU / "trackb-structure")
        after = {n: sys.modules.get(n) for n in before}
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
