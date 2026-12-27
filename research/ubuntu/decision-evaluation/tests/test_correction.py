"""Correction lineage: proposal lifecycle, explicit versus inferred links, consumer mirroring, root-cause explanations, inbox contract parity and the read-only helper fix."""
import hashlib
import importlib.util
import json
import sqlite3
import common as C
from common import Base

import database as D
import lineage as L
import publish
import verification as V
from configuration import canonical

NOW0 = C.matured(C.SLOT + 12) + 6 * 3600_000
PROD = "C-76d7e23f35626886"                    # the production proposal's identifier; its content below is a sanitised equivalent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Seeded(Base):
    def seed(self, eng, pid=PROD, status="PROPOSED", created=None, kind="CONSERVATISM_SIGNAL", key="conservatism|CENTRAL", changes=None, qid="Q-test0000000001"):
        created = created if created is not None else NOW0 - 1_000_000
        changes = changes or {"min_edge": [0.02, 0.015]}
        pat = "P-" + hashlib.sha256(key.encode()).hexdigest()[:16]
        with D.tx(eng.db):
            eng.db.execute("INSERT OR IGNORE INTO patterns(pattern_id,kind,engine,asset,context,policy_version,key,state,occurrence_count,independent_count,impact_usd,conclusion,first_ms,last_ms,body) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (pat, "CONSERVATISM", "CENTRAL", None, None, None, key, "CANDIDATE_EXPLANATION", 26, 26, None, "INSUFFICIENT_EVIDENCE", created, created, "{}"))
            body = dict(question_id=qid, kind=kind, recurring_pattern=dict(pattern_id=pat, key=key, independent=26), proposed_explanation="rejected opportunities were profitable", expires_after_days=60,
                        required_evidence="long", validation_protocol="existing lifecycle")
            eng.db.execute("INSERT OR IGNORE INTO research_questions VALUES(?,?,?,?,?,?,?,?)", (qid, pat, created, "OPEN", "dig", 26, None, canonical(body)))
            eng.db.execute("INSERT OR IGNORE INTO correction_proposals VALUES(?,?,?,?,?,?,?,?,?,?)", (pid, qid, "fusion", "THRESHOLD_OR_PENALTY", canonical(changes), 1, created, status, None, "{}"))

    def fusion_event(self, pid, state, at, reason=None):
        self.w.f.execute("INSERT INTO fusion_proposal_events(proposal_id,state,at_ms,reason,source_ref) VALUES(?,?,?,?,?)", (pid, state, at, reason, f"{pid}.json"))
        self.w.f.commit() if hasattr(self.w.f, "commit") else None

    def fusion_candidate(self, cid, mutation, origin=None, proposal=None, status="ACTIVE"):
        self.w.f.execute("INSERT OR IGNORE INTO fusion_policies VALUES(?,?,?,?,?,?)", ("challenger-001@1", canonical(C.PRIMARY_PARAMS), "ch-h", None, 1, None))
        self.w.f.execute("INSERT INTO fusion_candidates VALUES(?,?,?,?,?,?,?,?,?)", (cid, "challenger-001@1", "primary@1", canonical(mutation), "hyp", NOW0, "HISTORICAL_SCREEN", status, None))
        if origin:
            self.w.f.execute("INSERT INTO fusion_candidate_origin VALUES(?,?,?,?)", (cid, origin, proposal, NOW0))
        self.w.f.execute("INSERT INTO fusion_candidate_events(candidate_id,at_ms,stage,verdict,evidence_class,body) VALUES(?,?,?,?,?,?)", (cid, NOW0, "HISTORICAL_SCREEN", "PASSED", "BACKTEST", "{}"))


class Lifecycle(Seeded):
    def test_a_unconsumed_production_proposal_is_proposed_not_accepted_and_the_loop_is_visibly_open(self):
        eng = self.engine(NOW0)
        self.seed(eng)
        out = L.sync(eng, NOW0)
        self.assertEqual(L.current_state(eng.db, PROD), "PROPOSED")
        self.assertEqual(L.standing("PROPOSED"), "PROPOSAL_ONLY")
        self.assertEqual(L.verified_autonomous_corrections(eng), [])
        self.assertTrue(out["consumer_supported"])
        # the consumer exists but has recorded nothing for 3 days: a finding, not a silent gap
        f = L.findings(eng, NOW0 + 4 * 86_400_000)
        self.assertEqual([x["code"] for x in f], ["PROPOSAL_NOT_CONSUMED"])
        self.assertEqual(L.findings(eng, NOW0), [])

    def test_b_older_fusion_without_a_consumer_is_reported_as_an_open_loop(self):
        eng = self.engine(NOW0)
        self.seed(eng)
        self.w.f.execute("DROP TABLE fusion_proposal_events")
        L.sync(eng, NOW0)
        self.assertEqual([x["code"] for x in L.findings(eng, NOW0)], ["PROPOSAL_CONSUMER_NOT_DEPLOYED"])

    def test_c_sync_is_idempotent(self):
        eng = self.engine(NOW0)
        self.seed(eng)
        L.sync(eng, NOW0)
        n = [eng.db.execute(f"select count(*) from {t}").fetchone()[0] for t in ("proposal_events", "lineage_links", "improvement_classifications")]
        L.sync(eng, NOW0 + 1)
        self.assertEqual(n, [eng.db.execute(f"select count(*) from {t}").fetchone()[0] for t in ("proposal_events", "lineage_links", "improvement_classifications")])

    def test_d_consumer_events_are_mirrored_with_the_consumers_own_reason(self):
        eng = self.engine(NOW0)
        self.seed(eng)
        for st, at in (("DISCOVERED", NOW0), ("UNDER_REVIEW", NOW0 + 1), ("REJECTED_WITH_REASON", NOW0 + 2)):
            self.fusion_event(PROD, st, at, "the change would not alter any of Fusion's recorded decisions" if st.startswith("REJECTED") else None)
        L.sync(eng, NOW0 + 5)
        led = L.ledger(eng, PROD)
        self.assertEqual([s["state"] for s in led["states"]], ["PROPOSED", "UNDER_REVIEW", "REJECTED_WITH_REASON"])
        self.assertIn("would not alter", led["states"][-1]["reason"])
        self.assertEqual(L.standing("REJECTED_WITH_REASON"), "CLOSED_WITHOUT_IMPROVEMENT")
        self.assertEqual(eng.db.execute("select classification from improvement_classifications where subject_id=? order by class_id desc", (PROD,)).fetchone()[0], "CLOSED_WITHOUT_IMPROVEMENT")
        self.assertTrue(all(l["basis"] == "EXPLICIT" for l in led["links"]))

    def test_e_an_impossible_transition_is_an_incident_never_a_state(self):
        eng = self.engine(NOW0)
        self.seed(eng)
        self.fusion_event(PROD, "PROMOTED", NOW0)                      # a consumer cannot promote an unreviewed proposal
        out = L.sync(eng, NOW0 + 5)
        self.assertEqual(L.current_state(eng.db, PROD), "PROPOSED")
        self.assertEqual(out["illegal"], 1)
        self.assertEqual(eng.db.execute("select count(*) from de_incidents where kind='lineage_illegal_transition'").fetchone()[0], 1)

    def test_f_explicit_chain_to_independent_validation_is_counted_but_isolated_promotion_is_labelled(self):
        eng = self.engine(NOW0)
        self.seed(eng)
        self.fusion_candidate("cand-001", {"min_edge": [0.02, 0.015]}, origin="PROPOSAL", proposal=PROD)
        t = NOW0
        for st in ("DISCOVERED", "UNDER_REVIEW", "ACCEPTED_FOR_EXPERIMENT", "BACKTESTING", "SHADOW_TESTING", "INDEPENDENT_REVIEW", "PROMOTION_ELIGIBLE"):
            t += 1
            self.fusion_event(PROD, st, t)
        L.sync(eng, NOW0 + 100)
        self.assertEqual(L.standing(L.current_state(eng.db, PROD)), "INDEPENDENTLY_VALIDATED_NOT_PROMOTED")
        self.assertEqual(L.verified_autonomous_corrections(eng), [PROD])
        links = L.ledger(eng, PROD)["links"]
        self.assertTrue(any(l["ref_kind"] == "fusion_candidate" and l["basis"] == "EXPLICIT" for l in links))
        self.assertTrue(any(l["stage"] == "HISTORICAL_SCREEN" for l in links))

    def test_g_same_parameter_and_direction_is_only_an_inferred_association(self):
        eng = self.engine(NOW0)
        self.seed(eng)
        self.fusion_candidate("cand-009", {"min_edge": [0.02, 0.016]})                       # a legacy candidate: no recorded origin at all
        self.fusion_candidate("cand-010", {"min_edge": [0.02, 0.016]}, origin="PATTERN")     # Fusion records that it created this one itself: no link is drawn
        for st in ("UNDER_REVIEW",):
            self.fusion_event(PROD, st, NOW0 + 1)
        L.sync(eng, NOW0 + 5)
        bases = {(l["ref_id"], l["basis"]) for l in L.ledger(eng, PROD)["links"] if l["ref_kind"] == "fusion_candidate"}
        self.assertEqual(bases, {("cand-009", "INFERRED_ASSOCIATION")}, "a candidate with a recorded non-proposal origin is not associated at all")
        self.assertEqual(L.verified_autonomous_corrections(eng), [])

    def test_h_verification_chain_uses_explicit_links_only(self):
        eng = self.engine(NOW0)
        self.seed(eng)
        self.fusion_candidate("cand-001", {"min_edge": [0.02, 0.015]}, origin="PROPOSAL", proposal=PROD)
        self.fusion_candidate("cand-002", {"min_edge": [0.02, 0.016]})
        L.sync(eng, NOW0 + 5)
        ch = {c["candidate_id"]: c["chain"] for c in V.chains(eng, NOW0 + 6, eng.proto)}
        self.assertEqual(ch["cand-001"]["proposals"]["explicit"], [PROD])
        self.assertEqual(ch["cand-002"]["proposals"]["explicit"], [])
        self.assertEqual(ch["cand-002"]["proposals"]["inferred_associations"], [PROD])
        self.assertIsInstance(ch["cand-002"]["weakness"], str, "no explicit weakness link: the text says so")

    def test_i_a_lifecycle_cannot_start_anywhere_but_proposed(self):
        eng = self.engine(NOW0)
        self.seed(eng)
        with D.tx(eng.db):
            with self.assertRaises(ValueError):
                L.apply_state(eng, PROD, "PROMOTED", NOW0, None, "x")

    def test_j_lineage_tables_are_append_only(self):
        eng = self.engine(NOW0)
        self.seed(eng)
        L.sync(eng, NOW0)
        for t in ("proposal_events", "lineage_links", "improvement_classifications"):
            with self.assertRaises(sqlite3.DatabaseError):
                eng.db.execute(f"delete from {t}")
        with self.assertRaises(sqlite3.DatabaseError):
            eng.db.execute("update proposal_events set state='X'")

    def test_k_this_engine_never_writes_to_the_consumer(self):
        eng = self.engine(NOW0)
        self.seed(eng)
        self.fusion_event(PROD, "DISCOVERED", NOW0)
        self.w.f.commit()
        before = hashlib.sha256(self.w.fusion.read_bytes()).hexdigest()
        L.sync(eng, NOW0 + 1)
        L.root_causes(eng, NOW0 + 1)
        publish.run(eng, NOW0 + 2)
        self.assertEqual(hashlib.sha256(self.w.fusion.read_bytes()).hexdigest(), before)


class InboxContract(Seeded):
    def test_inbox_v2_carries_the_decision_context_and_fusions_validator_accepts_it(self):
        eng = self.engine(NOW0)
        self.seed(eng)
        out = eng.paths.publish
        publish.inbox(eng, NOW0, out)
        doc = json.loads((out / "research-inbox" / f"{PROD}.json").read_text())
        self.assertEqual(doc["inbox_version"], 2)
        for k in ("source_engine", "diagnosis", "hypothesis", "expected_mechanism", "independent_opportunities", "evidence_digest", "acceptance_criteria", "invalidation_criteria",
                  "risk_constraints", "expires_ms", "protocol", "provenance"):
            self.assertIn(k, doc, k)
        self.assertEqual(doc["source_engine"], "CENTRAL")
        self.assertEqual(doc["max_leverage"], 20)
        self.assertEqual(doc["risk_constraints"]["max_leverage"], 20)
        # contract parity: the consumer's own validator, loaded under a unique name, accepts exactly this document
        fusion = _load("fusion_correction_for_parity", C.UBUNTU / "fusion-lab" / "correction.py") if False else None
        import sys
        sys.path.insert(0, str(C.UBUNTU / "fusion-lab"))
        try:
            spec = importlib.util.spec_from_file_location("fusion_correction_parity", C.UBUNTU / "fusion-lab" / "correction.py")
            # correction.py imports Fusion's own modules by their plain names; isolate them from this engine's identically named ones
            saved = {k: sys.modules.pop(k) for k in ("database", "configuration", "pipeline") if k in sys.modules}
            try:
                for name in ("configuration", "database", "pipeline"):
                    s = importlib.util.spec_from_file_location(name, C.UBUNTU / "fusion-lab" / f"{name}.py")
                    m = importlib.util.module_from_spec(s)
                    sys.modules[name] = m
                    s.loader.exec_module(m)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                proto = json.loads((C.UBUNTU / "fusion-lab" / "protocols" / "protocol_v1.json").read_text())
                canon, errs = mod.normalise(doc, proto, NOW0)
            finally:
                for k in ("database", "configuration", "pipeline"):
                    sys.modules.pop(k, None)
                sys.modules.update(saved)
        finally:
            sys.path.remove(str(C.UBUNTU / "fusion-lab"))
        self.assertEqual(errs, [])
        self.assertEqual(canon["source_engine"], "CENTRAL")
        self.assertEqual(canon["changes"], {"min_edge": [0.02, 0.015]})


class RootCause(Seeded):
    def reviews(self, n, reason, ev_unit, p, nets):
        for i in range(n):
            self.w.fusion_decision("BTC" if i % 2 else "ETH", C.SLOT + i, p=p, reason=reason, ev_unit=ev_unit)
            self.w.leverage_opportunity("BTC" if i % 2 else "ETH", C.SLOT + i, side=1, nets=nets)
        self.w.f.commit()
        return C.matured(C.SLOT + n - 1) + 6 * 3600_000

    def question(self, eng):
        self.seed(eng, pid="C-1111111111111111", kind="CONSERVATISM_SIGNAL", key="conservatism|FUSION", qid="Q-rc0000000001")

    def test_negative_expectation_everywhere_points_to_a_correct_abstention_not_a_threshold(self):
        now = self.reviews(8, "EDGE_DOES_NOT_COVER_COSTS", -0.0004, 0.52, {1: 6.0, 3: 18.0})
        self.tick(now)
        eng = self.engine(now)
        self.question(eng)
        self.assertEqual(L.root_causes(eng, now), 1)
        a = json.loads(eng.db.execute("select body from root_cause_analyses").fetchone()[0])
        self.assertEqual(a["leading_explanation"], "ABSTENTION_CORRECT_EX_ANTE")
        ids = {h["id"]: h for h in a["explanations"]}
        self.assertEqual(set(ids), {"THRESHOLD_TOO_STRICT", "ABSTENTION_CORRECT_EX_ANTE", "COST_ESTIMATE_TOO_HIGH", "FAVOURABLE_MARKET_COINCIDENCE"})
        self.assertEqual(ids["FAVOURABLE_MARKET_COINCIDENCE"]["status"], "NOT_TESTABLE_WITH_STORED_EVIDENCE", "no regime evidence is invented")
        self.assertTrue(all(h["test"] for h in a["explanations"]), "every explanation names the test that would separate it from the others")
        self.assertEqual(L.root_causes(eng, now), 0, "the same evidence is not analysed twice")
        with self.assertRaises(sqlite3.DatabaseError):
            eng.db.execute("delete from root_cause_analyses")

    def test_edge_only_blockers_with_positive_settled_alternatives_lead_to_the_threshold_hypothesis(self):
        now = self.reviews(8, "EDGE_BELOW_MINIMUM", 0.0006, 0.51, {1: 6.0, 3: 18.0})
        self.tick(now)
        eng = self.engine(now)
        self.question(eng)
        L.root_causes(eng, now)
        a = json.loads(eng.db.execute("select body from root_cause_analyses").fetchone()[0])
        self.assertIn(a["leading_explanation"], ("THRESHOLD_TOO_STRICT", "UNRESOLVED"))
        if a["leading_explanation"] == "UNRESOLVED":
            self.fail(f"edge-only evidence should separate the explanations: {a['explanations'][0]['supporting']}")

    def test_mixed_blockers_stay_unresolved_rather_than_forced(self):
        now = self.reviews(4, "EDGE_BELOW_MINIMUM", 0.0006, 0.51, {1: 6.0, 3: 18.0})
        for i in range(4, 8):
            self.w.fusion_decision("BTC", C.SLOT + i, p=0.52, reason="EDGE_DOES_NOT_COVER_COSTS", ev_unit=-0.0004)
            self.w.leverage_opportunity("BTC", C.SLOT + i, side=1, nets={1: 6.0, 3: 18.0})
        self.w.f.commit()
        now = C.matured(C.SLOT + 7) + 6 * 3600_000
        self.tick(now)
        eng = self.engine(now)
        self.question(eng)
        L.root_causes(eng, now)
        a = json.loads(eng.db.execute("select body from root_cause_analyses").fetchone()[0])
        self.assertEqual(a["leading_explanation"], "UNRESOLVED")

    def test_too_little_evidence_produces_no_analysis(self):
        now = self.reviews(3, "EDGE_DOES_NOT_COVER_COSTS", -0.0004, 0.52, {1: 6.0})
        self.tick(now)
        eng = self.engine(now)
        self.question(eng)
        self.assertEqual(L.root_causes(eng, now), 0)


class ReadOnlyHelper(Base):
    def test_an_error_raised_by_the_callers_query_propagates_unchanged(self):
        """Regression: the copy fallback used to catch the caller's own OperationalError and yield a second time ('generator didn't stop after throw')."""
        with self.assertRaises(sqlite3.OperationalError):
            with D.read_only(self.w.fusion) as db:
                db.execute("SELECT no_such_column FROM fusion_decisions")


if __name__ == "__main__":
    import unittest
    unittest.main()


class Safety(Seeded):
    def test_lineage_and_sources_only_read_other_engines_and_never_touch_track_a(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        for name in ("lineage.py", "sources.py"):
            src = (root / name).read_text(encoding="utf-8")
            low = src.lower()
            for forbidden in ("track-a", "tracka", "/etc/jev", "systemctl", "daemon-reload", "subprocess", "os.system", "insert into fusion", "update fusion", "delete from fusion", "drop table"):
                self.assertNotIn(forbidden, low, f"{name} must not contain {forbidden!r}")
        self.assertNotIn("mode=rw", (root / "sources.py").read_text(encoding="utf-8"))

    def test_heavy_learning_is_deferred_under_resource_pressure_and_writes_nothing(self):
        import resources
        eng = self.engine(NOW0)
        self.seed(eng)
        eng.db.close()
        orig = resources.decide
        try:
            resources.decide = lambda sample, heavy=False: (False, "the shared capacity guard is busy")
            out = self.engine(NOW0).tick("learn")
        finally:
            resources.decide = orig
        self.assertEqual(out["status"], "DEFERRED")
        eng = self.engine(NOW0)
        self.assertEqual(eng.db.execute("select count(*) from proposal_events").fetchone()[0], 0)

    def test_the_20x_ceiling_is_part_of_every_published_proposal(self):
        eng = self.engine(NOW0)
        self.seed(eng)
        publish.inbox(eng, NOW0, eng.paths.publish)
        for f in (eng.paths.publish / "research-inbox").glob("C-*.json"):
            d = json.loads(f.read_text())
            self.assertEqual(d["max_leverage"], 20)
            self.assertEqual(d["risk_constraints"]["max_leverage"], 20)
            self.assertTrue(d["risk_constraints"]["shadow_only"])
            self.assertIn("none", d["authority"])
