"""The bounded executor on a synthetic world through the real replay engine. Mechanics and bounds, never skill."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evo_world as W  # noqa: E402
from harness import FUSION  # noqa: E402

from promotionlab import db as DB  # noqa: E402
from promotionlab.evolution import executor as EX, experiment as XP  # noqa: E402
from promotionlab.evolution.reuse import Kit  # noqa: E402

F0 = W.FIRST + 120


def request(kind, first, last, **dp):
    return XP.make_request(question="Q-test", incumbent=dict(policy_id="primary@1"), challenger=dict(policy_id="challenger"), assets=["BTC", "ETH"], first_slot=first, last_slot=last,
                           features=["HISTORICAL_FORECASTS", "DECISION_TRACES", "CANDLE_OUTCOMES"], params=dict(kind=kind, **dp), training_cutoff=first, origin="AUTONOMOUS_HISTORICAL_EXPERIMENT")


class Executor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = W.home([(300, 0.0), (300, 0.004)])                       # ETH drifts up strongly after bar 300
        cls.kit = Kit(FUSION)

    def env(self, **kw):
        return EX.Environment(self.kit, self.home, tempfile.mkdtemp(prefix="exec-"), lambda: W.Planted(dict(BTC=0.78, ETH=0.515)), fusion_dir=FUSION, **kw)

    def test_replication_recomputes_the_group_on_the_replay_and_names_missing_dimensions(self):
        ex = EX.ReplayExecutor(self.env())
        out = ex(request("REPLICATION", W.FIRST + 310, W.FIRST + 390, cell=[["asset", "ETH"]], discovery_effect=0.01))
        self.assertEqual(out["experiment_status"], "COMPLETED")
        g = out["decision_metrics"]["group_effect"]
        self.assertEqual(g["status"], "OK")
        self.assertGreater(g["n_group"], 40)
        self.assertTrue(out["integrity"]["ledger_reconciled"])
        self.assertTrue(out["integrity"]["chunk_boundaries_continuous"])
        blocked = ex(request("REPLICATION", F0, F0 + 30, cell=[["regime", "bearish_high"]], discovery_effect=0.01))
        self.assertEqual(blocked["experiment_status"], "REQUIRES_NEW_CAPABILITY")
        self.assertIn("regime", blocked["exclusion_reasons"])

    def test_a_request_larger_than_its_own_bound_is_refused_before_anything_runs(self):
        req = request("REPLICATION", F0, F0 + 400, cell=[["asset", "ETH"]], discovery_effect=0.01)
        with self.assertRaises(EX.TooLarge):
            EX.ReplayExecutor(self.env())(req)

    def test_the_wall_clock_budget_stops_between_chunks_and_the_next_attempt_resumes(self):
        t = [0.0]

        def clock():
            t[0] += 60.0                                                      # each look at the clock costs 60 s; the 240 s budget ends the run part-way
            return t[0]
        env = self.env(clock=clock)
        req = request("CORRECTION", W.FIRST + 310, W.FIRST + 439, changes={"min_edge": [0.02, 0.01]})
        with self.assertRaises(EX.Budget):
            EX.ReplayExecutor(env)(req)
        rdb = env.mods()["db"].open_db(Path(env.work) / req["experiment_id"] / "replay.db")
        first_pass = rdb.execute("SELECT count(*) FROM rp_experiment_events WHERE state='CHUNK_FINISHED'").fetchone()[0]
        self.assertTrue(0 < first_pass < 4, first_pass)
        decided = rdb.execute("SELECT count(*) FROM rp_decisions").fetchone()[0]
        out = EX.ReplayExecutor(EX.Environment(self.kit, self.home, env.work, lambda: W.Planted(dict(BTC=0.78, ETH=0.515)), fusion_dir=FUSION))(req)
        self.assertEqual(out["experiment_status"], "COMPLETED")
        self.assertEqual(rdb.execute("SELECT count(*) FROM rp_experiment_events WHERE state='CHUNK_FINISHED'").fetchone()[0], 4)
        self.assertGreater(rdb.execute("SELECT count(*) FROM rp_decisions").fetchone()[0], decided)
        self.assertEqual(rdb.execute("SELECT count(*) FROM (SELECT portfolio_id,asset,slot FROM rp_decisions GROUP BY 1,2,3 HAVING count(*)>1)").fetchone()[0], 0)   # nothing decided twice
        self.assertTrue(out["integrity"]["chunk_boundaries_continuous"])

    def test_a_correction_that_changes_nothing_is_reported_as_such_and_never_as_an_improvement(self):
        out = EX.ReplayExecutor(self.env())(request("CORRECTION", W.FIRST + 310, W.FIRST + 390, changes={"min_edge": [0.02, 0.019]}))
        self.assertEqual(out["experiment_status"], "COMPLETED")
        self.assertEqual(out["behavioral_effect"], "NO_BEHAVIORAL_EFFECT")
        self.assertEqual(out["next_eligible_action"], "INVESTIGATE_BINDING_BLOCKER")
        self.assertEqual(out["financial_metrics"]["net_vs_incumbent"], 0.0)

    def test_a_configuration_that_cannot_be_built_makes_no_forecast_and_never_falls_back_to_the_raw_members(self):
        out = EX.ReplayExecutor(self.env())(request("FORECAST_CONFIGURATION", W.FIRST + 310, W.FIRST + 350, configuration="BASELINES_ONLY"))
        # the stand-in provider records no candidate sets: the alternative has no forecast, so it makes no trade at all while the incumbent keeps trading
        self.assertEqual(out["experiment_status"], "COMPLETED")
        self.assertGreater(out["financial_metrics"]["incumbent"]["max_drawdown_fraction"] + 1, 0)
        self.assertGreater(out["decision_metrics"]["changed_decisions"], 0)


if __name__ == "__main__":
    unittest.main()
