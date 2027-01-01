import json
import random
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import synth  # noqa: E402
import configuration as C  # noqa: E402
import database as D  # noqa: E402
from candidates import generator, hypotheses, library  # noqa: E402
from configuration import B, DAY  # noqa: E402
from diagnostics import diagnose, eligibility, metrics, regimes  # noqa: E402
from knowledge import memory  # noqa: E402
from source_adapters import ml_model  # noqa: E402
from source_adapters.base import Opp, Stream  # noqa: E402

PROTO = C.load_protocol()[0]


def stream_from(rows, freq, **kw):
    opps = synth.visible(rows, freq, (rows[-1]["slot"] + 10) * B)
    return Stream(model_id="m1", family="ml_direction", asset="BTC", source="ml", label="t", key="combined", version=1, opps=opps,
                  latest_source_ms=1, **kw)


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.db = D.open_engine_db(Path(self.t.name) / "r.db")

    def tearDown(self):
        self.db.close()
        self.t.cleanup()

    def test_schema_versioned_and_reopen_is_idempotent(self):
        self.assertEqual(D.schema_version(self.db), len(D.MIGRATIONS))
        self.db.close()
        self.db = D.open_engine_db(Path(self.t.name) / "r.db")
        self.assertEqual(D.schema_version(self.db), len(D.MIGRATIONS))

    def seed_candidate(self):
        d = self.db
        d.execute("INSERT INTO models VALUES('m','f','BTC','ml',NULL,'x',1,1)")
        d.execute("INSERT INTO rehabilitation_cycles(cycle_id,model_id,version,stage,status,started_ms,provenance,evidence_digest) "
                  "VALUES('c','m',1,'SHADOW_TEST','WAITING',1,'AUTONOMOUS','e')")
        d.execute("INSERT INTO diagnoses VALUES('dg','m',1,NULL,'X','SUPPORTED','ASSOCIATION',NULL,10,'{}','[]',1,'AUTONOMOUS')")
        d.execute("INSERT INTO improvement_hypotheses VALUES('h','m',1,'dg','w','{}','e','p','[]','[]',5,'pv',3,'dig',1,'AUTONOMOUS','REGISTERED')")
        d.execute("INSERT INTO candidates(candidate_id,cycle_id,hypothesis_id,model_id,parent_version,strategy,config,config_hash,"
                  "training_cutoff_ms,data_dependencies,software,seed,family_size,status,verdict,created_ms,provenance) "
                  "VALUES('k','c','h','m',1,'probability_shrinkage','{}','hh',1,'{}','s','sd',1,'SHADOW','SHADOW_TESTING',1,'AUTONOMOUS')")
        d.execute("INSERT INTO shadow_predictions VALUES('k',5,1,2,1,.6,.55,.5,0,NULL,'{}')")

    def test_evidence_is_immutable(self):
        self.seed_candidate()
        for sql in ("UPDATE shadow_predictions SET p_candidate=.9", "DELETE FROM shadow_predictions",
                    "UPDATE candidates SET config='{\"x\":1}'", "DELETE FROM candidates", "UPDATE candidates SET seed='z'",
                    "UPDATE improvement_hypotheses SET expected='moved goalposts'", "UPDATE improvement_hypotheses SET required_n=1",
                    "DELETE FROM diagnoses", "UPDATE diagnoses SET code='Y'"):
            with self.assertRaises(sqlite3.IntegrityError, msg=sql):
                self.db.execute(sql)

    def test_terminal_verdict_cannot_change_and_activation_cannot_be_enabled(self):
        self.seed_candidate()
        self.db.execute("UPDATE candidates SET verdict='REHABILITATION_SUCCESSFUL'")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("UPDATE candidates SET verdict='REHABILITATION_REJECTED'")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO promotion_decisions(candidate_id,level,decision,reason,decided_ms,production_activation) "
                            "VALUES('k',3,'ACTIVATED','x',1,1)")

    def test_shadow_prediction_duplicates_are_rejected(self):
        self.seed_candidate()
        self.db.execute("INSERT OR IGNORE INTO shadow_predictions VALUES('k',5,9,9,1,.1,.1,.1,0,NULL,'{}')")
        self.assertEqual(self.db.execute("SELECT count(*) FROM shadow_predictions").fetchone()[0], 1)

    def test_refuses_to_open_protected_database_for_writing(self):
        p = Path(self.t.name) / "protected.db"
        sqlite3.connect(p).close()
        with self.assertRaises(PermissionError):
            D.open_engine_db(p, protected=[p])

    def test_read_only_connection_cannot_write(self):
        p = Path(self.t.name) / "src.db"
        c = sqlite3.connect(p)
        c.execute("CREATE TABLE t(a)")
        c.execute("INSERT INTO t VALUES(1)")
        c.commit()
        c.close()
        before = p.read_bytes()
        with D.read_only(p) as ro:
            self.assertEqual(ro.execute("SELECT a FROM t").fetchone()[0], 1)
            with self.assertRaises(sqlite3.OperationalError):
                ro.execute("INSERT INTO t VALUES(2)")
            with self.assertRaises(sqlite3.OperationalError):
                ro.execute("CREATE TABLE u(a)")
        self.assertEqual(p.read_bytes(), before)

    def test_missing_protected_database_is_reported_not_created(self):
        p = Path(self.t.name) / "nope.db"
        with self.assertRaises(FileNotFoundError):
            with D.read_only(p):
                pass
        self.assertFalse(p.exists())


class LibraryTests(unittest.TestCase):
    def test_unapproved_strategies_and_unknown_parameters_are_rejected(self):
        for bad in ({"strategy": "exec_code", "params": {}}, {"strategy": "probability_shrinkage", "params": {"evil": 1}},
                    {"strategy": "ridge_regularization", "params": {"lam": -1}}, {"strategy": "regime_abstention", "params": {"dimension": "../x", "values": ["a"]}},
                    {"strategy": "feature_removal", "params": {"drop": "1;drop table"}}, {"strategy": "x"}, "string", None):
            with self.assertRaises(library.CandidateError, msg=str(bad)):
                library.validate(bad)

    def test_shrinkage_fixes_overconfidence_and_is_deterministic(self):
        rows, f = synth.make_opps(800, sharpen=3.0, seed=2)
        opps = synth.visible(rows, f, 10 ** 15)
        spec = library.validate({"strategy": "probability_shrinkage", "params": {}})
        fit1, fit2 = library.fit(spec, opps), library.fit(spec, opps)
        self.assertEqual(fit1, fit2)
        self.assertLess(fit1["alpha"], 0.8)
        new = [library.predict(spec, fit1, o)[0] for o in opps]
        self.assertLess(metrics.predictive(opps, new)["brier"], metrics.predictive(opps)["brier"])

    def test_platt_calibration_improves_overconfident_probabilities(self):
        rows, f = synth.make_opps(800, sharpen=3.0, seed=2)
        opps = synth.visible(rows, f, 10 ** 15)
        spec = library.validate({"strategy": "platt_calibration", "params": {}})
        fit = library.fit(spec, opps)
        self.assertLess(fit["a"], 0.7)
        new = [library.predict(spec, fit, o)[0] for o in opps]
        self.assertLess(metrics.predictive(opps, new)["brier"], metrics.predictive(opps)["brier"])

    def test_abstention_falls_back_to_baseline_and_reports_it(self):
        spec = library.validate({"strategy": "confidence_abstention", "params": {"min_coverage": .8}})
        o = Opp(slot=1, issued_ms=0, version=1, p=.505, base=.52)
        self.assertEqual(library.predict(spec, {"threshold": .02}, o), (.52, True))
        self.assertEqual(library.predict(spec, {"threshold": .0}, o), (.505, False))

    def test_candidate_ids_are_unique_stable_and_budgeted(self):
        spec = library.validate({"strategy": "platt_calibration", "params": {}})
        a = generator.candidate_id("m", 1, spec, 5)
        self.assertEqual(a, generator.candidate_id("m", 1, spec, 5))
        self.assertNotEqual(a, generator.candidate_id("m", 2, spec, 5))
        self.assertNotEqual(a, generator.candidate_id("m", 1, spec, 6))


class MlModelTests(unittest.TestCase):
    def test_logistic_recovers_signal_and_probabilities_are_valid(self):
        g = random.Random(0)
        rows = []
        for i in range(2000):
            x = [g.gauss(0, 1) for _ in range(5)]
            y = int(g.random() < ml_model.probability([0, 1.2, -.8, 0, 0, 0], [0] + x[:1] + x[1:2] + [0, 0, 0]) if False else g.random() < 1 / (1 + 2.718 ** -(1.2 * x[0] - .8 * x[1])))
            rows.append((i, tuple(x), y))
        m = ml_model.fit_family(rows, [0, 1, 2], fold=168)
        self.assertGreater(m["b"][1], 0.5)
        self.assertLess(m["b"][2], -0.3)
        self.assertTrue(-.05 <= m["adjust"] <= .05)

    def test_parent_reproduction_detects_a_mismatch(self):
        g = random.Random(5)
        rows = [(i, tuple(g.gauss(0, 1) for _ in range(5)), int(g.random() < .5)) for i in range(2300)]
        parent = ml_model.fit_models(rows[-C.ML_TRAIN:])
        ok, why = ml_model.reproduce(rows, parent, rows[-1][0])
        self.assertTrue(ok, why)
        tampered = json.loads(json.dumps(parent))
        tampered["price"]["b"][1] += 0.01
        self.assertFalse(ml_model.reproduce(rows, tampered, rows[-1][0])[0])

    def test_feature_definition_matches_the_evaluator_formula(self):
        g = random.Random(2)
        bars, slot = {}, {}
        price = 100.0
        for j in range(60):
            o = price
            price *= 1 + g.gauss(0, .01)
            bars[j] = [j * B, o, max(o, price) * 1.001, min(o, price) * .999, price, 10 + g.random()]
            slot[j] = j + 1
        x = ml_model.features_from_bars(bars, 40, slot)
        w = [[bars[j][0]] + bars[j][1:6] for j in range(20, 41)]
        import math
        from statistics import fmean, median
        o, h, l, c, v = w[-1][1:6]
        base = median(r[5] for r in w[:-1])
        r6 = [math.log(b[4] / a[4]) for a, b in zip(w[-7:-1], w[-6:])]
        expected = [r6[-1], sum(r6), (c - o) / (h - l or 1), math.log1p(v / base), math.sqrt(fmean(t * t for t in r6))]
        for a, b in zip(x, expected):
            self.assertAlmostEqual(a, b, places=12)
        slot[40] = 99            # a late-observed bar must make the sample ineligible
        self.assertIsNone(ml_model.features_from_bars(bars, 40, slot))


class DiagnosticsTests(unittest.TestCase):
    def test_regime_tags_never_depend_on_the_future(self):
        rows, f = synth.make_opps(400, seed=4)
        a = regimes.tag(synth.visible(rows, f, 10 ** 15))
        rows2 = [dict(r) for r in rows]
        for r in rows2[300:]:
            r["x"] = tuple(v * 50 for v in r["x"])       # radically different future
        b = regimes.tag(synth.visible(rows2, f, 10 ** 15))
        self.assertEqual([o.regime for o in a[:300]], [o.regime for o in b[:300]])

    def test_overconfident_model_gets_a_supported_diagnosis_with_measured_values(self):
        rows, f = synth.make_opps(1000, sharpen=3.0, seed=11)
        s = stream_from(rows, f)
        found = diagnose.diagnose(s, PROTO, 1)
        codes = {d["code"]: d for d in found}
        self.assertIn("OVERCONFIDENCE", codes)
        d = codes["OVERCONFIDENCE"]
        self.assertEqual(d["claim_type"], "ASSOCIATION")
        self.assertEqual(d["evidence_status"], "SUPPORTED")
        self.assertLess(d["measured"]["calibration_slope"], .6)
        self.assertEqual(d["sample_size"], len(s.labeled))
        self.assertTrue(set(d["interventions"]) <= set(C.POST_HOC))      # refits are not offered when unverified

    def test_calibrated_model_gets_no_overconfidence_diagnosis(self):
        rows, f = synth.make_opps(1000, sharpen=1.0, seed=11)
        found = diagnose.diagnose(stream_from(rows, f), PROTO, 1)
        self.assertNotIn("OVERCONFIDENCE", {d["code"] for d in found})

    def test_no_diagnosis_without_enough_observations(self):
        rows, f = synth.make_opps(120, sharpen=3.0, seed=11)
        self.assertEqual(diagnose.diagnose(stream_from(rows, f), PROTO, 1), [])

    def test_eligibility_classes(self):
        proto = PROTO
        ctx = dict(strategies=["probability_shrinkage"], source_stale=False)
        rows, f = synth.make_opps(1100, sharpen=4.2, seed=3)
        bad = eligibility.assess(stream_from(rows, f), proto, 10 ** 15, ctx)
        self.assertEqual(bad["classification"], C.REHABILITATION_ELIGIBLE)
        self.assertEqual(bad["base_classification"], C.UNDERPERFORMING)
        short = eligibility.assess(stream_from(rows[:100], f), proto, 10 ** 15, ctx)
        self.assertEqual(short["classification"], C.INSUFFICIENT_EVIDENCE)
        good_rows, gf = synth.make_opps(1100, sharpen=1.0, seed=3)
        self.assertEqual(eligibility.assess(stream_from(good_rows, gf), proto, 10 ** 15, ctx)["classification"], C.HEALTHY)
        unsupported = stream_from(rows, f)
        unsupported.supported, unsupported.unsupported_reason = False, "no adapter"
        self.assertEqual(eligibility.assess(unsupported, proto, 10 ** 15, ctx)["classification"], C.UNSUPPORTED)
        self.assertEqual(eligibility.assess(stream_from(rows, f), proto, 10 ** 15, dict(ctx, source_problems=["BTC stale candles"]))["classification"], C.BLOCKED)
        paused = eligibility.assess(stream_from(rows, f), proto, 10 ** 15, dict(ctx, failed_cycles=3))
        self.assertEqual(paused["classification"], C.UNDERPERFORMING)
        cooling = eligibility.assess(stream_from(rows, f), proto, 1, dict(ctx, cooling_until_ms=10 ** 9))
        self.assertEqual(cooling["classification"], C.UNDERPERFORMING)

    def test_missing_financial_data_is_unavailable_not_zero(self):
        rows, f = synth.make_opps(300, seed=1)
        out = metrics.financial(synth.visible(rows, f, 10 ** 15))
        self.assertEqual(out["available"], False)
        self.assertNotIn("net", out)


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.db = D.open_engine_db(Path(self.t.name) / "r.db")

    def tearDown(self):
        self.db.close()
        self.t.cleanup()

    def rec(self, outcome, n=200, now=1000, regime="HIGH_VOL", asset="BTC", cid="c1"):
        memory.record(self.db, now, candidate_id=cid, model_id="m", family="ml_direction", asset=asset, weakness="OVERCONFIDENCE",
                      intervention="ridge_regularization", regime=regime, outcome=outcome, evidence_n=n, numbers=dict(gain=-.001, interval=(-.01, .008)))

    def test_failed_approach_is_not_repeated_under_the_same_conditions(self):
        self.rec(C.V_REJECTED)
        c = memory.consult(self.db, 2000, "ml_direction", "BTC", "OVERCONFIDENCE", "ridge_regularization", "HIGH_VOL", 210)
        self.assertFalse(c["allowed"])

    def test_failed_approach_is_reconsidered_with_new_evidence_and_the_reason_is_recorded(self):
        self.rec(C.V_REJECTED)
        c = memory.consult(self.db, 2000, "ml_direction", "BTC", "OVERCONFIDENCE", "ridge_regularization", "HIGH_VOL", 600)
        self.assertTrue(c["allowed"])
        self.assertIn("evidence grew", c["reconsidered"])
        other = memory.consult(self.db, 2000, "ml_direction", "ETH", "OVERCONFIDENCE", "ridge_regularization", "LOW_VOL", 210)
        self.assertTrue(other["allowed"])
        later = memory.consult(self.db, 1000 + 100 * DAY, "ml_direction", "BTC", "OVERCONFIDENCE", "ridge_regularization", "HIGH_VOL", 210)
        self.assertTrue(later["allowed"])

    def test_confirmed_helper_is_prioritised_and_conclusions_come_from_numbers(self):
        self.rec(C.V_SUCCESS, cid="c9")
        c = memory.consult(self.db, 2000, "ml_direction", "BTC", "OVERCONFIDENCE", "ridge_regularization", "HIGH_VOL", 210)
        self.assertGreater(c["score"], 1)
        text = self.db.execute("SELECT conclusion FROM research_memory").fetchone()[0]
        self.assertIn("-0.00100", text)
        self.assertNotIn("proved", text.lower())

    def test_recording_is_idempotent(self):
        for _ in range(3):
            self.rec(C.V_SHADOW)
        self.assertEqual(self.db.execute("SELECT count(*) FROM research_memory").fetchone()[0], 1)


class HypothesisTests(unittest.TestCase):
    def test_success_criteria_are_fixed_by_the_protocol_before_any_result(self):
        rows, f = synth.make_opps(1000, sharpen=3.0, seed=11)
        s = stream_from(rows, f)
        d = diagnose.diagnose(s, PROTO, 1)[0]
        h = hypotheses.build(s, d, "probability_shrinkage", {}, PROTO, 5)
        self.assertEqual(h["required_n"], PROTO["shadow"]["min_blocks"] * PROTO["shadow"]["min_labels_per_block"])
        self.assertIn(str(PROTO["margin"]), h["expected"])
        again = hypotheses.build(s, d, "probability_shrinkage", {}, PROTO, 99999)
        self.assertEqual(h["criteria_digest"], again["criteria_digest"])
        self.assertEqual(h["hypothesis_id"], again["hypothesis_id"])


if __name__ == "__main__":
    unittest.main()
