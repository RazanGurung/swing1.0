"""Evidence integrity through the scheduled tick: JEV discovers inflated, duplicated, overlapping or misleading evidence itself, investigates it, applies an authorised append-only correction, verifies it
on a later run, remembers it, and refuses to promote on evidence it has not cleared. SYNTHETIC sources; the tick, controller, migrations, gate and memory are the real ones."""
import hashlib
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import integrity_world as W  # noqa: E402
from harness import Lab  # noqa: E402

from promotionlab import cli  # noqa: E402
from promotionlab.evolution import identity as ID, integrity as IG, studies as SU  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.lab = Lab(with_candidates=0)
        self.addCleanup(self.lab.close)
        self.ctl, self.paths = self.lab.ctl, self.lab.ctl.paths

    def tick(self):
        return self.lab.tick(1000)

    def findings(self, kind=None):
        return [f for f in IG.current(self.ctl.db) if kind in (None, f["kind"])]

    def redundant_world(self, decisions=10, repeats=5):
        db = W.de_db(self.paths)
        for d in range(decisions):
            for r in range(repeats):
                W.add_revision(db, f"R{d}", r + 1, 1000 + r)               # the same content, a later time
        return db


class Identity(unittest.TestCase):
    def test_the_same_event_has_one_identity_whatever_the_attempt(self):
        a = ID.opportunity_id("ETH", 124000, horizon=2, target="close>open")
        self.assertEqual(a, ID.opportunity_id("ETH", 124000, horizon=2, target="close>open"))
        self.assertNotEqual(a, ID.opportunity_id("ETH", 124000, horizon=3, target="close>open"))    # a different horizon is a different opportunity
        self.assertNotEqual(a, ID.opportunity_id("BTC", 124000, horizon=2, target="close>open"))

    def test_operational_fields_never_make_a_revision(self):
        x = dict(outcome="LOSS", net=-9.0, evaluated_ms=1, rev=1, attempts=1)
        y = dict(net=-9.0, outcome="LOSS", evaluated_ms=99, rev=7, attempts=40)
        self.assertEqual(ID.semantic_digest(x), ID.semantic_digest(y))
        self.assertNotEqual(ID.semantic_digest(x), ID.semantic_digest(dict(x, net=4.0)))

    def test_experiments_on_one_opportunity_are_comparable_not_duplicates(self):
        o = ID.opportunity_id("BTC", 1)
        self.assertNotEqual(ID.experiment_id(o, "primary@1"), ID.experiment_id(o, "challenger-001@1"))
        d = ID.pair_matches({"a": 1.0, "b": 2.0, "c": 3.0}, {"a": 0.5, "b": 2.5})
        self.assertEqual([k for k, *_ in d], ["a", "b"])                                         # only opportunities present in both are comparable

    def test_effective_sample_size_is_unknown_without_a_dependence_structure(self):
        p = ID.Population()
        for i in range(10):
            p.add(f"o{i}", f"obs{i}")
        self.assertIsNone(p.summary()["effective_sample_size"])
        w = [(f"o{i}", i * 10, i * 10 + 25) for i in range(10)]                                    # overlapping holding periods chain together
        self.assertEqual(len(set(ID.overlap_clusters(w).values())), 1)

    def test_a_repeated_record_adds_no_independent_evidence(self):
        p = ID.Population()
        for _ in range(100):
            p.add("o1", "obs1")
        s = p.summary()
        self.assertEqual((s["raw_records"], s["unique_opportunities"], s["independent_evidence"], s["redundant_records"]), (100, 1, 1, 99))


class Findings(Base):
    def test_redundant_revisions_are_found_with_a_testable_explanation_and_an_estimated_impact(self):
        self.redundant_world(10, 5)
        audit = IG.audit(self.paths, self.ctl.db, 1)
        f = next(x for x in audit["findings"] if x["kind"] == "REDUNDANT_REVISIONS")
        self.assertEqual((audit["census"]["decision-evaluation"]["raw"], f["corrected"]["unique_decisions"], f["corrected"]["distinct_contents"], f["corrected"]["redundant"]), (50, 10, 10, 40))
        self.assertTrue(any(e["supported"] for e in f["explanations"]))
        self.assertGreater(f["impact"]["se_understatement_if_counted_as_evidence"], 1)
        self.assertFalse(f["material"])                                                            # recording redundancy is reporting-level: it must not block unrelated research

    def test_an_oscillation_is_detected_not_assumed(self):
        db = W.de_db(self.paths)
        for r in range(8):                                                                         # base content, overlay content, base, overlay ...
            W.add_revision(db, "R1", r + 1, 1000 + r, quality="RECURRING_WEAKNESS" if r % 2 else "SUPPORTED_BY_AVAILABLE_EVIDENCE")
        c = IG.take_census(dict(paths=self.paths, db=self.ctl.db))["decision-evaluation"]
        self.assertEqual(c["detail"]["oscillating_decisions"], 1)
        self.assertEqual((c["raw"], c["unique_observations"]), (8, 2))

    def test_a_genuine_evaluation_change_is_not_redundant(self):
        db = W.de_db(self.paths)
        W.add_revision(db, "R1", 1, 1000, outcome="LOSS")
        W.add_revision(db, "R1", 2, 2000, outcome="PROFIT")
        self.assertEqual(IG.audit(self.paths, self.ctl.db, 1)["findings"], [])

    def test_empty_leverage_examples_reported_as_usable_are_found(self):
        W.lev_db(self.paths, usable=22, empty=24, reported=46)
        f = next(x for x in IG.audit(self.paths, self.ctl.db, 1)["findings"] if x["kind"] == "EMPTY_EXAMPLES_REPORTED_AS_USABLE")
        self.assertEqual((f["violation"], f["corrected"]["usable"], f["corrected"]["empty"]), (24, 22, 24))
        self.assertTrue(f["material"])
        self.assertFalse(next(e for e in f["explanations"] if "learner statistics" in e["explanation"])["supported"])   # an empty example adds nothing to a cell statistic

    def test_correct_categories_and_five_recoveries_make_27_and_no_finding(self):
        W.lev_db(self.paths, usable=22, empty=24, reported=27, recovered=5)
        a = IG.audit(self.paths, self.ctl.db, 1)
        d = a["census"]["leverage"]["detail"]
        self.assertEqual((d["examples_recorded"], d["usable"], d["empty"], d["recovered"]), (46, 27, 19, 5))
        self.assertEqual(a["findings"], [])                                                        # honest reporting produces no corrective action

    def test_nothing_wrong_means_no_investigation_and_no_correction(self):
        W.lev_db(self.paths, usable=22, empty=24, reported=22)
        db = W.de_db(self.paths)
        W.add_revision(db, "R1", 1, 1000)
        out = self.tick()["integrity"]
        self.assertEqual((out["findings"], out["detected"], out["corrected"]), (0, 0, 0))
        self.assertEqual(self.findings(), [])

    def test_a_missing_source_degrades_safely_and_is_not_reported_as_zero(self):
        out = self.tick()["integrity"]
        self.assertIn("decision-evaluation", out["unavailable"])
        self.assertIn("leverage", out["unavailable"])
        self.assertEqual(out["findings"], 0)
        c = IG.take_census(dict(paths=self.paths, db=self.ctl.db))
        self.assertIsNone(c["decision-evaluation"]["raw"])

    def test_two_studies_of_the_same_events_are_one_population(self):
        SU.register(self.ctl.db, 1, W.Study("V1", range(100, 150)))
        SU.register(self.ctl.db, 1, W.Study("V2", range(100, 150)))
        a = IG.audit(self.paths, self.ctl.db, 1)
        c = a["census"]["studies"]
        self.assertEqual((c["raw"], c["unique_opportunities"], c["independent"]), (100, 50, 50))
        f = next(x for x in a["findings"] if x["kind"] == "STUDY_POPULATION_OVERLAP")
        self.assertEqual(f["corrected"]["independent_studies_claimable"], 0)                       # neither is an independent replication of the other
        self.assertTrue(f["material"])

    def test_partial_overlap_gives_the_exact_shared_and_unique_populations(self):
        SU.register(self.ctl.db, 1, W.Study("A", range(100, 160)))
        SU.register(self.ctl.db, 1, W.Study("B", range(130, 190)))
        c = IG.take_census(dict(paths=self.paths, db=self.ctl.db))["studies"]
        p = c["detail"]["pairs"][0]
        self.assertEqual((p["overlap"], p["shared"], p["only_a"], p["only_b"], c["unique_opportunities"]), ("PARTIAL", 30, 30, 30, 90))

    def test_disjoint_studies_are_independent_and_raise_nothing(self):
        SU.register(self.ctl.db, 1, W.Study("A", range(100, 150)))
        SU.register(self.ctl.db, 1, W.Study("B", range(200, 250)))
        a = IG.audit(self.paths, self.ctl.db, 1)
        self.assertEqual((a["census"]["studies"]["unique_opportunities"], a["findings"]), (100, []))

    def test_historical_evidence_cannot_be_presented_as_prospective(self):
        reqs = IG.gate(self.ctl.db, dict(prospective_evidence_class="HISTORICAL_RECONSTRUCTION"))
        self.assertFalse(next(r for r in reqs if r["requirement"] == "PROSPECTIVE_EVIDENCE_IS_PROSPECTIVE")["passed"])
        self.assertTrue(next(r for r in IG.gate(self.ctl.db, dict(prospective_evidence_class="PROSPECTIVE"))if r["requirement"] == "PROSPECTIVE_EVIDENCE_IS_PROSPECTIVE")["passed"])

    def test_a_confirmation_inside_the_population_that_chose_it_is_found(self):
        SU.register(self.ctl.db, 1, W.Study("V1", range(100, 150)))
        req = dict(decision_parameters=dict(kind="CORRECTION"), first_slot=120, last_slot=140)
        self.ctl.db.execute("INSERT INTO ev_experiment_requests(experiment_id,origin,request_digest,request,created_ms) VALUES('X1','AUTONOMOUS_HISTORICAL_EXPERIMENT','d1',?,1)", (json.dumps(req),))
        self.ctl.db.commit()
        self.assertIn("EVALUATED_ON_EXPOSED_POPULATION", [f["kind"] for f in IG.audit(self.paths, self.ctl.db, 1)["findings"]])


class Lifecycle(Base):
    def test_autonomous_discovery_correction_verification_and_closure_through_the_tick(self):
        self.tick()                                                                                  # valid evidence first: nothing to find
        self.assertEqual(self.findings(), [])
        self.redundant_world(10, 5)                                                                  # a problem appears; nobody calls the detector
        first = self.tick()["integrity"]
        self.assertEqual((first["detected"], first["corrected"]), (1, 1))
        f = self.findings("REDUNDANT_REVISIONS")[0]
        self.assertEqual([h["state"] for h in f["history"]], ["DETECTED", "INVESTIGATED", "CORRECTED"])
        inv = f["history"][1]["detail"]
        for k in ("detected_ms", "component", "population", "expected", "observed", "severity", "competing_explanations", "root_cause", "affected", "verification"):
            self.assertIn(k, inv)
        sup = self.ctl.db.execute("SELECT corrected FROM ev_integrity_supersessions").fetchone()
        self.assertEqual(json.loads(sup[0])["distinct_contents"], 10)                                # the correction is a superseding interpretation, not a rewrite
        second = self.tick()["integrity"]                                                            # a later run reproduces the corrected figures
        self.assertEqual((second["verified"], second["closed"]), (1, 1))
        self.assertEqual([h["state"] for h in self.findings("REDUNDANT_REVISIONS")[0]["history"]][-2:], ["VERIFIED", "CLOSED"])
        for _ in range(3):                                                                           # repeated scheduled runs change nothing
            self.tick()
        n = self.ctl.db.execute("SELECT count(*) FROM ev_integrity_events").fetchone()[0]
        self.tick()
        self.assertEqual(self.ctl.db.execute("SELECT count(*) FROM ev_integrity_events").fetchone()[0], n)

    def test_a_restart_changes_nothing(self):
        self.redundant_world()
        self.tick()
        self.tick()
        n = self.ctl.db.execute("SELECT count(*) FROM ev_integrity_events").fetchone()[0]
        from promotionlab.controller import Controller
        again = Controller(self.ctl.paths.root, self.ctl.paths.home, clock=self.lab.clock)
        IG.run(again, again.mode())
        self.assertEqual(again.db.execute("SELECT count(*) FROM ev_integrity_events").fetchone()[0], n)

    def test_the_same_problem_returning_reopens_the_same_finding(self):
        db = self.redundant_world(5, 4)
        self.tick()
        self.tick()
        fid = self.findings("REDUNDANT_REVISIONS")[0]["finding_id"]
        for d in range(5):                                                                           # the source starts inflating again
            for r in range(4, 12):
                W.add_revision(db, f"R{d}", r + 1, 5000 + r)
        self.tick()
        fs = self.findings("REDUNDANT_REVISIONS")
        self.assertEqual([f["finding_id"] for f in fs], [fid])                                      # linked, not a new unrelated finding
        self.assertIn("REOPENED", [h["state"] for h in fs[0]["history"]])
        self.assertEqual(len(ST_recall(self.ctl.db, "INTEGRITY_PROBLEM", "decision-evaluation|REDUNDANT_REVISIONS")) >= 2, True)

    def test_a_correction_that_does_not_stop_the_growth_is_remembered_and_an_alternative_is_tried_then_escalated(self):
        db = self.redundant_world(5, 4)
        self.tick()                                                                                   # corrected (append interpretation)
        for step in range(4):                                                                         # it keeps growing after every correction
            for d in range(5):
                W.add_revision(db, f"R{d}", 5 + step, 6000 + step)
            self.tick()
        f = self.findings("REDUNDANT_REVISIONS")[0]
        states = [h["state"] for h in f["history"]]
        self.assertIn("GATE_BLOCKED", states)                                                         # the bounded alternative
        self.assertEqual(states[-1], "ESCALATED")                                                     # nothing safe is left: a person is needed
        failed = [r["key"] for r in self.ctl.db.execute("SELECT key FROM ev_memory WHERE kind='INTEGRITY_CORRECTION' AND outcome='FAILED'")]
        self.assertTrue(any(k.endswith("|APPEND_CORRECTED_INTERPRETATION") for k in failed))          # the failed correction is remembered ...
        n = len(states)
        self.tick()
        self.assertEqual(len(self.findings("REDUNDANT_REVISIONS")[0]["history"]), n)                  # ... and nothing more is attempted automatically

    def test_memory_of_what_worked_guides_a_related_but_different_problem(self):
        calls = {"n": 0}

        def provider(name):
            def fn(ctx):
                return dict(component=name, available=True, raw=calls["n"] * 10, unique_observations=calls["n"], unique_opportunities=calls["n"], independent=calls["n"], reported=None, multiplicity=2, detail={})
            return fn
        saved = dict(IG.PROVIDERS)
        self.addCleanup(lambda: (IG.PROVIDERS.clear(), IG.PROVIDERS.update(saved)))
        IG.register_provider("engine-a", provider("engine-a"))                                       # another model, developed independently, plugs in by name
        calls["n"] = 5
        self.tick()
        fa = self.findings("UNEXPLAINED_MULTIPLICITY")[0]
        self.assertEqual(fa["component"], "engine-a")
        for n in (6, 7):                                                                              # the first correction fails (growth); the alternative is tried
            calls["n"] = n
            self.tick()
        self.tick()                                                                                   # growth has stopped: a later run verifies the alternative
        self.tick()
        self.assertEqual(self.findings("UNEXPLAINED_MULTIPLICITY")[0]["state"], "CLOSED")
        IG.register_provider("engine-b", provider("engine-b"))
        calls["n"] = 7
        self.tick()
        fb = next(f for f in self.findings("UNEXPLAINED_MULTIPLICITY") if f["component"] == "engine-b")
        acts = [h["detail"].get("action") for h in fb["history"] if h["state"] in ("CORRECTED", "GATE_BLOCKED")]
        self.assertEqual(acts[0], "BLOCK_AFFECTED_EVIDENCE_FROM_PROMOTION")                         # it went straight to what worked, skipping what failed for the same kind


def ST_recall(db, kind, key):
    from promotionlab.evolution import store as ST
    return ST.recall(db, kind, key)


class Gate(Base):
    def test_a_material_unresolved_finding_blocks_promotion_until_verified_and_a_reporting_one_does_not(self):
        W.lev_db(self.paths, usable=22, empty=24, reported=46)                                        # material
        self.tick()
        r = IG.gate(self.ctl.db)[0]
        self.assertFalse(r["passed"], r)
        self.tick()                                                                                   # verified by a later run
        self.assertTrue(IG.gate(self.ctl.db)[0]["passed"])

    def test_reporting_only_findings_do_not_block_unrelated_research(self):
        self.redundant_world()
        self.tick()
        self.assertTrue(IG.gate(self.ctl.db)[0]["passed"])

    def test_overlapping_studies_cannot_be_claimed_as_independent_replications(self):
        SU.register(self.ctl.db, 1, W.Study("V1", range(100, 150)))
        SU.register(self.ctl.db, 1, W.Study("V2", range(100, 150)))
        r = next(x for x in IG.gate(self.ctl.db, dict(independent_studies=["V1", "V2"])) if x["requirement"] == "STUDIES_INDEPENDENT")
        self.assertFalse(r["passed"])

    def test_the_real_promotion_gate_refuses_without_an_integrity_assessment(self):
        from promotionlab import gate as G
        ok, results = G.evaluate(self.ctl.proto, candidate=None, fusion_state=dict(policies={}, primary="x"), report=None, bundle={}, finding_permission="NO", mode_allows=False, pending_requests=[],
                                 cooldown_until_ms=0, attempts=0, now_ms=1, protocol_sha_ok=True, receiver_ok=True, integrity=None)
        self.assertFalse(ok)
        self.assertIn("EVIDENCE_INTEGRITY_CLEAR", [r["requirement"] for r in results])


class DryRun(Base):
    def digest(self):
        return hashlib.sha256(Path(self.paths.db).read_bytes()).hexdigest() if Path(self.paths.db).is_file() else None

    def test_the_dry_run_writes_nothing_anywhere(self):
        self.redundant_world()
        W.lev_db(self.paths, reported=46)
        self.ctl.db.close()
        srcs = [Path(self.paths.decision_evaluation_db), Path(self.paths.leverage_db)]
        before = [self.digest()] + [hashlib.sha256(p.read_bytes()).hexdigest() for p in srcs]
        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli.main(["--root", str(self.paths.root), "--home", str(self.paths.home), "integrity"])
        out = json.loads(buf.getvalue())
        after = [self.digest()] + [hashlib.sha256(p.read_bytes()).hexdigest() for p in srcs]
        self.assertEqual((rc, out["writes"], out["dry_run"]), (0, "none", True))
        self.assertEqual(before, after)
        self.assertTrue(any(f["proposed_action"] == "APPEND_CORRECTED_INTERPRETATION" for f in out["findings"]))   # proposed corrections are reported separately


if __name__ == "__main__":
    unittest.main()
