import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evo_harness import EvoLab, FD  # noqa: E402

import correction as FC  # noqa: E402  (fusion-lab)
from promotionlab.evolution import store as ST  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.lab = EvoLab()

    def tearDown(self):
        self.lab.close()

    def disp(self):
        return {fid: r["disposition"] for fid, r in self.lab.latest().items()}

    def count(self, table):
        return self.lab.ctl.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

    def fusion_consumes(self, dt=10):
        self.lab.fusion.paths.evolution_inbox_dir = self.lab.ctl.paths.evolution_inbox
        self.lab.clock.advance(dt)
        with FD.tx(self.lab.fusion.db):
            return FC.consume(self.lab.fusion, self.lab.clock())

    def fusion_rejects(self, proposal_id, why="the change would not alter any of Fusion's recorded decisions"):
        effect = dict(verdict="INEFFECTIVE", decisions=160, by_classification={"NO_DECISION_EFFECT": 150, "PARTIAL_DECISION_EFFECT": 10},
                      examples=[dict(asset="BTC", classification="PARTIAL_DECISION_EFFECT", decision_id="D-x", explanation="the expected net return stays non-positive", reason="EDGE_DOES_NOT_COVER_COSTS")])
        self.lab.clock.advance(10)
        with FD.tx(self.lab.fusion.db):
            self.lab.fusion.db.execute("INSERT INTO fusion_proposal_events(proposal_id,state,at_ms,reason,body,source_ref) VALUES(?,?,?,?,?,?)",
                                       (proposal_id, "REJECTED_WITH_REASON", self.lab.clock(), why, json.dumps(dict(canonical=dict(proposal_id=proposal_id), evidence=dict(effect=effect))), "x"))


class AuditedFailures(Base):
    """The audited situation: 12 rejected proposals, 12 diagnosed failures, 12 MODIFIED_CANDIDATE recommendations, 0 follow-ups."""

    def test_the_fixture_reproduces_the_audit(self):
        self.lab.rejected_proposals()
        self.lab.calibrated_world(26, settled=False)
        self.lab.set_mode("OBSERVE_ONLY")
        out = self.lab.tick()
        self.assertEqual(out["failures"]["recorded"], 12)
        rows = self.lab.ctl.db.execute("SELECT classification, follow_up, follow_up_ref FROM pm_failures").fetchall()
        self.assertEqual({(r[0], r[1], r[2]) for r in rows}, {("NO_BEHAVIORAL_EFFECT", "MODIFIED_CANDIDATE", None)})

    def test_every_failure_gets_a_disposition_and_twelve_redundant_experiments_are_not_created(self):
        self.lab.rejected_proposals()
        self.lab.calibrated_world(26, settled=False)
        out = self.lab.tick()["evolution"]
        d = self.disp()
        self.assertEqual(len(d), 12)                                           # every failure is resolved
        self.assertEqual(out["groups"], 1)                                     # twelve proposals, one underlying problem
        self.assertEqual(sorted(d.values()).count("DUPLICATE_PROPOSAL"), 9)    # three distinct changes: 5+4+3 proposals
        self.assertEqual(sorted(d.values()).count("COVERED_BY_GROUP"), 2)
        self.assertEqual(sorted(d.values()).count("COLLECT_MORE_EVIDENCE"), 1)
        self.assertEqual(out["generated"], 0)
        self.assertEqual(self.count("ev_proposals"), 0)
        self.assertEqual(list(self.lab.ctl.paths.evolution_inbox.glob("*.json")), [])

    def test_the_diagnosis_names_the_remaining_blocker_and_what_is_missing(self):
        self.lab.rejected_proposals()
        self.lab.calibrated_world(26, settled=False)
        self.lab.tick()
        diag = json.loads(self.lab.ctl.db.execute("SELECT diagnosis FROM ev_groups").fetchone()[0])
        self.assertEqual(diag["binding_condition"], "EXPECTED_VALUE_POSITIVE")
        self.assertEqual(diag["root_cause"], "EDGE_ESTIMATION_ERROR")
        for key in ("supporting", "contradicting", "sample_size", "period", "assets", "regimes", "evidence_quality", "competing_explanations", "why_it_may_be_wrong", "needs"):
            self.assertIn(key, diag)
        self.assertTrue(any("settled" in n for n in diag["needs"]))
        self.assertEqual(diag["calibration"]["status"], "INSUFFICIENT_EVIDENCE")          # 26 decisions, none settled: no confident-looking curve

    def test_repeated_passes_record_nothing_twice(self):
        self.lab.rejected_proposals()
        self.lab.calibrated_world(26, settled=False)
        self.lab.tick()
        before = [self.count(t) for t in ("ev_resolutions", "ev_lineage", "ev_events", "ev_groups", "ev_memory")]
        for _ in range(3):
            self.lab.tick(dt=60_000)
        self.assertEqual([self.count(t) for t in ("ev_resolutions", "ev_lineage", "ev_events", "ev_groups", "ev_memory")], before)

    def test_the_failure_records_themselves_are_never_edited(self):
        self.lab.rejected_proposals()
        self.lab.calibrated_world(26, settled=False)
        self.lab.tick()
        with self.assertRaises(Exception):
            self.lab.ctl.db.execute("UPDATE pm_failures SET follow_up_ref='x'")
        self.assertEqual(self.lab.ctl.db.execute("SELECT count(*) FROM pm_failures WHERE follow_up_ref IS NOT NULL").fetchone()[0], 0)


class FollowUpGeneration(Base):
    def prepare(self, mode="SHADOW_ONLY", n=160):
        self.lab.rejected_proposals()
        self.lab.calibrated_world(n, settled=True)
        self.lab.set_mode(mode)
        return self.lab.tick()["evolution"]

    def test_a_justified_alternative_is_generated_once_for_the_whole_group(self):
        out = self.prepare()
        self.assertEqual((out["groups"], out["generated"], out["resolved"]), (1, 1, 12))
        row = self.lab.ctl.db.execute("SELECT * FROM ev_proposals").fetchone()
        doc = json.loads(row["body"])
        self.assertTrue((self.lab.ctl.paths.evolution_inbox / f"{row['proposal_id']}.json").is_file())
        self.assertEqual(set(doc["changes"]), {"calib_slope", "calib_intercept"})         # a different mechanism from the thresholds that failed
        for k, (cur, new) in doc["changes"].items():
            lo, hi = FC.tunable_bounds(self.lab.fusion.proto)[k]
            self.assertTrue(lo <= new <= hi)
        self.assertEqual(doc["max_leverage"], 20)
        canon, errs = FC.normalise(doc, self.lab.fusion.proto, self.lab.clock())
        self.assertEqual(errs, [])
        gen = [r for r in self.lab.resolutions() if r["disposition"] == "GENERATED_CANDIDATE"]
        self.assertEqual(len(gen), 1)
        linked = {r["research_id"] for r in self.lab.resolutions()}
        self.assertEqual(len(linked), 1)                                                   # all twelve failures point at the same research

    def test_the_smallest_defensible_change_is_chosen_and_it_changes_decisions(self):
        self.prepare()
        doc = json.loads(self.lab.ctl.db.execute("SELECT body FROM ev_proposals").fetchone()[0])
        eff = doc["lineage"]["behavioral_effect"]
        self.assertGreaterEqual(eff["changed"], 5)
        self.assertEqual(eff["newly_rejected"], 0)
        ratio = doc["changes"]["calib_slope"][1] / doc["changes"]["calib_slope"][0]
        self.assertLessEqual(abs(ratio - 1), 0.25 + 1e-9)                                  # Fusion's own per-step bound

    def test_observe_only_plans_but_publishes_nothing(self):
        out = self.prepare("OBSERVE_ONLY")
        self.assertEqual((out["generated"], out["planned"]), (0, 1))
        self.assertEqual(self.count("ev_proposals"), 0)
        self.assertEqual(list(self.lab.ctl.paths.evolution_inbox.glob("*.json")), [])
        self.assertIn("PLANNED_CANDIDATE", self.disp().values())

    def test_fusions_own_receiver_accepts_the_proposal_like_any_other(self):
        self.prepare()
        res = self.fusion_consumes()
        self.assertEqual((res["new"], res["accepted"]), (1, 1))

    def test_a_crash_between_commit_and_file_write_is_repaired(self):
        self.prepare()
        pid = self.lab.ctl.db.execute("SELECT proposal_id FROM ev_proposals").fetchone()[0]
        f = self.lab.ctl.paths.evolution_inbox / f"{pid}.json"
        original = f.read_bytes()
        f.unlink()
        self.lab.tick(dt=60_000)
        self.assertEqual(f.read_bytes(), original)                                         # rewritten byte-identically, nothing duplicated
        self.assertEqual(self.count("ev_proposals"), 1)

    def test_the_lineage_and_provenance_are_recorded(self):
        self.prepare()
        db = self.lab.ctl.db
        child = dict(db.execute("SELECT * FROM ev_lineage WHERE generation=1").fetchone())
        root = dict(db.execute("SELECT * FROM ev_lineage WHERE generation=0").fetchone())
        self.assertEqual(child["root_research_id"], root["research_id"])
        self.assertEqual(child["parent_research_id"], root["research_id"])
        self.assertEqual((child["origin"], child["target_engine"], child["evidence_class"]), ("AUTONOMOUS", "FUSION", "HISTORICAL_ESTIMATE"))
        for field in ("research_id", "root_research_id", "candidate_id", "generation", "hypothesis_id", "source_engine", "failure_class", "parameter_digest", "evaluation_protocol", "created_ms", "status", "evidence_class"):
            self.assertIsNotNone(child[field], field)
        prov = ST.provenance_of(db, root["research_id"])
        self.assertEqual(prov["OBSERVATION_RECORDED"], "HISTORICAL_RECONSTRUCTION")
        self.assertEqual(prov["CANDIDATE_GENERATED"], "AUTONOMOUS")

    def test_a_failed_follow_up_becomes_the_next_generation_and_is_not_retried_identically(self):
        self.prepare()
        pid = self.lab.ctl.db.execute("SELECT proposal_id FROM ev_proposals").fetchone()[0]
        self.fusion_consumes()
        self.fusion_rejects(pid)
        self.lab.tick(dt=60_000)
        db = self.lab.ctl.db
        status = ST.status_of(db, db.execute("SELECT research_id FROM ev_proposals").fetchone()[0])
        self.assertEqual(status, "EXPERIMENT_FAILED")
        self.lab.tick(dt=60_000)
        fails = db.execute("SELECT candidate_id FROM pm_failures WHERE candidate_id=?", ("PC-" + pid,)).fetchall()
        self.assertEqual(len(fails), 1)                                                    # Fusion's rejection of the follow-up is itself a recorded failure
        d = {r["failure_id"]: r for r in self.lab.latest().values()}
        mine = db.execute("SELECT failure_id FROM pm_failures WHERE candidate_id=?", ("PC-" + pid,)).fetchone()[0]
        self.assertEqual(d[mine]["disposition"], "STOP_RESEARCH")                          # the same change was already tried and failed: it is remembered, not repeated
        self.assertEqual(self.count("ev_proposals"), 1)
        self.assertTrue(ST.recall(db, "CANDIDATE", dict(db.execute("SELECT parameter_digest FROM ev_lineage WHERE generation=1").fetchone())["parameter_digest"]))

    def test_an_unreadable_fusion_database_defers_instead_of_guessing(self):
        from promotionlab.evolution import followup as FU
        self.lab.rejected_proposals()
        self.lab.calibrated_world(160, settled=True)
        self.lab.ctl.db.execute("INSERT INTO pm_meta(k,v) VALUES('evolution_enabled','0')")       # the kill switch: failures are recorded but not yet investigated
        self.lab.tick()
        self.assertEqual(self.count("ev_resolutions"), 0)
        self.lab.fusion.db.close()
        (self.lab.home / "fusion-lab" / "state" / "fusion.db").write_bytes(b"not a database")
        out = FU.run(self.lab.ctl, "SHADOW_ONLY", kit=FU.kit_for(self.lab.ctl.paths))
        self.assertEqual(out["skipped"], "FUSION_UNAVAILABLE")
        self.assertEqual(set(self.disp().values()), {"WAIT_FOR_DATA_RECOVERY"})                   # deferred, not guessed
        self.assertEqual(self.count("ev_proposals"), 0)


if __name__ == "__main__":
    unittest.main()
