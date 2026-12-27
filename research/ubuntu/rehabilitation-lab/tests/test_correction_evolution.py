"""Failure-driven correction: deduplication vs reconsideration, regime context, failure memory, follow-ups, pauses.

The fixtures reproduce the audited production failures (six rejected corrections of two ML models) with sanitized synthetic
equivalents; the original outcomes are never rewritten."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import synth  # noqa: E402
import configuration as C  # noqa: E402
import database as D  # noqa: E402
from candidates import generator  # noqa: E402
from candidates.library import validate  # noqa: E402
from configuration import DAY, B, LAG  # noqa: E402
from engine import Engine  # noqa: E402
from evolution import context as ctxmod, failure as F, followup as FU, registry as R  # noqa: E402
from knowledge import memory  # noqa: E402
from stats import digest  # noqa: E402

PROTO, _ = C.load_protocol(None)
POLICY = json.loads((Path(__file__).resolve().parents[1] / "protocols" / "correction_policy_v1.json").read_text(encoding="utf-8"))
HASH = lambda spec: generator.config_hash(validate(spec))

# the six audited failures: (model, strategy params, weakness, selection gain, coverage)
PRODUCTION = [
    ("ml-direction-btc:combined_adjusted", dict(strategy="probability_shrinkage", params={}), "OVERCONFIDENCE", -0.002137, 1.0),
    ("ml-direction-btc:combined_adjusted", dict(strategy="platt_calibration", params={}), "OVERCONFIDENCE", -0.009047, 1.0),
    ("ml-direction-btc:combined_adjusted", dict(strategy="ridge_regularization", params={"lam": 10.0}), "OVERCONFIDENCE", 0.000031, 1.0),
    ("ml-direction-eth:price", dict(strategy="probability_shrinkage", params={}), "BEARISH_TREND_OVERCONFIDENCE", -0.001695, 1.0),
    ("ml-direction-eth:price", dict(strategy="regime_abstention", params={"dimension": "trend", "values": ["BEARISH_TREND"]}), "BEARISH_TREND_OVERCONFIDENCE", -0.000318, 0.9),
    ("ml-direction-eth:price", dict(strategy="confidence_abstention", params={"min_coverage": 0.8}), "BEARISH_TREND_OVERCONFIDENCE", -0.000053, 0.71),
]


def summary(gain, coverage=1.0, n=150, regimes=None):
    return dict(n=n, gain=gain, interval=[gain - 0.004, gain + 0.004], coverage=coverage, changed=n, brier_parent=.25, brier_candidate=.25 - gain,
                logloss_gain=gain, bias_parent=.01, bias_candidate=.01, first_slot=1000, last_slot=1149, regimes=regimes or {}, financial=dict(available=False))


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.db = D.open_engine_db(Path(self.t.name) / "r.db")
        self.db.execute("PRAGMA foreign_keys=OFF")
        self.addCleanup(self.db.close)

    def candidate(self, cid, model, spec, weakness, verdict, parent_version=1, created=1000, family="ml_direction", asset="BTC", cycle="C1"):
        spec = validate(spec)
        self.db.execute("INSERT OR IGNORE INTO models(model_id,family,asset,source,key,created_ms) VALUES(?,?,?,?,?,?)", (model, family, asset, "ml", model, created)) \
            if self._has_models_cols() else None
        self.db.execute("INSERT INTO candidates(candidate_id,cycle_id,hypothesis_id,model_id,parent_version,strategy,config,config_hash,training_cutoff_ms,"
                        "data_dependencies,software,seed,family_size,status,verdict,verdict_reason,created_ms,provenance) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (cid, cycle, "H-" + cid, model, parent_version, spec["strategy"], C.dump(spec), HASH(spec), created, "{}", "t", "s", 3,
                         "REJECTED", verdict, "r", created, "AUTONOMOUS"))
        return spec

    def _has_models_cols(self):
        return False

    def record(self, cid, model, spec, weakness, outcome, *, now=1000, labeled_total=900, asset="BTC", context=None, n=150, parent_version=1):
        spec = self.candidate(cid, model, spec, weakness, outcome, parent_version=parent_version, created=now, asset=asset)
        ctx = context if context is not None else ctxmod.from_diagnosis(dict(code=weakness, affected_regime=None, measured={}, diagnosis_id="D"), None)
        memory.record(self.db, now, candidate_id=cid, model_id=model, family="ml_direction", asset=asset, weakness=weakness, intervention=spec["strategy"],
                      regime=None, outcome=outcome, evidence_n=n, numbers=dict(gain=-.002, interval=(-.01, .006), n=n),
                      config_hash=HASH(spec), labeled_total=labeled_total, context=ctx)
        return spec

    def consult(self, spec, *, now=2000, labeled_total=900, asset="BTC", context=None, parent_version=1, model="m"):
        spec = validate(spec)
        ctx = context if context is not None else ctxmod.from_diagnosis(dict(code="OVERCONFIDENCE", affected_regime=None, measured={}, diagnosis_id="D"), None)
        return memory.consult(self.db, now, "ml_direction", asset, "OVERCONFIDENCE", spec["strategy"], None, 0, config_hash=HASH(spec),
                              labeled_total=labeled_total, context=ctx, model_id=model, parent_version=parent_version)


RIDGE = dict(strategy="ridge_regularization", params={"lam": 10.0})


class DeduplicationAndReconsideration(Base):
    def test_identical_evidence_stays_deduplicated(self):
        self.record("c1", "m", RIDGE, "OVERCONFIDENCE", C.V_HIST_FAILED)
        self.assertFalse(self.consult(RIDGE, labeled_total=930)["allowed"])

    def test_meaningful_new_evidence_allows_recorded_reconsideration(self):
        self.record("c1", "m", RIDGE, "OVERCONFIDENCE", C.V_HIST_FAILED, labeled_total=900)
        c = self.consult(RIDGE, labeled_total=1400)
        self.assertTrue(c["allowed"])
        self.assertIn("evidence grew from 900 to 1400", c["reconsidered"])

    def test_growth_needs_both_the_ratio_and_the_absolute_increase(self):
        self.record("c1", "m", RIDGE, "OVERCONFIDENCE", C.V_HIST_FAILED, labeled_total=100)
        self.assertFalse(self.consult(RIDGE, labeled_total=180)["allowed"])      # x1.8 but only 80 new labels
        self.assertTrue(self.consult(RIDGE, labeled_total=240)["allowed"])       # x2.4 and 140 new labels

    def test_a_new_timestamp_alone_never_creates_an_experiment(self):
        self.record("c1", "m", RIDGE, "OVERCONFIDENCE", C.V_HIST_FAILED, now=1000)
        for hours in (1, 24, 24 * 30):
            self.assertFalse(self.consult(RIDGE, now=1000 + hours * 3_600_000)["allowed"])
        a = R.register(self.db, 1, candidate_id="x1", model_id="m", parent_version=1, config_hash="h", weakness_code="W", strategy="s", regime_key="K",
                       labeled_total=10, last_slot=5, training_cutoff_ms=111, origin="CATALOGUE", epoch=0)
        b = R.register(self.db, 99, candidate_id="x2", model_id="m", parent_version=1, config_hash="h", weakness_code="W", strategy="s", regime_key="K",
                       labeled_total=10, last_slot=5, training_cutoff_ms=999999, origin="CATALOGUE", epoch=0)
        self.assertEqual(a, b)
        self.assertEqual(self.db.execute("SELECT count(*) FROM experiment_registry").fetchone()[0], 1)

    def test_elapsed_time_is_a_recorded_reason_only_after_ninety_days(self):
        self.record("c1", "m", RIDGE, "OVERCONFIDENCE", C.V_HIST_FAILED, now=1000)
        self.assertTrue(self.consult(RIDGE, now=1000 + 91 * DAY)["allowed"])

    def test_changed_parent_model_version_is_handled(self):
        self.record("c1", "m", RIDGE, "OVERCONFIDENCE", C.V_HIST_FAILED, parent_version=1)
        c = self.consult(RIDGE, parent_version=2)
        self.assertTrue(c["allowed"])
        self.assertIn("retrained", c["reconsidered"])

    def test_changed_market_context_in_one_vocabulary_is_evaluated(self):
        bear = ctxmod.from_diagnosis(dict(code="X", affected_regime="BEARISH_TREND", measured=dict(dimension="trend"), diagnosis_id="D1"), None)
        bull = ctxmod.from_diagnosis(dict(code="X", affected_regime="BULLISH_TREND", measured=dict(dimension="trend"), diagnosis_id="D2"), None)
        self.record("c1", "m", RIDGE, "OVERCONFIDENCE", C.V_HIST_FAILED, context=bear)
        self.assertFalse(self.consult(RIDGE, context=bear)["allowed"])
        c = self.consult(RIDGE, context=bull)
        self.assertTrue(c["allowed"])
        self.assertIn("different market condition", c["reconsidered"])

    def test_a_different_asset_is_a_reason_to_retest(self):
        self.record("c1", "m", RIDGE, "OVERCONFIDENCE", C.V_HIST_FAILED, asset="BTC")
        self.assertTrue(self.consult(RIDGE, asset="ETH")["allowed"])

    def test_a_different_configuration_is_a_different_experiment(self):
        self.record("c1", "m", RIDGE, "OVERCONFIDENCE", C.V_HIST_FAILED)
        other = dict(strategy="ridge_regularization", params={"lam": 30.0})
        self.assertTrue(self.consult(other)["allowed"])

    def test_legacy_record_without_total_evidence_cannot_claim_growth(self):
        """The production records stored the selection slice, not the total. Growth must not be assumed from that mismatch."""
        spec = self.candidate("c1", "m", RIDGE, "OVERCONFIDENCE", C.V_HIST_FAILED)
        memory.record(self.db, 1000, candidate_id="c1", model_id="m", family="ml_direction", asset="BTC", weakness="OVERCONFIDENCE", intervention="ridge_regularization",
                      regime=None, outcome=C.V_HIST_FAILED, evidence_n=150, numbers={})
        c = self.consult(RIDGE, labeled_total=1500)
        self.assertFalse(c["allowed"])
        self.assertTrue(any("cannot be established" in n for n in c["notes"]))
        self.assertTrue(self.consult(RIDGE, labeled_total=1500, now=1000 + 91 * DAY)["allowed"])

    def test_identical_active_configuration_is_blocked_but_a_failed_one_is_left_to_memory(self):
        class S:  # minimal evidence stream for the generator
            family, asset, refit_supported, model_id, version, opps = "ml_direction", "BTC", False, "m", 1, []
            labeled = list(range(900))
        diag = dict(diagnosis_id="D1", code="OVERCONFIDENCE", evidence_status="SUPPORTED", affected_regime=None, measured={},
                    interventions=["probability_shrinkage"], sample_size=900)
        h = HASH(dict(strategy="probability_shrinkage", params={}))
        chosen, note, blocked = generator.plan(self.db, S, [diag], PROTO, 5000, 5000, 0, set(), active_hashes={h}, labeled_total=900)
        self.assertEqual(chosen, [])
        self.assertEqual(blocked[0]["kind"], "DUPLICATE_ACTIVE")
        self.record("c1", "m", dict(strategy="probability_shrinkage", params={}), "OVERCONFIDENCE", C.V_HIST_FAILED, labeled_total=900)
        chosen, note, blocked = generator.plan(self.db, S, [diag], PROTO, 5000, 5000, 0, {h}, active_hashes=set(), labeled_total=930)
        self.assertEqual(chosen, [])
        self.assertTrue(note.startswith("no new information"))
        S.labeled = list(range(1500))
        chosen, note, blocked = generator.plan(self.db, S, [diag], PROTO, 5000, 5000, 0, {h}, active_hashes=set(), labeled_total=1500)
        self.assertEqual(len(chosen), 1)
        self.assertIn("evidence grew", chosen[0]["memory"]["reconsidered"])


class RegimeContext(unittest.TestCase):
    def test_missing_regime_stays_unknown_and_is_never_a_change(self):
        unknown = ctxmod.from_diagnosis(dict(code="X", affected_regime="UNKNOWN", measured=dict(dimension="trend"), diagnosis_id="D"), None)
        known = ctxmod.from_diagnosis(dict(code="X", affected_regime="BEARISH_TREND", measured=dict(dimension="trend"), diagnosis_id="D2"), None)
        self.assertEqual(ctxmod.key(unknown), "UNKNOWN")
        self.assertEqual(ctxmod.compare(unknown, known)["status"], ctxmod.NOT_COMPARABLE)
        self.assertEqual(ctxmod.compare(known, unknown)["status"], ctxmod.NOT_COMPARABLE)

    def test_vocabularies_are_never_mapped_onto_each_other(self):
        local = ctxmod.from_diagnosis(dict(code="X", affected_regime="BEARISH_TREND", measured=dict(dimension="trend"), diagnosis_id="D"), None)
        mri = ctxmod.from_diagnosis(dict(code="X", affected_regime="BEAR", measured=dict(dimension="mri_regime"), diagnosis_id="D2"), None)
        self.assertEqual((local["vocabulary"], mri["vocabulary"]), (ctxmod.LOCAL, ctxmod.MRI))
        self.assertEqual(ctxmod.compare(local, mri)["status"], ctxmod.NOT_COMPARABLE)

    def test_original_condition_is_preserved_and_mri_label_is_only_a_creation_time_annotation(self):
        c = ctxmod.from_diagnosis(dict(code="BEARISH_TREND_OVERCONFIDENCE", affected_regime="BEARISH_TREND", measured=dict(dimension="trend"), diagnosis_id="D9"),
                                  None, mri_at_creation=dict(mri_regime="BEAR"))
        self.assertEqual(c["original_condition"], dict(dimension="trend", value="BEARISH_TREND", code="BEARISH_TREND_OVERCONFIDENCE", diagnosis_id="D9"))
        self.assertEqual(c["mri_at_creation"]["vocabulary"], ctxmod.MRI)
        self.assertEqual(ctxmod.key(c), "rehab-local-v1|trend:BEARISH_TREND")      # the identity is never derived from the MRI annotation

    def test_market_wide_diagnosis_is_not_an_unknown_regime(self):
        mw = ctxmod.from_diagnosis(dict(code="OVERCONFIDENCE", affected_regime=None, measured={}, diagnosis_id="D"), None)
        self.assertEqual(ctxmod.key(mw), ctxmod.MARKET_WIDE)
        self.assertEqual(ctxmod.compare(mw, mw)["status"], ctxmod.SAME)

    def test_memory_context_is_written_once_and_never_overwritten(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        db = D.open_engine_db(Path(t.name) / "r.db")
        self.addCleanup(db.close)
        bear = ctxmod.from_diagnosis(dict(code="X", affected_regime="BEARISH_TREND", measured=dict(dimension="trend"), diagnosis_id="D"), None)
        other = ctxmod.from_diagnosis(dict(code="X", affected_regime="LOW_VOL", measured=dict(dimension="volatility"), diagnosis_id="D"), None)
        for outcome, ctx in ((C.V_SHADOW, bear), (C.V_REJECTED, other)):
            memory.record(db, 1, candidate_id="c", model_id="m", family="f", asset="ETH", weakness="W", intervention="probability_shrinkage", regime=None,
                          outcome=outcome, evidence_n=1, numbers={}, config_hash="h", labeled_total=500, context=ctx)
        row = db.execute("SELECT regime_context FROM memory_context").fetchone()[0]
        self.assertEqual(ctxmod.loads(row)["regime_at_decision"], "BEARISH_TREND")
        with self.assertRaises(Exception):
            db.execute("UPDATE memory_context SET labeled_total=1")


class FailureClassificationAndPauses(Base):
    def test_only_scientific_failures_count_toward_the_repeated_failure_pause(self):
        for outcome in ("NO_ALLOWED_INTERVENTION", "NO_NEW_INFORMATION", "NO_SUPPORTED_DIAGNOSIS", "INTEGRITY_FAILURE", "INSUFFICIENT_EVIDENCE", C.V_SUCCESS):
            self.assertFalse(F.counts_toward_pause(outcome, POLICY), outcome)
        for outcome in (C.V_HIST_FAILED, C.V_WF_FAILED, C.V_REJECTED, C.V_NO_IMPROVEMENT, C.V_DEGRADED):
            self.assertTrue(F.counts_toward_pause(outcome, POLICY), outcome)
        self.assertEqual(F.classify_outcome("INTEGRITY_FAILURE"), F.DATA_QUALITY)

    def test_a_pause_documents_its_reason_and_a_measurable_condition(self):
        R.open_pause(self.db, 1000, "m", 1, F.NO_ALLOWED, "every approved intervention for OVERCONFIDENCE has been tried", 900)
        p = R.active_pause(self.db, "m", 1, 950, 2000)
        self.assertEqual(p["observations_still_needed"], 1350 - 950)
        self.assertEqual(p["condition"]["labeled_total_at_least"], 1350)
        self.assertIsNone(R.active_pause(self.db, "m", 1, 1350, 2000))                     # measurable condition met
        self.assertIsNone(R.active_pause(self.db, "m", 1, 950, 1000 + 91 * DAY))           # or 90 days
        self.assertIsNone(R.active_pause(self.db, "m", 2, 950, 2000))                      # a different parent version is not paused
        with self.assertRaises(Exception):
            self.db.execute("DELETE FROM research_pauses")

    def test_a_scientific_failure_with_no_recorded_measurement_is_not_a_scientific_conclusion(self):
        spec = self.candidate("c1", "m", RIDGE, "OVERCONFIDENCE", C.V_HIST_FAILED)
        a = F.analyze(self.db, 5, candidate=self.db.execute("SELECT * FROM candidates").fetchone(), verdict=C.V_HIST_FAILED, stage="HISTORICAL_BACKTEST",
                      reason="x", hypothesis=None, proto=PROTO, policy=POLICY, labeled_total=900, context={}, refit_supported=True)
        self.assertEqual(a["failure_class"], F.INSUFFICIENT)


class ProductionRetrospective(Base):
    """The six audited corrections, replayed through the upgraded analysis. Their recorded outcomes are not rewritten."""

    def analyze(self, cid, model, spec, gain, coverage, regimes=None, holdout=None, reasons=None):
        self.candidate(cid, model, spec, "OVERCONFIDENCE", C.V_HIST_FAILED)
        sel = summary(gain, coverage, regimes=regimes)
        res = dict(status="COMPLETED", passed=False, reasons=reasons or [f"selection-period paired Brier gain {gain:+.5f} is below 0.0005"],
                   periods=dict(development=sel, selection=sel), holdout=holdout or dict(available=False, reason="exposed"))
        self.db.execute("INSERT INTO historical_backtests VALUES(?,?,?,?,?,?,?)", (cid, "screen", 150, json.dumps(res), 0, PROTO["version"], 1))
        return F.analyze(self.db, 9, candidate=self.db.execute("SELECT * FROM candidates WHERE candidate_id=?", (cid,)).fetchone(), verdict=C.V_HIST_FAILED,
                         stage="HISTORICAL_BACKTEST", reason="; ".join(res["reasons"]), hypothesis=dict(hypothesis_id="H-" + cid, weakness="OVERCONFIDENCE", modification=spec),
                         proto=PROTO, policy=POLICY, labeled_total=900, context=ctxmod.from_diagnosis(dict(code="X", affected_regime=None, measured={}, diagnosis_id="D"), None),
                         refit_supported=True)

    def test_all_six_failures_are_classified_scientific_with_structured_evidence(self):
        for i, (model, spec, weak, gain, cov) in enumerate(PRODUCTION):
            a = self.analyze(f"p{i}", model, spec, gain, cov)
            d = a["detail"]
            self.assertEqual(a["failure_class"], F.SCIENTIFIC, (model, spec))
            self.assertEqual(d["evidence_kind"], "HISTORICAL_SCREEN")
            self.assertTrue(d["historical_is_not_confirmation"])
            self.assertEqual(d["independent_evidence_count"], 0)
            self.assertAlmostEqual(d["actual_improvement"], gain)
            self.assertEqual(d["expected_improvement"], 0.0005)
            self.assertIn("labeled_total_at_least", d["reconsideration"])
            self.assertTrue(a["recommended"])

    def test_btc_ridge_effect_is_economically_insignificant_so_research_stops_with_a_reason(self):
        a = self.analyze("p2", *PRODUCTION[2][:2], PRODUCTION[2][3], 1.0)
        self.assertEqual([r["kind"] for r in a["recommended"]], [FU.STOP])
        self.assertIn("economically insignificant", a["recommended"][0]["why"])

    def test_deteriorating_shrinkage_triggers_diagnosis_review_not_the_opposite_change(self):
        a = self.analyze("p0", *PRODUCTION[0][:2], PRODUCTION[0][3], 1.0)
        kinds = [(r["kind"], r.get("topic")) for r in a["recommended"]]
        self.assertIn((FU.INVESTIGATION, "DIAGNOSIS_REVIEW"), kinds)
        self.assertFalse([r for r in a["recommended"] if r["kind"] == FU.CANDIDATE], "no candidate without evidence that a conditional effect exists")
        self.assertIn("DIAGNOSIS_MISSPECIFIED", [x["code"] for x in a["detail"]["alternative_explanations"]])

    def test_regime_heterogeneity_justifies_a_conditional_calibration_follow_up(self):
        regimes = {"volatility:HIGH_VOL": dict(n=80, gain=-.006), "volatility:LOW_VOL": dict(n=90, gain=.002), "volatility:MID_VOL": dict(n=70, gain=.001)}
        a = self.analyze("p3", *PRODUCTION[3][:2], PRODUCTION[3][3], 1.0, regimes=regimes)
        cands = [r for r in a["recommended"] if r["kind"] == FU.CANDIDATE]
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0]["spec"], {"strategy": "volatility_conditioned_calibration", "params": {"dimension": "volatility"}})
        self.assertIn("differ in sign", cands[0]["distinguishes"])
        self.assertIn("REGIME_SPECIFIC_EFFECT", [x["code"] for x in a["detail"]["alternative_explanations"]])

    def test_confidence_abstention_coverage_shortfall_is_recorded_and_regime_abstention_gets_an_investigation(self):
        a = self.analyze("p5", *PRODUCTION[5][:2], PRODUCTION[5][3], PRODUCTION[5][4])
        self.assertIn("COVERAGE_TOO_LOW", [x["code"] for x in a["detail"]["alternative_explanations"]])
        self.assertAlmostEqual(a["detail"]["coverage"], 0.71)
        b = self.analyze("p4", *PRODUCTION[4][:2], PRODUCTION[4][3], PRODUCTION[4][4])
        self.assertIn((FU.INVESTIGATION, "REGIME_STABILITY"), [(r["kind"], r.get("topic")) for r in b["recommended"]])

    def test_positive_but_small_ridge_effect_generates_a_stronger_regularization_hypothesis_with_a_stated_basis(self):
        a = self.analyze("q1", "ml-direction-btc:combined_adjusted", RIDGE, 0.00025, 1.0)
        cands = [r for r in a["recommended"] if r["kind"] == FU.CANDIDATE]
        self.assertEqual(cands[0]["spec"]["params"], {"lam": 30.0})
        self.assertIn("A weaker setting is not proposed", cands[0]["distinguishes"])

    def test_ridge_that_hurts_a_protected_metric_gets_a_feature_stability_investigation_not_another_ridge(self):
        a = self.analyze("q2", "ml-direction-btc:combined_adjusted", RIDGE, 0.0003, 1.0, reasons=["protected metric worsened: log_loss"])
        self.assertEqual([(r["kind"], r.get("topic")) for r in a["recommended"]], [(FU.INVESTIGATION, "FEATURE_STABILITY")])

    def test_independent_holdout_deterioration_is_an_alternative_explanation(self):
        a = self.analyze("q3", "ml-direction-btc:combined_adjusted", RIDGE, 0.0003, 1.0,
                         holdout=dict(available=True, gain=-0.001, n=90), reasons=["independent historical holdout deteriorated (-0.00100)"])
        self.assertIn("OVERFIT_TO_SELECTION", [x["code"] for x in a["detail"]["alternative_explanations"]])
        self.assertEqual(a["detail"]["independent_evidence_count"], 90)

    def test_analysis_is_idempotent_and_immutable(self):
        a = self.analyze("p0", *PRODUCTION[0][:2], PRODUCTION[0][3], 1.0)
        again = F.analyze(self.db, 99, candidate=self.db.execute("SELECT * FROM candidates").fetchone(), verdict=C.V_HIST_FAILED, stage="HISTORICAL_BACKTEST",
                          reason="x", hypothesis=None, proto=PROTO, policy=POLICY, labeled_total=1, context={}, refit_supported=True)
        self.assertEqual(again["analysis_id"], a["analysis_id"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM failure_analyses").fetchone()[0], 1)
        with self.assertRaises(Exception):
            self.db.execute("UPDATE failure_analyses SET failure_class='X'")


class EngineIntegration(unittest.TestCase):
    """Real engine, synthetic series: the memory/context/registry/analysis rows are written by the production code path."""
    START = 1000

    def build(self, sharpen=3.0, n=1800, history=1000):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.paths = synth.test_paths(self.tmp.name)
        proto_path, self.proto = synth.test_protocol(self.tmp.name)
        self.rows, self.freq = synth.make_opps(n, start=self.START, seed=7, signal=0.4, sharpen=sharpen)
        t = [(self.START + history + 1) * B + LAG + 10 * 60_000]
        self.clock = lambda: t[0]
        self.src = synth.FakeSource(self.clock, self.rows, self.freq)
        self.engine = Engine(self.paths, {"ml": self.src}, now_fn=self.clock, readings_fn=lambda: dict(loadavg=.1, cpus=4, free_disk_mb=50_000, free_mem_mb=4000, db_mb=1),
                             protocol_path=proto_path, export=False)
        self.addCleanup(self.engine.close)
        return self.engine

    def q(self, sql, args=()):
        return [dict(r) for r in self.engine.db.execute(sql, args)]

    def test_every_candidate_gets_an_explicit_experiment_identity_and_immutable_context(self):
        eng = self.build()
        eng.run("all", force=True)
        cands = self.q("SELECT * FROM candidates")
        self.assertTrue(cands)
        for c in cands:
            reg = self.q("SELECT * FROM experiment_registry WHERE candidate_id=?", (c["candidate_id"],))
            self.assertEqual(len(reg), 1, c["candidate_id"])
            self.assertEqual(reg[0]["config_hash"], c["config_hash"])
            self.assertEqual(reg[0]["training_cutoff_ms"], c["training_cutoff_ms"])
            self.assertEqual(reg[0]["origin"], "CATALOGUE")
            mem = self.q("SELECT m.memory_id,mc.regime_context,mc.labeled_total FROM research_memory m LEFT JOIN memory_context mc USING(memory_id) WHERE m.candidate_id=?",
                         (c["candidate_id"],))
            self.assertTrue(mem and mem[0]["regime_context"], "memory must carry the structured context")
            self.assertEqual(mem[0]["labeled_total"], reg[0]["labeled_total"])
        self.assertEqual(len(set(r["experiment_id"] for r in self.q("SELECT experiment_id FROM experiment_registry"))), len(cands))

    def test_ended_candidates_have_a_failure_analysis_with_the_original_condition(self):
        eng = self.build(sharpen=3.0)
        eng.run("all", force=True)
        failed = self.q("SELECT candidate_id FROM candidates WHERE verdict IN (?,?)", (C.V_HIST_FAILED, C.V_WF_FAILED))
        for f in failed:
            a = self.q("SELECT * FROM failure_analyses WHERE candidate_id=?", (f["candidate_id"],))
            self.assertEqual(len(a), 1)
            detail = json.loads(a[0]["detail"])
            self.assertIn("original_condition", detail["context"])
            self.assertEqual(a[0]["failure_class"], F.SCIENTIFIC)

    def test_exhausted_catalogue_is_a_measurable_pause_not_a_repeated_scientific_failure(self):
        eng = self.build()
        eng.run("all", force=True)
        eng._ensure_streams()
        stream = next(iter(eng.streams.values()))
        # force every catalogue configuration to look already attempted under the same evidence
        now = eng.now()
        diags = eng._diagnoses(stream)
        self.assertTrue(diags)
        self.assertEqual(eng._ctx(stream, now)["failed_cycles"], 0)
        cid = self.q("SELECT cycle_id FROM rehabilitation_cycles")[0]["cycle_id"]
        eng._close.__func__  # the method exists
        with D.transaction(eng.db):
            eng._cycle_set(cid, stage="HISTORICAL_BACKTEST")
            eng._close(cid, "NO_ALLOWED_INTERVENTION", "no approved intervention exists for this diagnosis", stream=stream, labeled_total=len(stream.labeled))
        ctx = eng._ctx(stream, now)
        self.assertEqual(ctx["failed_cycles"], 0, "an untested close must not count as a scientific failure")
        self.assertIsNone(ctx["cooling_until_ms"])
        self.assertEqual(ctx["pause"]["reason_class"], F.NO_ALLOWED)
        self.assertGreater(ctx["pause"]["observations_still_needed"], 0)

    def test_followup_selection_is_bounded_lineage_tracked_and_never_repeated(self):
        eng = self.build()
        eng.run("all", force=True)
        stream = next(iter(eng.streams.values()))
        diags = eng._diagnoses(stream)
        parent = self.q("SELECT * FROM candidates")[0]
        rec = [dict(kind="CANDIDATE", spec={"strategy": "ridge_regularization", "params": {"lam": 30.0}}, mechanism="stronger L2 regularization (10 -> 30)",
                    distinguishes="because")]
        with D.transaction(eng.db):
            eng.db.execute("INSERT INTO failure_analyses VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                           ("F-test", parent["candidate_id"], parent["model_id"], parent["parent_version"], parent["hypothesis_id"], F.SCIENTIFIC, "HISTORICAL_BACKTEST",
                            "HISTORICAL_SCREEN", "{}", json.dumps(rec), POLICY["version"], 1))
        got = eng._followups(stream, diags)
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]["follows_candidate_id"], got[0]["depth"]), (parent["candidate_id"], 1))
        running = {c["config_hash"] for c in self.q("SELECT config_hash FROM candidates")}
        chosen, note, blocked = generator.plan(eng.db, stream, diags, eng.proto, eng.now(), eng.now(), 0, set(), active_hashes=running,
                                               labeled_total=len(stream.labeled), followups=got, cycle_budget=10)
        fu = [o for o in chosen if o["origin"] == "FOLLOW_UP"]
        self.assertEqual(fu[0]["spec"]["params"], {"lam": 30.0})
        clone = ("INSERT INTO candidates SELECT ?,cycle_id,hypothesis_id,model_id,parent_version,strategy,config,?,training_cutoff_ms+?,data_dependencies,"
                 "software,seed,family_size,status,verdict,verdict_reason,created_ms,provenance,shadow_start_ms FROM candidates WHERE candidate_id=?")
        with D.transaction(eng.db):          # once a follow-up exists for that failure it is never proposed again
            eng.db.execute(clone, ("child1", "h1", 1, parent["candidate_id"]))
            eng.db.execute("INSERT INTO followup_links VALUES(?,?,?,?,?,?)", ("child1", parent["candidate_id"], "F-test", "m", 1, 1))
        self.assertEqual(eng._followups(stream, diags), [])
        # a second-generation follow-up is still allowed (policy depth 2) ...
        with D.transaction(eng.db):
            eng.db.execute("INSERT INTO failure_analyses VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                           ("F-child1", "child1", parent["model_id"], parent["parent_version"], parent["hypothesis_id"], F.SCIENTIFIC, "HISTORICAL_BACKTEST",
                            "HISTORICAL_SCREEN", "{}", json.dumps(rec), POLICY["version"], 2))
        self.assertEqual(eng._followups(stream, diags)[0]["depth"], 2)
        # ... but a third generation is not
        with D.transaction(eng.db):
            eng.db.execute(clone, ("child2", "h2", 2, parent["candidate_id"]))
            eng.db.execute("INSERT INTO followup_links VALUES(?,?,?,?,?,?)", ("child2", "child1", "F-child1", "m", 2, 2))
            eng.db.execute("INSERT INTO failure_analyses VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                           ("F-child2", "child2", parent["model_id"], parent["parent_version"], parent["hypothesis_id"], F.SCIENTIFIC, "HISTORICAL_BACKTEST",
                            "HISTORICAL_SCREEN", "{}", json.dumps(rec), POLICY["version"], 3))
        self.assertEqual(eng._followups(stream, diags), [])

    def test_the_correction_record_is_published_with_the_learning_document(self):
        from reporting import export
        eng = self.build()
        eng.run("all", force=True)
        doc = json.loads(json.dumps(export.learning_doc(eng.db, eng.now()), default=str))
        corr = doc["correction"]
        self.assertEqual(corr["policy"], "correction-policy-v1")
        self.assertEqual(len(corr["experiments"]), len(self.q("SELECT 1 FROM candidates")))
        self.assertTrue(all(e["origin"] == "CATALOGUE" and e["labeled_total"] for e in corr["experiments"]))
        self.assertTrue(corr["memory_context"])


if __name__ == "__main__":
    unittest.main()
