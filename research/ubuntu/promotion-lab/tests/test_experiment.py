"""The historical experiment contract and the complete failure-to-experiment lifecycle (Checkpoint E rehearsal): isolated, deterministic, no network, no Ubuntu."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evo_harness import EvoLab  # noqa: E402

from promotionlab.evolution import contract as K, experiment as X, store as ST  # noqa: E402
from promotionlab import db as DB  # noqa: E402

NOW = 1_800_000_000_000


def req(**kw):
    base = dict(question="Q-1", failure=7, incumbent=dict(policy="primary@1"), challenger=dict(policy="challenger@1", leverage_range=[1, 3]), assets=("ETH",), first_slot=122142, last_slot=123000,
                features=("HISTORICAL_FORECASTS", "DECISION_TRACES", "CANDLE_OUTCOMES"), params={"min_edge": 0.015})
    base.update(kw)
    return X.make_request(**base)


def executor(effect="NONE", net=None, calls=None):
    def run(r):
        if calls is not None:
            calls.append(r["experiment_id"])
        return dict(experiment_status="COMPLETED", behavioral_effect=effect, eligible_opportunity_count=800, matched_opportunity_count=800, independent_opportunity_count=640,
                    financial_metrics=dict(net_vs_incumbent=net), population_digest="pop-1")
    return run


class Contract(unittest.TestCase):
    def setUp(self):
        self.lab = EvoLab()
        self.db = self.lab.ctl.db

    def tearDown(self):
        self.lab.close()

    def test_a_request_that_reaches_the_sealed_holdout_is_refused_before_anything_runs(self):
        calls = []
        with self.assertRaises(X.ExperimentRefused) as c:
            X.run(self.db, NOW, req(last_slot=123894), executor(calls=calls))
        self.assertIn("sealed holdout", str(c.exception))
        self.assertEqual(calls, [])
        self.assertEqual(self.db.execute("select count(*) from ev_experiment_requests").fetchone()[0], 0)

    def test_a_leverage_above_twenty_is_refused_everywhere_it_can_appear(self):
        for bad in (dict(challenger=dict(policy="c", leverage_range=[1, 21])), dict(params={"max_leverage": 25})):
            with self.assertRaises(X.ExperimentRefused):
                X.run(self.db, NOW, req(**bad), executor())

    def test_future_information_and_unknown_origins_are_refused(self):
        with self.assertRaises(X.ExperimentRefused):
            X.run(self.db, NOW, req(training_cutoff=123001), executor())
        r = req()
        r["origin"] = "SOMEONE_SAID_SO"
        with self.assertRaises(X.ExperimentRefused):
            X.run(self.db, NOW, r, executor())

    def test_a_candle_bounded_experiment_is_labelled_unconfirmable_and_can_authorise_nothing(self):
        out = X.run(self.db, NOW, req(), executor(effect="CHANGED", net=12.0))
        self.assertEqual(out["evidence_class"], "CANDLE_BOUNDED_ESTIMATE")
        self.assertFalse(out["promotion_eligible"])
        self.assertFalse(out["authorises_production"])
        self.assertEqual(out["next_eligible_action"], "REGISTER_PROSPECTIVE_SHADOW_NOT_PROMOTION")      # even a good result only earns a prospective shadow
        self.assertTrue(any("cannot confirm" in x for x in out["limitations"]))
        evil = X.normalise(dict(experiment_status="COMPLETED", promotion_eligible=True, authorises_production=True), dict(evidence_level="CANDLE_BOUNDED_ESTIMATE"))
        self.assertFalse(evil["promotion_eligible"] or evil["authorises_production"])                    # an executor cannot switch either on

    def test_execution_grade_requirements_are_not_satisfied_by_candles_and_the_level_is_not_lowered_silently(self):
        calls = []
        out = X.run(self.db, NOW, req(level="POSITION_SPECIFIC_SIMULATION", features=("DECISION_TRACES", "INTRABAR_MARKS")), executor(calls=calls))
        self.assertEqual(out["experiment_status"], "INCOMPATIBLE_EVIDENCE")
        self.assertEqual(calls, [])
        self.assertIn("INTRABAR_MARKS", out["exclusion_reasons"])
        self.assertEqual(out["next_eligible_action"], "RECORD_MISSING_CAPABILITY")
        self.assertIn("never satisfies", out["assessment"]["protocol_assessment"]["note"])
        self.assertEqual(out["assessment"]["protocol_assessment"]["stored_trade_requirement"], "NOT_EVALUATED_BY_THIS_EXPERIMENT")
        self.assertTrue(self.db.execute("select 1 from ev_memory where kind='EXPERIMENT' and outcome='INCOMPATIBLE_EVIDENCE'").fetchone())

    def test_an_abstention_investigation_is_eligible_as_a_candle_bounded_experiment(self):
        out = X.run(self.db, NOW, req(features=("DECISION_TRACES", "CANDLE_OUTCOMES")), executor(effect="CHANGED", net=-3.0))
        self.assertEqual(out["experiment_status"], "COMPLETED")
        self.assertEqual(out["next_eligible_action"], "TRY_ALTERNATIVE_EXPLANATION")

    def test_the_same_question_is_never_run_or_counted_twice_whatever_it_is_called(self):
        calls = []
        a = X.run(self.db, NOW, req(), executor(calls=calls))
        r2 = req()
        r2["source_question_id"] = "Q-different-name"
        r2["parent_failure_id"] = 99
        b = X.run(self.db, NOW + 5, r2, executor(calls=calls))
        self.assertEqual(len(calls), 1)
        self.assertFalse(b["executed"])
        self.assertEqual(b["duplicate_of"], a_id(self.db))
        self.assertEqual(self.db.execute("select count(*) from ev_experiment_results").fetchone()[0], 1)

    def test_a_crash_between_registration_and_result_is_recovered_by_running_exactly_once(self):
        r = req()
        with DB.tx(self.db):
            X._store(self.db, NOW, r)                                                                       # the process died right here
        calls = []
        out = X.run(self.db, NOW + 10, r, executor(calls=calls))
        again = X.run(self.db, NOW + 20, r, executor(calls=calls))
        self.assertTrue(out["executed"])
        self.assertFalse(again["executed"])
        self.assertEqual(len(calls), 1)

    def test_results_and_requests_are_append_only(self):
        X.run(self.db, NOW, req(), executor())
        for t in ("ev_experiment_requests", "ev_experiment_results"):
            with self.assertRaises(Exception):
                self.db.execute(f"delete from {t}")

    def test_the_request_records_who_originated_it(self):
        X.run(self.db, NOW, req(origin="HUMAN_PROVIDED_HYPOTHESIS"), executor())
        o = self.db.execute("select origin from ev_experiment_requests").fetchone()[0]
        self.assertEqual(o, "HUMAN_PROVIDED_HYPOTHESIS")
        self.assertIn(o, K.ORIGINS)


def a_id(db):
    return db.execute("select experiment_id from ev_experiment_requests").fetchone()[0]


class Lifecycle(unittest.TestCase):
    """Checkpoint E: a weakness is found with no one naming it, a correction fails, the failure shapes the next experiment, the verdict is recorded with lineage, and production is untouched."""

    def test_unknown_weakness_to_recorded_verdict_with_no_manual_candidate(self):
        lab = EvoLab()
        try:
            lab.rejected_proposals()
            lab.calibrated_world(26, settled=False)
            lab.set_mode("OBSERVE_ONLY")
            lab.tick()                                                                              # the failures are recorded and diagnosed from Fusion's own events
            db = lab.ctl.db
            failures = K.failure_memory(db)
            self.assertEqual(len(failures), 12)
            first = failures[0]
            self.assertEqual(first["failure_kind"], "EXECUTED_BUT_CHANGED_NOTHING")                 # 1st correction failed without changing behaviour
            self.assertEqual(first["failure_classification"], "NO_BEHAVIORAL_EFFECT")
            # the failure's recorded binding blocker, not a human, decides what is asked next: a different hypothesis (calibration of the stated probability), not the same threshold again
            req_ = X.make_request(question="Q-from-failure", failure=first["failure_id"], incumbent=dict(policy="primary@1"), challenger=dict(policy="calibrated@1", method="CONFIDENCE_DEPENDENT"),
                                  assets=("ETH",), first_slot=122142, last_slot=123000, features=("HISTORICAL_FORECASTS", "DECISION_TRACES", "CANDLE_OUTCOMES"),
                                  params={"probability_calibration": "confidence_dependent"}, origin="AUTONOMOUS_FAILURE_FOLLOW_UP")
            seen = []
            out1 = X.run(db, 1_800_000_000_000, req_, executor(effect="NONE", calls=seen))
            self.assertEqual(out1["next_eligible_action"], "INVESTIGATE_BINDING_BLOCKER")                # the second attempt also fails; that is recorded
            # that failure informs the next, different experiment (a different alternative explanation, not a repeat)
            req2 = X.make_request(question="Q-from-failure", failure=first["failure_id"], incumbent=dict(policy="primary@1"), challenger=dict(policy="economics@1", method="PAYOFF_ASYMMETRY"),
                                  assets=("ETH",), first_slot=122142, last_slot=123000, features=("HISTORICAL_FORECASTS", "DECISION_TRACES", "CANDLE_OUTCOMES"),
                                  params={"payoff_model": "asymmetric"}, origin="AUTONOMOUS_FAILURE_FOLLOW_UP")
            self.assertNotEqual(req2["experiment_id"], req_["experiment_id"])
            out2 = X.run(db, 1_800_000_000_100, req2, executor(effect="CHANGED", net=-20.0, calls=seen))
            self.assertEqual(out2["next_eligible_action"], "TRY_ALTERNATIVE_EXPLANATION")                 # an independent, defensible verdict: no demonstrated improvement
            self.assertFalse(out2["promotion_eligible"])
            self.assertEqual(len(seen), 2)
            # complete lineage: both experiments name the failure they came from and are classed as autonomous follow-ups
            rows = db.execute("select parent_failure_id,origin from ev_experiment_requests order by created_ms").fetchall()
            self.assertEqual({(r[0], r[1]) for r in rows}, {(first["failure_id"], "AUTONOMOUS_FAILURE_FOLLOW_UP")})
            self.assertEqual(db.execute("select count(*) from ev_memory where kind='EXPERIMENT' and outcome='FAILED'").fetchone()[0], 2)
            # nothing about production changed
            self.assertEqual(db.execute("select count(*) from pm_requests").fetchone()[0], 0)
            self.assertEqual(db.execute("select count(*) from pm_receipts").fetchone()[0], 0)
        finally:
            lab.close()


if __name__ == "__main__":
    unittest.main()
