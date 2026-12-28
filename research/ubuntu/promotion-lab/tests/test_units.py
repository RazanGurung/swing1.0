import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from promotionlab import bundles as BUN
from promotionlab import db as DB
from promotionlab import evidence as EVD
from promotionlab import intake as IN
from promotionlab import lifecycle as LC
from promotionlab import routing
from promotionlab.config import PROTOCOL_FILE, Paths, ProtocolError, digest, load_protocol

PROTO, PSHA = load_protocol()
FUSION_PROTO = json.loads((Path(__file__).resolve().parents[2] / "fusion-lab" / "protocols" / "protocol_v1.json").read_text())


class Protocol(unittest.TestCase):
    def variant(self, mutate):
        p = json.loads(PROTOCOL_FILE.read_text())
        mutate(p)
        d = Path(tempfile.mkdtemp())
        f = d / "p.json"
        f.write_text(json.dumps(p))
        self.addCleanup(shutil.rmtree, d, True)
        return f

    def test_the_shipped_protocol_never_undercuts_fusion(self):
        for k, (lo, hi) in PROTO["bundle"]["allowed_parameters"].items():
            flo, fhi = FUSION_PROTO["learning"]["bounds"][k]
            self.assertTrue(flo <= lo and hi <= fhi, k)
        self.assertEqual(PROTO["bundle"]["max_step_fraction"], FUSION_PROTO["learning"]["max_step_fraction"])
        self.assertGreaterEqual(PROTO["promotion"]["min_matched"], FUSION_PROTO["learning"]["promotion_min_matched"])
        self.assertGreaterEqual(PROTO["promotion"]["min_prospective_weeks"], FUSION_PROTO["learning"]["promotion_min_weeks"])
        self.assertGreaterEqual(PROTO["monitoring"]["min_post_promotion_matched"], FUSION_PROTO["learning"]["rollback_min_matched"])

    def test_weakened_protocols_are_refused(self):
        weaken = [lambda p: p["promotion"].update(min_matched=50), lambda p: p["promotion"].update(min_prospective_weeks=8), lambda p: p["promotion"].update(required_conclusion="COMPARABLE"),
                  lambda p: p["hard_limits"].update(max_leverage=25), lambda p: p["hard_limits"].update(real_trading=True), lambda p: p["hard_limits"].update(default_mode="AUTOMATIC_PAPER_PROMOTION"),
                  lambda p: p["monitoring"].update(min_post_promotion_matched=5), lambda p: p["promotion"].update(request_validity_hours=72),
                  lambda p: p["mode_permissions"]["SHADOW_ONLY"].update(authorise=True), lambda p: p["hard_limits"].update(track_a_protected=False)]
        for i, w in enumerate(weaken):
            with self.assertRaises(ProtocolError, msg=f"weakening {i}"):
                load_protocol(self.variant(w))


class Evidence(unittest.TestCase):
    def dims(self, cls, **kw):
        base = dict(flags=(), independent=0, execution="COMPLETE", availability="CONFIRMED", downstream="VERIFIED", validated=False)
        base.update(kw)
        return EVD.dimensions(cls, protocol=PROTO, **base)

    def test_historical_evidence_never_supports_a_paper_promotion(self):
        for cls in ("SYNTHETIC", "HISTORICAL_ESTIMATE", "HISTORICAL_RECONSTRUCTION", "HISTORICAL_EXECUTION_SIMULATION", "HISTORICAL_WALK_FORWARD", "HISTORICAL_HOLDOUT"):
            perm, why = EVD.permission(cls, self.dims(cls, independent=500, validated=True))
            self.assertEqual(perm["PAPER_PROMOTION"], "NO", cls)
            self.assertEqual(perm["DIAGNOSTIC"], "YES")

    def test_synthetic_evidence_serves_test_fixtures_only(self):
        self.assertEqual(EVD.permission("SYNTHETIC", self.dims("SYNTHETIC"))[0]["CHALLENGER_GENERATION"], "NO")
        self.assertEqual(EVD.permission("SYNTHETIC", self.dims("SYNTHETIC", independent=10), fixture=True)[0]["CHALLENGER_GENERATION"], "YES")

    def test_prospective_evidence_needs_independent_validation_and_a_real_sample(self):
        self.assertEqual(EVD.permission("PROSPECTIVE_SHADOW", self.dims("PROSPECTIVE_SHADOW", independent=300))[0]["PAPER_PROMOTION"], "NO")
        self.assertEqual(EVD.permission("PROSPECTIVE_SHADOW", self.dims("PROSPECTIVE_SHADOW", independent=60, validated=True))[0]["PAPER_PROMOTION"], "NO")
        self.assertEqual(EVD.permission("PROSPECTIVE_SHADOW", self.dims("PROSPECTIVE_SHADOW", independent=300, validated=True))[0]["PAPER_PROMOTION"], "YES")

    def test_one_weak_dimension_is_not_hidden_by_a_strong_label(self):
        for kw in (dict(downstream="UNKNOWN"), dict(execution="PARTIAL"), dict(flags=("PATH_COVERAGE_GAP",))):
            perm, why = EVD.permission("INDEPENDENTLY_VALIDATED", self.dims("INDEPENDENTLY_VALIDATED", independent=300, validated=True, **kw))
            self.assertEqual(perm["PAPER_PROMOTION"], "NO", kw)
            self.assertNotEqual(perm["CHALLENGER_GENERATION"], "YES", kw)

    def test_every_blocking_flag_in_the_brief_is_blocking(self):
        for flag in PROTO["evidence"]["blocking_flags"]:
            d = self.dims("PROSPECTIVE_SHADOW", independent=300, validated=True, flags=(flag,))
            self.assertEqual(d["data_quality"], "FLAGGED", flag)
            self.assertEqual(EVD.permission("PROSPECTIVE_SHADOW", d)[0]["PAPER_PROMOTION"], "NO", flag)
        self.assertEqual(len(PROTO["evidence"]["blocking_flags"]), 10)

    def test_a_derived_finding_never_claims_a_stronger_class_than_its_inputs(self):
        self.assertFalse(EVD.claim_allowed("INDEPENDENTLY_VALIDATED", ["HISTORICAL_ESTIMATE", "PROSPECTIVE_SHADOW"]))
        self.assertTrue(EVD.claim_allowed("HISTORICAL_ESTIMATE", ["HISTORICAL_ESTIMATE", "PROSPECTIVE_SHADOW"]))
        self.assertEqual(EVD.normalise("PROSPECTIVE_SHADOW_EXECUTION", provenance="HISTORICAL_RECONSTRUCTION"), "HISTORICAL_RECONSTRUCTION")
        self.assertEqual(EVD.normalise("something unknown"), "HISTORICAL_ESTIMATE")

    def test_scenarios_never_inflate_independent_counts(self):
        opps = [dict(opportunity_id=EVD.opportunity_id("ETH", 1000), decision_cutoff=1000)] * 366
        self.assertEqual(EVD.effective_independent(opps), (1, 1))
        btc_eth_same_bar = [dict(opportunity_id=EVD.opportunity_id("ETH", 14_400_000 * 5), decision_cutoff=14_400_000 * 5), dict(opportunity_id=EVD.opportunity_id("BTC", 14_400_000 * 5 + 60_000), decision_cutoff=14_400_000 * 5 + 60_000)]
        self.assertEqual(EVD.effective_independent(btc_eth_same_bar), (2, 1), "BTC and ETH in one 4h bar are two opportunities but one screening cluster")


class Bundles(unittest.TestCase):
    base = FUSION_PROTO["policies"]["primary@1"]

    def build(self, **over):
        return BUN.build(PROTO, "cand-001", "challenger-001@1", self.base, dict(self.base, **over), version=1, parent_version=None, rollback_version=0)

    def test_a_bounded_numeric_change_builds_a_valid_digest_bound_bundle(self):
        b = self.build(min_edge=0.024)
        self.assertEqual(b["maximum_leverage"], 20)
        self.assertFalse(b["real_trading"])
        self.assertTrue(BUN.validate(PROTO, b, self.base, dict(self.base, min_edge=0.024)))
        self.assertEqual(b["params_digest"], BUN.params_digest(dict(self.base, min_edge=0.024)))

    def test_everything_outside_the_predeclared_numeric_surface_is_refused(self):
        bad = [dict(fixed_leverage=25), dict(fixed_leverage=1), dict(exit="hybrid"), dict(use_regime=False), dict(dd_pause_at=0.5), dict(min_edge=0.09), dict(min_edge=0.04), dict(min_edge=float("nan")),
               dict(min_edge=True), dict(min_edge="0.02"), dict(surprise=1.0), dict()]
        for over in bad:
            with self.assertRaises(BUN.BundleError, msg=str(over)):
                self.build(**over)
        removed = {k: v for k, v in self.base.items() if k != "min_edge"}
        with self.assertRaises(BUN.BundleError):
            BUN.check_changes(PROTO, self.base, removed)

    def test_tampering_with_a_bundle_is_detected(self):
        b = self.build(min_edge=0.024)
        for k, v in (("maximum_leverage", 25), ("real_trading", True), ("scope", "CENTRAL"), ("changes", {"min_edge": [0.02, 0.059]}), ("version", 9)):
            t = dict(b)
            t[k] = v
            with self.assertRaises(BUN.BundleError, msg=k):
                BUN.validate(PROTO, t)
        t = dict(b, extra="code")
        with self.assertRaises(BUN.BundleError):
            BUN.validate(PROTO, t)
        with self.assertRaises(BUN.BundleError):
            BUN.loads("{not json")


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.db = DB.migrate(DB.open_db(":memory:" if False else Path(tempfile.mkdtemp()) / "t.db"), 1)
        self.db.execute("INSERT INTO pm_candidates VALUES('c',NULL,'MINIMUM_EDGE','fusion-lab','FUSION_PAPER_ONLY','{}','p',NULL,'AUTONOMOUS','f',NULL,1)")

    def test_transitions_are_ordered_idempotent_and_never_skip(self):
        self.assertTrue(LC.transition(self.db, 1, "c", "DISCOVERED", "t", "x", "a"))
        self.assertFalse(LC.transition(self.db, 2, "c", "DISCOVERED", "t", "x", "a"))
        with self.assertRaises(ValueError):
            LC.transition(self.db, 3, "c", "PAPER_ACTIVE", "t", "skipping", "b")
        self.assertTrue(LC.transition(self.db, 3, "c", "EVIDENCE_SCREENING", "t", "x", "b"))
        self.assertEqual(LC.current(self.db, "c"), "EVIDENCE_SCREENING")
        self.assertEqual([t["to_state"] for t in LC.history(self.db, "c")], ["DISCOVERED", "EVIDENCE_SCREENING"])

    def test_the_ledger_is_append_only(self):
        LC.transition(self.db, 1, "c", "DISCOVERED", "t", "x", "a")
        for sql in ("UPDATE pm_transitions SET reason='y'", "DELETE FROM pm_transitions", "UPDATE pm_candidates SET category='x'", "DELETE FROM pm_candidates"):
            with self.assertRaises(sqlite3.DatabaseError, msg=sql):
                self.db.execute(sql)

    def test_every_state_in_the_brief_exists(self):
        for s in ("DISCOVERED", "EVIDENCE_SCREENING", "INELIGIBLE", "DUPLICATE", "RESEARCH_ONLY", "CANDIDATE_CREATED", "HISTORICAL_SCREENING", "HISTORICAL_REJECTED", "WALK_FORWARD_TESTING", "WALK_FORWARD_REJECTED",
                  "HOLDOUT_TESTING", "HOLDOUT_REJECTED", "AWAITING_PROSPECTIVE_SHADOW", "PROSPECTIVE_SHADOW_RUNNING", "INSUFFICIENT_EVIDENCE", "INDEPENDENT_REVIEW", "REVIEW_REJECTED", "PROMOTION_ELIGIBLE",
                  "PAPER_CANARY", "PAPER_ACTIVE", "MONITORING", "DETERIORATION_DETECTED", "ROLLED_BACK", "RETIRED"):
            self.assertIn(s, LC.STATES)


class Routing(unittest.TestCase):
    def test_unsupported_types_are_blockers_not_silent_parameter_changes(self):
        for cat in ("MODEL_WEIGHTING", "ENTRY_TIMING", "EXIT_TIMING", "LEVERAGE_SELECTION", "LIQUIDITY_EXECUTION", "REGIME_RELIABILITY"):
            r = routing.route(cat)
            self.assertFalse(r["supported"], cat)
            self.assertEqual(r["blocker"], "NO_FUSION_RECEIVER")
        self.assertEqual(routing.route("telepathy")["blocker"], "UNSUPPORTED_CANDIDATE_TYPE")
        sup, unsup = routing.supported_types()
        self.assertIn("MINIMUM_EDGE", sup)
        self.assertNotIn("LEVERAGE_SELECTION", sup)

    def test_parameter_categories(self):
        self.assertEqual(routing.category_of({"min_edge": [0.02, 0.024]}), "MINIMUM_EDGE")
        self.assertEqual(routing.category_of({"min_edge": [0.02, 0.024], "risk_aversion": [1, 1.1]}), "MULTI_CATEGORY")
        self.assertIsNone(routing.category_of({"mystery": [1, 2]}))


class DepthBridge(unittest.TestCase):
    """Experiments A and B: the real bridge.sqlite layout, sanitised numbers from the brief."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.paths = Paths(self.tmp / "promotion-lab", self.tmp)
        self.paths.bridge_db.parent.mkdir(parents=True)
        db = sqlite3.connect(self.paths.bridge_db)
        db.executescript("create table snapshots(id text primary key,at integer,summary text,stats text);create table ticks(at integer primary key,snapshot_id text,examples integer,excluded integer);")
        audit = [dict(asset="BTC", target=1_700_000_000_000, n=368, eligible=False, reason="partial_or_unconfirmed"),
                 dict(asset="ETH", target=1_700_000_000_000, n=366, eligible=True, known_ms=1_700_100_000_000, oid="opp-eth", original=346, digest="d" * 64)]
        db.execute("insert into snapshots values(?,?,?,?)", ("snap1", 1, json.dumps(dict(mode="HISTORICAL_SHADOW_ONLY", prospective=0, promotion=False, audit=audit)), "{}"))
        db.execute("insert into ticks values(?,?,?,?)", (2, "snap1", 346, 368))
        db.commit()
        db.close()
        self.db = DB.migrate(DB.open_db(self.tmp / "p.db"), 1)

    def ingest(self):
        f, s = IN.depth_bridge(self.paths)
        with DB.tx(self.db):
            return f, s, IN.ingest(self.db, 10, PROTO, f)

    def test_experiment_a_eth_366_scenarios_are_one_historical_opportunity_and_never_promotable(self):
        f, s, counts = self.ingest()
        eth = next(x for x in f if x["asset"] == "ETH")
        self.assertEqual((eth["independent_count"], len(eth["opportunities"]), eth["opportunities"][0]["scenarios"]), (1, 1, 366))
        self.assertIn("346 original-direction", " ".join(eth["limitations"]))
        self.assertIn("20 controls", " ".join(eth["limitations"]))
        fid = self.db.execute("SELECT finding_id FROM pm_findings WHERE asset='ETH'").fetchone()[0]
        perm = json.loads(self.db.execute("SELECT permitted FROM pm_evidence WHERE finding_id=?", (fid,)).fetchone()[0])["permitted"]
        self.assertEqual(perm["PAPER_PROMOTION"], "NO")
        self.assertNotEqual(perm["CHALLENGER_GENERATION"], "YES", "downstream feasibility is unverified")
        self.assertEqual(self.db.execute("SELECT count(*) FROM pm_findings WHERE evidence_class IN ('PROSPECTIVE_SHADOW','PROSPECTIVE_PAPER','INDEPENDENTLY_VALIDATED')").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM pm_candidates").fetchone()[0], 0)

    def test_experiment_b_btc_368_incomplete_scenarios_count_as_nothing(self):
        f, s, counts = self.ingest()
        btc = next(x for x in f if x["asset"] == "BTC")
        self.assertEqual(btc["independent_count"], 0)
        self.assertIn("PATH_COVERAGE_GAP", btc["flags"])
        fid = self.db.execute("SELECT finding_id FROM pm_findings WHERE asset='BTC'").fetchone()[0]
        self.assertEqual(self.db.execute("SELECT status FROM pm_finding_status WHERE finding_id=? ORDER BY event_id DESC", (fid,)).fetchone()[0], "QUARANTINED")
        self.assertEqual(self.db.execute("SELECT count(DISTINCT opportunity_id) FROM pm_finding_opps WHERE role='COUNTED'").fetchone()[0], 1)
        self.assertEqual(self.db.execute("SELECT role FROM pm_finding_opps o JOIN pm_findings f ON f.finding_id=o.finding_id WHERE f.asset='BTC'").fetchone()[0], "EXCLUDED")

    def test_intake_is_idempotent_and_a_changed_record_supersedes(self):
        self.ingest()
        n = self.db.execute("SELECT count(*) FROM pm_findings").fetchone()[0]
        f, s, counts = self.ingest()
        self.assertEqual((counts["new"], self.db.execute("SELECT count(*) FROM pm_findings").fetchone()[0]), (0, n))
        f[0]["source_digest"] = "changed"
        with DB.tx(self.db):
            c = IN.ingest(self.db, 11, PROTO, [f[0]])
        self.assertEqual(c["revisions"], 1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM pm_finding_status WHERE status='SUPERSEDED'").fetchone()[0], 1)

    def test_an_absent_or_unreadable_source_is_reported_not_hidden(self):
        self.paths.bridge_db.write_bytes(b"not a database")
        f, s = IN.depth_bridge(self.paths)
        self.assertEqual((f, s["state"]), ([], IN.UNREADABLE))
        self.paths.bridge_db.unlink()
        self.assertEqual(IN.depth_bridge(self.paths)[1]["state"], IN.ABSENT)

    def test_the_depth_source_is_never_written(self):
        before = self.paths.bridge_db.read_bytes()
        self.ingest()
        self.assertEqual(self.paths.bridge_db.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
