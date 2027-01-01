"""The whole autonomous cycle through the scheduled entry points, in an isolated synthetic world.

  Decision Evaluation's own scheduled entry (`engine.py --mode learn`, run as its own process, as its timer does) discovers a weakness nobody named and publishes the research question;
  the controller's normal `tick` then, with nothing else launched by anyone, replicates it on a window the discovery never saw, generates a bounded correction from the incumbent's own recorded
  decisions, executes it through the real replay engine and the real Fusion pipeline, recognises a failure, generates a materially different alternative, retests it, and records a conclusion.
SYNTHETIC world: the planted structure was written by us, so this shows the machinery works end to end, never that JEV can find real edge."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evo_world as W  # noqa: E402
from harness import FUSION, Lab, UBUNTU  # noqa: E402

from promotionlab import db as DB  # noqa: E402
from promotionlab.evolution import autonomy as AU, executor as EX, experiment as XP, store as ST  # noqa: E402
from promotionlab.evolution.reuse import Kit  # noqa: E402

F = W.FIRST
BOUNDS = dict(source_start=F + 80, discovery_start=F + 700, discovery_stop_exclusive=F + 900, sealed_holdout_start=F + 920)
LIMITS = dict(boundaries=BOUNDS, evaluation_slots=500, executor=dict(max_seconds=900))


def btc_p(slot):
    """BTC's forecast wanders around the threshold of acting, so the hurdle decides many decisions; ETH is firmly above it."""
    return 0.60 + 0.02 * (((slot * 37) % 7) - 3) / 3



def decision_evaluation(home, seed=3):
    """The scheduled Decision Evaluation `learn` tick, in its own process."""
    root = Path(home) / "decision-evaluation"
    r = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve().parent / "de_publish.py"), str(UBUNTU / "decision-evaluation"), str(home), str(root), str(seed)],
                       capture_output=True, text=True, timeout=900)
    assert r.returncode == 0, r.stderr[-1500:]
    return root


class Cycle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kit = Kit(FUSION)

    def build(self, btc_in_evaluation_window_trends, configurations=()):
        """Returns (lab, replay environment). ETH trends up throughout; BTC's drift in the evaluation window is arranged so the hurdle correction helps (True) or hurts (False)."""
        btc = [(180, 0.0), (520, 0.01 if btc_in_evaluation_window_trends else -0.01), (600, 0.0)]
        replay_home = W.home([(1300, 0.006)], btc_segments=btc, vol=0.02)
        env = EX.Environment(self.kit, replay_home, tempfile.mkdtemp(prefix="cycle-"), lambda: W.PlantedCandidates(dict(BTC=btc_p, ETH=0.75)), fusion_dir=FUSION)
        lab = Lab()
        self.addCleanup(lab.close)
        decision_evaluation(lab.home)
        limits = dict(LIMITS, configurations=configurations)
        lab.ctl.autonomy_options = dict(env=env, kit=self.kit, limits=limits)
        AU.set_enabled(lab.ctl, True, "test", "synthetic cycle")
        return lab, env

    def requests(self, lab, qid=None):
        return [json.loads(r["request"]) | dict(_result=(json.loads(r["response"]) if r["response"] else None)) for r in lab.ctl.db.execute(
            "SELECT q.request,(SELECT response FROM ev_experiment_results x WHERE x.experiment_id=q.experiment_id ORDER BY result_id DESC LIMIT 1) response FROM ev_experiment_requests q "
            "WHERE (? IS NULL OR q.source_question_id=?) ORDER BY created_ms,experiment_id", (qid, qid))]

    def btc(self, lab):
        """The question about the BTC group (Decision Evaluation published every discovery it made; this is the one the planted weakness produced)."""
        return next(q for q in AU.published_questions(lab.ctl.paths)[0] if q["cell"] == [["asset", "BTC"]])

    def drive(self, lab, ticks=12):
        out = []
        for _ in range(ticks):
            out.append(lab.tick(1000)["evolution"].get("autonomy"))
            if all(AU.closed(lab.ctl.db, q["question_id"]) for q in AU.published_questions(lab.ctl.paths)[0]):
                break
        return out

    # ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
    def test_discovery_to_executed_experiment_with_no_human_launching_anything(self):
        lab, env = self.build(btc_in_evaluation_window_trends=False)
        q = self.btc(lab)                                                                      # discovered by Decision Evaluation's own learn tick; nobody named it
        self.assertLess(q["effect"], 0)
        self.drive(lab)
        reqs = self.requests(lab, q["question_id"])
        self.assertEqual(reqs[0]["decision_parameters"]["kind"], "REPLICATION")
        self.assertTrue(reqs[0]["_result"]["decision_metrics"]["replicates"])
        self.assertEqual(reqs[0]["origin"], "AUTONOMOUS_HISTORICAL_EXPERIMENT")
        self.assertEqual(reqs[1]["decision_parameters"]["kind"], "CORRECTION")
        self.assertEqual(reqs[1]["decision_parameters"]["parent"], reqs[0]["experiment_id"])
        self.assertTrue(set(reqs[1]["decision_parameters"]["changes"]) == {"hurdle_usd"})   # found by Fusion's own decision-path analysis of the recorded decisions, not named by anyone

    def test_a_supported_correction_is_retained_only_as_a_hypothesis_and_nothing_is_promoted(self):
        lab, env = self.build(btc_in_evaluation_window_trends=True)
        self.drive(lab)
        qid = self.btc(lab)["question_id"]
        self.assertEqual(AU.closed(lab.ctl.db, qid), "RETAINED")
        for r in self.requests(lab):
            self.assertFalse(r["_result"]["promotion_eligible"])
            self.assertFalse(r["_result"]["authorises_production"])
            self.assertEqual(r["_result"]["evidence_class"] or "CANDLE_BOUNDED_ESTIMATE", "CANDLE_BOUNDED_ESTIMATE")
            m = r["_result"]["decision_metrics"] if r["_result"]["decision_metrics"] else {}
            integ = r["_result"].get("integrity") or m.get("integrity") or {}
            if integ:                                                                           # portfolio continuity and capital conservation, checked per result
                self.assertTrue(integ["ledger_reconciled"], integ)
                self.assertTrue(integ["chunk_boundaries_continuous"], integ)
        self.assertEqual(lab.requests(), [])                                                  # no promotion request was written
        self.assertEqual(lab.ctl.mode(), "OBSERVE_ONLY")

    def test_a_failed_correction_is_recognised_and_a_materially_different_alternative_is_retested(self):
        lab, env = self.build(btc_in_evaluation_window_trends=False, configurations=("BASELINES_ONLY", "SELECTED_FORECASTS"))
        self.drive(lab, ticks=16)
        qid = self.btc(lab)["question_id"]
        reqs = self.requests(lab, qid)
        kinds = [r["decision_parameters"]["kind"] for r in reqs]
        self.assertEqual(kinds[:2], ["REPLICATION", "CORRECTION"])
        first = reqs[1]
        self.assertNotEqual(first["_result"]["next_eligible_action"], "REGISTER_PROSPECTIVE_SHADOW_NOT_PROMOTION")      # in this world the correction removed trades that paid: the correction failed
        self.assertLess(first["_result"]["financial_metrics"]["net_vs_incumbent"], 0)
        self.assertTrue(ST.recall(lab.ctl.db, "MATERIAL", ST.material_key(first["decision_parameters"]["changes"])))   # the failure is remembered
        later = [r for r in reqs[2:] if r["decision_parameters"]["kind"] == "FORECAST_CONFIGURATION"]
        self.assertTrue(later, kinds)                                                         # a different mechanism, not a larger step of the same one
        self.assertEqual(later[0]["decision_parameters"]["parent"], first["experiment_id"])
        self.assertEqual(later[0]["origin"], "AUTONOMOUS_FAILURE_FOLLOW_UP")
        self.assertIsNotNone(later[0]["_result"])
        self.assertIsNotNone(AU.closed(lab.ctl.db, qid))

    def test_an_association_that_does_not_replicate_is_closed_and_costs_one_experiment(self):
        replay_home = W.home([(1300, 0.0)], vol=0.02)                                           # neither asset trends: following the forecast pays the same for both
        env = EX.Environment(self.kit, replay_home, tempfile.mkdtemp(prefix="cycle-"), lambda: W.PlantedCandidates(dict(BTC=btc_p, ETH=0.75)), fusion_dir=FUSION)
        lab = Lab()
        self.addCleanup(lab.close)
        decision_evaluation(lab.home)
        lab.ctl.autonomy_options = dict(env=env, kit=self.kit, limits=LIMITS)
        AU.set_enabled(lab.ctl, True, "test", "synthetic")
        self.drive(lab)
        qid = self.btc(lab)["question_id"]
        self.assertEqual([r["decision_parameters"]["kind"] for r in self.requests(lab, qid)], ["REPLICATION"])
        self.assertEqual(AU.closed(lab.ctl.db, qid), "NOT_REPLICATED")

    def test_a_crashed_attempt_is_recovered_on_a_later_tick_and_retries_are_bounded(self):
        class Crashing(EX.Environment):
            def open(self, *a, **k):
                raise RuntimeError("simulated crash")
        lab, env = self.build(btc_in_evaluation_window_trends=False)
        good = lab.ctl.autonomy_options["env"]
        lab.ctl.autonomy_options["env"] = Crashing(self.kit, good.home, tempfile.mkdtemp(prefix="cycle-"), good.factory, fusion_dir=FUSION)
        a = lab.tick(1000)["evolution"]["autonomy"]
        self.assertGreaterEqual(a["failed_attempts"], 1)
        pend = XP.pending(lab.ctl.db)
        self.assertTrue(pend)                                                                  # registered, unanswered: what a crash leaves behind
        lab.ctl.autonomy_options["env"] = good                                                 # the process restarts healthy
        b = lab.tick(1000)["evolution"]["autonomy"]
        self.assertGreaterEqual(b["recovered"], 1)
        first = self.requests(lab)[0]
        self.assertIsNotNone(first["_result"])
        self.assertEqual(sum(1 for r in self.requests(lab) if r["experiment_id"] == first["experiment_id"]), 1)   # recovered, not duplicated

    def test_a_request_that_always_fails_stops_after_the_attempt_bound(self):
        class Crashing(EX.Environment):
            def open(self, *a, **k):
                raise RuntimeError("simulated crash")
        lab, env = self.build(btc_in_evaluation_window_trends=False)
        lab.ctl.autonomy_options["env"] = Crashing(self.kit, env.home, tempfile.mkdtemp(prefix="cycle-"), env.factory, fusion_dir=FUSION)
        for _ in range(6):
            lab.tick(1000)
        first = self.requests(lab)[0]
        self.assertIsNotNone(first["_result"])                                                 # the failure itself became the result
        self.assertEqual(first["_result"]["experiment_status"], "EXECUTION_FAILED")
        self.assertEqual(AU.attempts(lab.ctl.db, first["experiment_id"]), AU.LIMITS["max_attempts"])
        self.assertFalse(first["_result"]["promotion_eligible"])

    def test_off_until_a_human_switches_it_on(self):
        lab = Lab()
        self.addCleanup(lab.close)
        decision_evaluation(lab.home)
        out = lab.tick(1000)["evolution"]["autonomy"]
        self.assertEqual(out, dict(enabled=False))
        self.assertEqual(lab.ctl.db.execute("SELECT count(*) FROM ev_experiment_requests").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
