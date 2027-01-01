"""End-to-end through a REAL Fusion engine: promotion, activation receipt, post-promotion verdict, rollback, safety rollback, ineffective correction, modes. Synthetic worlds verify
FUNCTIONAL behaviour only; none of this is evidence that JEV improves."""
import hashlib
import json
import sqlite3
import unittest
from unittest import mock

import harness as H
import correction as CR  # fusion-lab
from promotionlab import failure as FAIL
from promotionlab import fusionview as FV
from promotionlab.controller import TRACK_A_END_MS, ProtocolChanged
from promotionlab.config import digest


def auto(lab, mode="AUTOMATIC_PAPER_PROMOTION"):
    lab.ctl.set_mode(mode, "test", "functional test", track_a_verified=True, deployment_verified=True)


def q(lab, sql, *a):
    return [dict(r) for r in lab.ctl.db.execute(sql, a)]


def sha_file(p):
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None


class Base(unittest.TestCase):
    def setUp(self):
        self.lab = H.Lab()
        self.addCleanup(self.lab.close)

    def promote_cand1(self):
        lab = self.lab
        auto(lab)
        lab.validated(1)
        lab.tick()
        self.assertEqual(len(lab.requests()), 1)
        out = lab.fusion_run()
        self.assertEqual(out["lifecycle"], [("cand-001", "PROMOTED")])
        lab.fusion_decides("fusion-challenger-001")
        return lab.tick()


class Modes(Base):
    def test_observe_only_reads_everything_and_changes_nothing(self):
        lab = self.lab
        lab.validated(1)
        out = lab.tick()
        self.assertEqual(out["mode"], "OBSERVE_ONLY")
        self.assertGreater(q(lab, "SELECT count(*) n FROM pm_findings")[0]["n"], 0)
        self.assertEqual(q(lab, "SELECT count(*) n FROM pm_candidates")[0]["n"], 0)
        self.assertEqual(lab.requests(), [])

    def test_shadow_only_creates_candidates_but_can_never_authorise(self):
        lab = self.lab
        lab.ctl.set_mode("SHADOW_ONLY", "test", "functional test")
        lab.validated(1)
        lab.tick()
        self.assertEqual(q(lab, "SELECT count(*) n FROM pm_candidates")[0]["n"], 3)
        self.assertEqual(lab.requests(), [])
        gate = json.loads(q(lab, "SELECT body FROM pm_checks WHERE subject='PC-cand-001' AND verdict='GATE_BLOCKED'")[0]["body"])
        self.assertEqual([r["requirement"] for r in gate if not r["passed"]], ["MODE_PERMITS_AUTHORISATION"])

    def test_automatic_modes_need_the_protected_window_to_have_ended_and_two_explicit_verifications(self):
        lab = self.lab
        lab.clock.t = TRACK_A_END_MS - 1000
        with self.assertRaises(PermissionError):
            lab.ctl.set_mode("AUTOMATIC_PAPER_PROMOTION", "t", "r", track_a_verified=True, deployment_verified=True)
        lab.clock.t = TRACK_A_END_MS + 1000
        for kw in (dict(), dict(track_a_verified=True), dict(deployment_verified=True)):
            with self.assertRaises(PermissionError, msg=str(kw)):
                lab.ctl.set_mode("AUTOMATIC_PAPER_CANARY", "t", "the date alone is not authorisation", **kw)
        with mock.patch.object(FV, "receiver_available", return_value=False), self.assertRaises(PermissionError):
            lab.ctl.set_mode("AUTOMATIC_PAPER_PROMOTION", "t", "r", track_a_verified=True, deployment_verified=True)
        self.assertEqual(lab.ctl.mode(), "OBSERVE_ONLY")
        auto(lab)
        self.assertEqual(lab.ctl.mode(), "AUTOMATIC_PAPER_PROMOTION")

    def test_paused_does_nothing_and_a_corrupt_mode_fails_to_paused(self):
        lab = self.lab
        lab.ctl.set_mode("PAUSED", "t", "r")
        self.assertTrue(lab.tick()["paused"])
        self.assertEqual(q(lab, "SELECT count(*) n FROM pm_findings")[0]["n"], 0)
        with H.DB.tx(lab.ctl.db):
            H.DB.set_meta(lab.ctl.db, "mode", "AUTOMATIC_EVERYTHING")
        self.assertEqual(lab.ctl.mode(), "PAUSED")

    def test_a_changed_protocol_is_refused(self):
        lab = self.lab
        from promotionlab.controller import Controller
        import json as _j
        p = _j.loads((H.LAB / "protocols" / "promotion_protocol_v1.json").read_text())
        p["promotion"]["cooldown_hours_after_rollback"] = 1                  # harmless-looking, still a different frozen file
        f = lab.tmp / "p2.json"
        f.write_text(_j.dumps(p))
        with self.assertRaises(ProtocolChanged):
            Controller(lab.home / "promotion-lab", lab.home, clock=lab.clock, protocol_file=f)


class Gate(Base):
    def blocked(self, *reports):
        lab = self.lab
        auto(lab)
        lab.set_reports(*reports)
        lab.tick()
        self.assertEqual(lab.requests(), [], "no authorisation may be issued")
        return {r["requirement"] for r in json.loads(q(lab, "SELECT body FROM pm_checks WHERE subject='PC-cand-001' AND verdict='GATE_BLOCKED' ORDER BY check_id DESC")[0]["body"]) if not r["passed"]}

    def test_historical_success_without_the_prospective_requirements_cannot_promote(self):
        c = "fusion-challenger-001"
        self.assertIn("MIN_MATCHED", self.blocked((c, "fusion-primary", "VALIDATED_IMPROVEMENT", 60, 20.0, [1, 9], 5.0)))

    def test_too_few_prospective_weeks_blocks(self):
        self.assertIn("MIN_PROSPECTIVE_WEEKS", self.blocked(("fusion-challenger-001", "fusion-primary", "VALIDATED_IMPROVEMENT", 300, 4.0, [1, 9], 5.0)))

    def test_only_the_independent_validated_conclusion_counts(self):
        for concl in ("FUSION_OUTPERFORMING", "COMPARABLE", "INCONCLUSIVE", "COLLECTING_EVIDENCE"):
            self.setUp()
            self.assertIn("INDEPENDENT_CONCLUSION", self.blocked(("fusion-challenger-001", "fusion-primary", concl, 300, 20.0, [1, 9], 5.0)), concl)

    def test_an_interval_that_includes_zero_or_a_negative_mean_blocks(self):
        self.assertIn("POSITIVE_NET_IMPROVEMENT", self.blocked(("fusion-challenger-001", "fusion-primary", "VALIDATED_IMPROVEMENT", 300, 20.0, [-1.0, 9.0], 4.0)))

    def test_a_comparison_made_against_another_champion_is_stale(self):
        self.assertIn("CHAMPION_UNCHANGED", self.blocked(("fusion-challenger-001", "fusion-challenger-002", "VALIDATED_IMPROVEMENT", 300, 20.0, [1, 9], 5.0)))

    def test_no_independent_verdict_means_no_promotion(self):
        self.assertIn("INDEPENDENT_VERDICT_PRESENT", self.blocked())


class FullLifecycle(Base):
    def test_experiment_d_promotion_through_fusions_own_lifecycle_to_a_verified_receipt(self):
        lab = self.lab
        central = lab.home / "central-lab" / "state" / "ledger.db"
        central_before = sha_file(central)
        frozen = lab.fusion.db.execute("SELECT params FROM fusion_policies WHERE policy_id='frozen_baseline@1'").fetchone()[0]
        out = self.promote_cand1()
        self.assertEqual(out["receipts"]["verified"], 1)
        # Fusion actually adopted it: the receiver judged and consumed the request, the primary pointer moved, and its next decision used the promoted policy
        rid = lab.requests()[0].stem
        self.assertEqual(H.RC.state(lab.fusion.db, rid), "CONSUMED")
        self.assertEqual(lab.fusion.meta("primary_portfolio_id"), "fusion-challenger-001")
        self.assertEqual(lab.fusion.meta("previous_primary_portfolio_id"), "fusion-primary")
        used = lab.fusion.db.execute("SELECT policy_id FROM fusion_decisions WHERE portfolio_id='fusion-challenger-001'").fetchone()[0]
        self.assertEqual(used, "challenger-001@1")
        self.assertEqual(lab.fusion.params(used)["min_edge"], 0.021)
        receipt = q(lab, "SELECT verified,observed FROM pm_receipts WHERE kind='ACTIVATION'")[0]
        self.assertEqual(receipt["verified"], 1)
        self.assertEqual(json.loads(receipt["observed"])["decisions_under_policy"], 1)
        self.assertEqual(H.LC.current(lab.ctl.db, "PC-cand-001"), "MONITORING")
        self.assertEqual(lab.ctl.db.execute("SELECT verdict FROM pm_verdicts WHERE scope='OVERALL' ORDER BY verdict_id DESC").fetchone()[0], "POST_PROMOTION_EVIDENCE_PENDING")
        # nothing that must stay fixed moved
        self.assertEqual(lab.fusion.db.execute("SELECT params FROM fusion_policies WHERE policy_id='frozen_baseline@1'").fetchone()[0], frozen)
        self.assertEqual(sha_file(central), central_before, "Central is never touched by a Fusion promotion")
        self.assertEqual(lab.fusion.db.execute("SELECT policy_id FROM fusion_portfolios WHERE portfolio_id='fusion-frozen-baseline'").fetchone()[0], "frozen_baseline@1")
        # repeated ticks and repeated delivery change nothing
        n = q(lab, "SELECT count(*) n FROM pm_requests")[0]["n"]
        for _ in range(3):
            lab.tick()
            lab.fusion_run()
        self.assertEqual(q(lab, "SELECT count(*) n FROM pm_requests")[0]["n"], n)
        self.assertEqual(len(lab.requests()), 1)
        self.assertEqual(lab.fusion.db.execute("SELECT count(*) FROM fusion_policy_events WHERE event='PROMOTED'").fetchone()[0], 1)

    def test_an_improvement_is_only_verified_with_independent_post_promotion_evidence_and_no_human_hand(self):
        lab = self.lab
        self.promote_cand1()
        lab.set_reports(("fusion-challenger-001", "fusion-primary", "VALIDATED_IMPROVEMENT", 330, 20.0, [1, 9], 5.0))
        lab.tick()
        self.assertEqual(self.overall(), "POST_PROMOTION_EVIDENCE_PENDING", "30 post-promotion matched decisions are not enough: only decisions made after the promotion count")
        lab.set_reports(("fusion-challenger-001", "fusion-primary", "VALIDATED_IMPROVEMENT", 440, 20.0, [1, 9], 5.0))
        lab.record_human = lab.ctl.record_intervention("MANUAL_CONFIGURATION", "an operator edited a threshold by hand", ref="PC-cand-001")
        lab.tick()
        self.assertEqual(self.overall(), "POST_PROMOTION_EVIDENCE_PENDING", "a recorded human intervention prevents an autonomous claim")
        self.setUp()
        self.promote_cand1()
        self.lab.set_reports(("fusion-challenger-001", "fusion-primary", "VALIDATED_IMPROVEMENT", 440, 20.0, [1, 9], 5.0))
        self.lab.tick()
        self.assertEqual(self.overall(), "VERIFIED_AUTONOMOUS_IMPROVEMENT")
        self.lab.set_reports(("fusion-challenger-001", "fusion-primary", "COMPARABLE", 440, 20.0, [-1, 2], 0.5))
        self.lab.tick()
        self.assertEqual(self.overall(), "NO_MEASURABLE_IMPROVEMENT")

    def overall(self):
        return self.lab.ctl.db.execute("SELECT verdict FROM pm_verdicts WHERE scope='OVERALL' ORDER BY verdict_id DESC").fetchone()[0]

    def test_experiment_e_deterioration_is_detected_independently_and_the_previous_champion_restored(self):
        lab = self.lab
        self.promote_cand1()
        lab.set_reports(("fusion-challenger-001", "fusion-primary", "FUSION_UNDERPERFORMING", 320, 3.0, [-9, -1], -5.0))
        lab.tick()
        self.assertEqual([r for r in lab.requests() if r.stem.startswith("R-")], [], "20 post-promotion matched decisions are below the monitoring minimum: an ordinary bad stretch is not a rollback")
        lab.set_reports(("fusion-challenger-001", "fusion-primary", "FUSION_UNDERPERFORMING", 345, 6.0, [-9, -1], -5.0))
        lab.tick()
        rb = [r for r in lab.requests() if r.stem.startswith("R-")]
        self.assertEqual(len(rb), 1)
        self.assertEqual(json.loads(rb[0].read_text())["reason"], "PERFORMANCE_DETERIORATION")
        self.assertEqual(H.LC.current(lab.ctl.db, "PC-cand-001"), "DETERIORATION_DETECTED")
        out = lab.fusion_run()
        self.assertEqual(out["rollbacks"], [(rb[0].stem, "RESTORED")])
        # Fusion's actual behaviour after the rollback matches the restored policy, not a status field
        self.assertEqual(lab.fusion.meta("primary_portfolio_id"), "fusion-primary")
        rec = lab.fusion_decides("fusion-primary", slot=101)
        self.assertEqual(rec["policy_id"], "primary@1")
        lab.tick()
        self.assertEqual(H.LC.current(lab.ctl.db, "PC-cand-001"), "ROLLED_BACK")
        self.assertEqual(self.overall(), "AUTOMATIC_ROLLBACK_COMPLETED")
        # the failed policy is preserved and the failure is explained and routed to follow-up research
        self.assertIsNotNone(lab.fusion.db.execute("SELECT 1 FROM fusion_policies WHERE policy_id='challenger-001@1'").fetchone())
        f = q(lab, "SELECT classification,follow_up FROM pm_failures WHERE candidate_id='PC-cand-001'")[0]
        self.assertEqual((f["classification"], f["follow_up"]), ("POST_PROMOTION_REGRESSION", "REGIME_SPECIFIC_INVESTIGATION"))
        # a bounded cooldown stops a second promotion from oscillating straight back in
        self.assertGreater(lab.ctl.cooldown_until(), lab.clock())
        lab.set_reports(("fusion-challenger-002", "fusion-primary", "VALIDATED_IMPROVEMENT", 300, 20.0, [1, 9], 5.0))
        lab.tick()
        self.assertEqual([r for r in lab.requests() if r.stem.startswith("A-")][1:], [])
        blocked = {r["requirement"] for r in json.loads(q(lab, "SELECT body FROM pm_checks WHERE subject='PC-cand-002' AND verdict='GATE_BLOCKED' ORDER BY check_id DESC")[0]["body"]) if not r["passed"]}
        self.assertIn("NOT_IN_COOLDOWN", blocked)

    def test_hard_safety_failures_roll_back_without_waiting_for_statistics(self):
        lab = self.lab
        self.promote_cand1()
        fs = FV.state(lab.paths if hasattr(lab, "paths") else lab.ctl.paths)
        with mock.patch.object(FV, "decisions_since", return_value=[dict(decision_id="x", policy_id="challenger-001@1", slot=1, decided_ms=1, action="TRADE", leverage=25, margin_usd=500.0)]):
            with H.DB.tx(lab.ctl.db):
                out = lab.ctl.monitor(fs, {}, lab.ctl.mode())
        self.assertEqual(out["safety"], ["LEVERAGE_LIMIT_VIOLATION"])
        reasons = {json.loads(r.read_text())["reason"] for r in lab.requests() if r.stem.startswith("R-")}
        self.assertEqual(reasons, {"LEVERAGE_LIMIT_VIOLATION"})

    def test_a_policy_that_does_not_match_its_bundle_is_a_safety_failure(self):
        import copy
        lab = self.lab
        self.promote_cand1()
        fs = copy.deepcopy(FV.state(lab.ctl.paths))
        pol = fs["portfolios"][fs["primary"]]["policy_id"]
        fs["policies"][pol]["params"]["risk_aversion"] = 2.9                         # something changed the stored policy after promotion
        with H.DB.tx(lab.ctl.db):
            out = lab.ctl.monitor(fs, {}, lab.ctl.mode())
        self.assertIn(out["safety"][0], ("UNAUTHORIZED_POLICY_CHANGE", "INVALID_POLICY_DIGEST"))

    def test_rollback_requests_stop_when_the_mode_forbids_them(self):
        lab = self.lab
        self.promote_cand1()
        lab.ctl.set_mode("SHADOW_ONLY", "t", "pause rollbacks")
        lab.set_reports(("fusion-challenger-001", "fusion-primary", "FUSION_UNDERPERFORMING", 345, 6.0, [-9, -1], -5.0))
        lab.tick()
        self.assertEqual([r for r in lab.requests() if r.stem.startswith("R-")], [])
        self.assertTrue(q(lab, "SELECT 1 FROM pm_incidents WHERE kind='rollback_needed_but_not_permitted'"))


class IneffectiveCorrection(Base):
    def test_experiment_c_a_threshold_change_that_changes_no_decision_gets_an_explicit_diagnosis(self):
        lab = self.lab
        inbox = lab.home / "jev-lab" / "research" / "runtime" / "decision-evaluation" / "research-inbox"
        inbox.mkdir(parents=True)
        pid = "C-ineffective0001"
        doc = dict(proposal_id=pid, inbox_version=1, changes={"min_edge": [0.02, 0.016]}, question_id="Q1", independent_opportunities=7, diagnosis="threshold too high", status="OPEN")
        (inbox / f"{pid}.json").write_text(json.dumps(doc))
        effect = dict(verdict="INEFFECTIVE", decisions=12, by_classification={"NO_EFFECT": 12}, examples=[dict(classification="NO_EFFECT", explanation="negative expected value still blocks", first_blocker="negative_expected_value")])
        with H.FD.tx(lab.fusion.db):
            CR.event(lab.fusion.db, lab.clock(), pid, "DISCOVERED", None, None, "f")
            CR.event(lab.fusion.db, lab.clock(), pid, "REJECTED_WITH_REASON", "the change would not alter any of Fusion's 12 recorded decisions", dict(evidence=dict(effect=effect)), "f")
        lab.ctl.set_mode("SHADOW_ONLY", "t", "r")
        lab.tick()
        cid = "PC-" + pid
        self.assertEqual(H.LC.current(lab.ctl.db, cid), "HISTORICAL_REJECTED")
        f = q(lab, "SELECT classification,analysis,follow_up FROM pm_failures WHERE candidate_id=?", cid)[0]
        self.assertEqual((f["classification"], f["follow_up"]), ("NO_BEHAVIORAL_EFFECT", "MODIFIED_CANDIDATE"))
        a = json.loads(f["analysis"])
        self.assertFalse(a["did_it_change_behaviour"])
        self.assertIn("negative_expected_value", a["still_blocking"])
        self.assertEqual(a["decisions_examined"], 12)
        self.assertEqual(lab.requests(), [])
        self.assertEqual(self.lab.ctl.db.execute("SELECT verdict FROM pm_verdicts WHERE scope=?", (cid,)).fetchone()[0], "CORRECTION_REJECTED")

    def test_the_retry_budget_stops_endless_variations_of_one_mutation(self):
        lab = self.lab
        db = lab.ctl.db
        fam = "f" * 16
        with H.DB.tx(db):
            for i in range(3):
                db.execute("INSERT INTO pm_candidates VALUES(?,NULL,'MINIMUM_EDGE','fusion-lab','FUSION_PAPER_ONLY','{}','p',NULL,'AUTONOMOUS',?,NULL,1)", (f"PC-r{i}", fam))
            for i in range(2):
                FAIL._record(db, 5, lab.ctl.proto, f"PC-r{i}", "FAILED_WALK_FORWARD", {}, "MODIFIED_CANDIDATE", family=fam)
            FAIL._record(db, 6, lab.ctl.proto, "PC-r2", "FAILED_WALK_FORWARD", {}, "MODIFIED_CANDIDATE", family=fam)
        self.assertEqual(db.execute("SELECT follow_up FROM pm_failures WHERE candidate_id='PC-r2'").fetchone()[0], "STOP_RESEARCH")

    def test_unsupported_candidate_types_are_recorded_blockers(self):
        lab = self.lab
        lab.ctl.set_mode("SHADOW_ONLY", "t", "r")
        inbox = lab.home / "jev-lab" / "research" / "runtime" / "decision-evaluation" / "research-inbox"
        inbox.mkdir(parents=True)
        self.assertIn("ENTRY_TIMING", __import__("promotionlab.routing", fromlist=["x"]).supported_types()[1])


class Resilience(unittest.TestCase):
    def test_an_unreadable_or_missing_fusion_never_crashes_and_is_reported(self):
        lab = H.Lab()
        self.addCleanup(lab.close)
        lab.fusion.db.close()
        (lab.home / "fusion-lab" / "state" / "fusion.db").write_bytes(b"garbage")
        for ext in ("-wal", "-shm"):
            p = lab.home / "fusion-lab" / "state" / ("fusion.db" + ext)
            if p.exists():
                p.unlink()
        out = lab.tick()
        self.assertIsNone(out.get("error"))
        self.assertTrue(q(lab, "SELECT 1 FROM pm_incidents WHERE kind='fusion_unreadable'"))
        self.assertTrue((lab.home / "jev-lab" / "research" / "runtime" / "promotion" / "manifest.json").is_file())


class Publication(Base):
    def test_sections_manifest_and_plain_language_answer(self):
        lab = self.lab
        self.promote_cand1()
        d = lab.home / "jev-lab" / "research" / "runtime" / "promotion"
        manifest = json.loads((d / "manifest.json").read_text())["data"]
        self.assertEqual(sorted(manifest["files"]), sorted(f"{n}.json" for n in ("summary", "health", "knowledge", "candidates", "evidence", "champions", "rollbacks", "lineage", "improvement", "audit", "integrity")))
        for name, sha in manifest["files"].items():
            self.assertEqual(hashlib.sha256((d / name).read_bytes()).hexdigest(), sha)
        s = json.loads((d / "summary.json").read_text())["data"]
        self.assertEqual((s["mode"], s["automatic_promotion_status"], s["champion"], s["previous_champion"], s["frozen_benchmark"]), ("AUTOMATIC_PAPER_PROMOTION", "ENABLED", "challenger-001@1", "primary@1", "frozen_baseline@1"))
        self.assertIn("not yet enough independent post-promotion evidence", s["plain_language"])
        self.assertTrue(any("16 prospective weeks" in x for x in s["limitations"]))
        k = json.loads((d / "knowledge.json").read_text())["data"]["producers"]
        self.assertEqual({p["producer"]: p["connection"] for p in k}["fusion"], "CONNECTED_AND_CONSUMED")
        self.assertEqual({p["producer"]: p["connection"] for p in k}["analytical-models"], "DISCONNECTED")
        ch = json.loads((d / "champions.json").read_text())["data"]
        self.assertEqual(ch["current"]["policy"]["policy_id"], "challenger-001@1")
        self.assertEqual(ch["frozen"]["policy"]["policy_id"], "frozen_baseline@1")
        self.assertTrue(ch["bundles"][0]["receipt"]["verified"])
        lin = json.loads((d / "lineage.json").read_text())["data"]["items"]
        self.assertEqual([t["state"] for t in lin[0]["transitions"]][-1], "MONITORING")
        self.assertFalse((d / "requests" / "x").exists())
        blob = "".join((d / n).read_text() for n in manifest["files"])
        for forbidden in ("api_key", "password", "secret", "/etc/jev"):
            self.assertNotIn(forbidden, blob.lower())

    def test_an_empty_controller_publishes_an_explicit_no_change_state(self):
        lab = H.Lab(with_candidates=0)
        self.addCleanup(lab.close)
        lab.tick()
        s = json.loads((lab.home / "jev-lab" / "research" / "runtime" / "promotion" / "summary.json").read_text())["data"]
        self.assertEqual(s["overall_verdict"], "NO_AUTONOMOUS_CHANGE")
        self.assertEqual(s["candidates_by_state"], {})


if __name__ == "__main__":
    unittest.main()
