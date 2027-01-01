"""Read-only study ingestion, the five diagnoses, separation of calibration from financial evidence, walk-forward correction evaluation and follow-up experiments. Synthetic studies only."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import FUSION, UBUNTU  # noqa: E402
import study_fixture as SF  # noqa: E402

from promotionlab import db as DB  # noqa: E402
from promotionlab.evolution import findings as FD, studies as SU, studyloop as SL  # noqa: E402
from promotionlab.evolution.reuse import Kit  # noqa: E402

SEALED = SF.FIRST + 60 * SF.WIDTH


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = DB.open_db(self.root / "p.db")
        DB.migrate(self.db, 1)
        self.kit = Kit(FUSION, UBUNTU / "economics-lab")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def study(self, name="v2", **kw):
        rows = SF.make_study(self.root / name, **kw)
        return rows, SU.IntelligenceV2(self.root / name, sealed_from=SEALED)

    def n(self, table):
        return self.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


class Ingestion(Base):
    def test_reads_and_reconciles(self):
        rows, st = self.study()
        self.assertEqual(st.describe()["n"], len(rows))
        self.assertEqual(st.describe()["selection_exposed"], 1)

    def test_tampered_rows_are_rejected(self):
        self.study()
        f = sorted((self.root / "v2").glob("week-*.json"))[2]
        w = json.loads(f.read_text())
        w["rows"][0]["y"] = 1 - w["rows"][0]["y"]
        f.write_text(json.dumps(w))
        with self.assertRaises(SU.StudyRejected):
            SU.IntelligenceV2(self.root / "v2", sealed_from=SEALED)

    def test_summary_that_disagrees_with_rows_is_rejected(self):
        self.study()
        f = self.root / "v2" / "summary.json"
        s = json.loads(f.read_text())
        s["arms"]["full"]["trades"] += 1
        f.write_text(json.dumps(s))
        with self.assertRaises(SU.StudyRejected):
            SU.IntelligenceV2(self.root / "v2", sealed_from=SEALED)

    def test_a_missing_week_is_rejected(self):
        self.study()
        sorted((self.root / "v2").glob("week-*.json"))[-1].unlink()
        with self.assertRaises(SU.StudyRejected):
            SU.IntelligenceV2(self.root / "v2", sealed_from=SEALED)

    def test_holdout_rows_stop_ingestion(self):
        self.study(weeks=8)
        with self.assertRaises(SU.StudyRejected):
            SU.IntelligenceV2(self.root / "v2", sealed_from=SF.FIRST + 3 * SF.WIDTH)

    def test_study_files_are_never_modified(self):
        self.study()
        before = {f.name: f.read_bytes() for f in (self.root / "v2").iterdir()}
        st = SU.IntelligenceV2(self.root / "v2", sealed_from=SEALED)
        SL.run(self.db, 1000, st, self.kit)
        self.assertEqual(before, {f.name: f.read_bytes() for f in (self.root / "v2").iterdir()})
        self.assertEqual(sorted(before), sorted(f.name for f in (self.root / "v2").iterdir()))

    def test_registration_is_idempotent_and_refuses_changed_content(self):
        _, st = self.study()
        with DB.tx(self.db):
            a = SU.register(self.db, 1, st)
            b = SU.register(self.db, 2, st)
        self.assertEqual((a[1], b[1]), (True, False))
        self.assertEqual(self.n("ev_studies"), 1)
        d = st.describe()
        st2 = SU.IntelligenceV2(self.root / "v2", sealed_from=SEALED)
        st2.describe = lambda: dict(d, n=d["n"] + 1)
        with self.assertRaises(SU.StudyChanged):
            with DB.tx(self.db):
                SU.register(self.db, 3, st2)

    def test_registry_is_append_only(self):
        _, st = self.study()
        with DB.tx(self.db):
            SU.register(self.db, 1, st)
        with self.assertRaises(Exception):
            self.db.execute("UPDATE ev_studies SET n=1")

    def test_different_studies_are_never_pooled(self):
        rows, st = self.study()
        _, st2 = self.study("v2b", seed=99)
        a = [dict(r, study_id=st.study_id) for r in st.opportunities()[:5]] + [dict(r, study_id=st2.study_id) for r in st2.opportunities()[:5]]
        with self.assertRaises(SU.StudyPoolingRefused):
            SU.one_study(a)

    def test_two_studies_over_one_population_are_not_independent(self):
        rows, st = self.study()
        SF.make_campaign(self.root / "c1", rows)
        camp = SU.CampaignV1(self.root / "c1", sealed_from=SEALED)
        with DB.tx(self.db):
            SU.register(self.db, 1, st)
            SU.register(self.db, 1, camp)
        self.assertEqual(SU.independence(self.db, st.study_id), [camp.study_id])
        self.assertEqual(camp.describe()["population_digest"], st.describe()["population_digest"])

    def test_campaign_is_calibration_only(self):
        rows, _ = self.study()
        SF.make_campaign(self.root / "c1", rows, sealed_extra=2)
        camp = SU.CampaignV1(self.root / "c1", sealed_from=SF.FIRST + 14 * SF.WIDTH)
        self.assertEqual(camp.describe()["body"]["holdout_batches_refused"], 2)
        rep = SL.run(self.db, 1, camp, self.kit)
        self.assertEqual(rep["problems"], {})
        self.assertIn("calibration", rep["note"])


class Diagnosis(Base):
    def setUp(self):
        super().setUp()
        self.rows, self.st = self.study(weeks=20, eth_loser=True)
        self.opps = self.st.opportunities()
        self.d = FD.diagnose_all(self.opps)

    def test_five_problems_each_with_separate_sections(self):
        self.assertEqual(set(self.d), {"ETH_NEGATIVE_TRADE_VALUE", "WEIGHTING_NO_ACTION_EFFECT", "RISK_CONSULTED_NO_ACTION_EFFECT", "MISSING_INPUT_PENALTY_REMOVAL", "WINRATE_VS_NEGATIVE_RETURN"})
        for f in self.d.values():
            self.assertEqual(f["calibration"]["kind"], "PROBABILITY_AND_DIRECTION")
            self.assertEqual(f["financial"]["kind"], "LEVEL1_SENSITIVITY_NOT_PORTFOLIO")
            for k in ("opportunities", "trades", "independent_trades", "weeks_with_trades"):
                self.assertIn(k, f["counts"])
            self.assertLessEqual(f["counts"]["independent_trades"], f["counts"]["trades"])
            self.assertTrue(f["competing_explanations"] and f["why_this_may_be_wrong"] and f["evidence_needed"])
            self.assertTrue(f["selection_exposed"])
            self.assertEqual(f["evidence_class"], "HISTORICAL_RECONSTRUCTION")

    def test_eth_losses_match_the_rows(self):
        f = self.d["ETH_NEGATIVE_TRADE_VALUE"]
        eth = [r for r in self.opps if r["asset"] == "ETH" and r["arms"]["full"]["lev"] > 0]
        self.assertEqual(f["financial"]["trades"], len(eth))
        self.assertAlmostEqual(f["financial"]["net"], sum(r["arms"]["full"]["low"] for r in eth), 9)
        self.assertLess(f["financial"]["net"], 0)

    def test_weighting_changed_probabilities_but_no_action(self):
        f = self.d["WEIGHTING_NO_ACTION_EFFECT"]
        self.assertGreater(f["calibration"]["probabilities_changed"], 0)
        self.assertEqual(f["financial"]["actions_changed"], 0)
        self.assertEqual(f["root_cause"], "NO_BEHAVIORAL_EFFECT")
        self.assertLess(f["calibration"]["max_abs_change"], 0.001)

    def test_risk_was_consulted_without_changing_actions(self):
        f = self.d["RISK_CONSULTED_NO_ACTION_EFFECT"]
        used = sum(1 for r in self.opps if "risk" in r["used"])
        self.assertEqual(f["financial"]["consultations"], used)
        self.assertEqual(f["financial"]["actions_changed"], 0)
        self.assertEqual(f["financial"]["consultations_that_traded"] + f["financial"]["consultations_rejected_afterwards"], used)

    def test_penalty_removal_counts_added_trades_and_flags_confounding(self):
        f = self.d["MISSING_INPUT_PENALTY_REMOVAL"]
        full = sum(1 for r in self.opps if r["arms"]["full"]["lev"] > 0)
        legacy = sum(1 for r in self.opps if r["arms"]["missing"]["lev"] > 0)
        self.assertEqual(f["financial"]["trades_added_by_removal"]["trades"], full - legacy)
        e = {x["id"]: x["status"] for x in f["competing_explanations"]}
        self.assertEqual(e["PENALTY_EFFECT_IS_ISOLATED"], "NOT_SUPPORTED")

    def test_win_rate_and_break_even(self):
        f = self.d["WINRATE_VS_NEGATIVE_RETURN"]["financial"]
        w, l = f["mean_win"], -f["mean_loss"]
        self.assertAlmostEqual(f["break_even_win_rate"], l / (w + l), 12)
        self.assertAlmostEqual(f["payoff_ratio"], w / l, 12)

    def test_a_calibration_gain_never_becomes_a_profit_claim(self):
        v = FD.separate_verdicts(+0.01, -50.0, 80, 70)
        self.assertEqual((v["calibration"], v["financial"]), ("IMPROVED", "NO_MEASURABLE_IMPROVEMENT"))
        self.assertFalse(v["profitability_established"])
        w = FD.separate_verdicts(+0.01, +500.0, 20, 15)
        self.assertEqual(w["financial"], "INSUFFICIENT_EVIDENCE")
        self.assertFalse(w["profitability_established"])
        self.assertNotIn("combined", v)

    def test_independent_trades_collapse_overlapping_slots(self):
        ts = [dict(asset="ETH", slot=s) for s in (10, 11, 12, 20)] + [dict(asset="BTC", slot=10)]
        self.assertEqual(FD.independent(ts), 4)


class ClosedLoop(Base):
    def run_loop(self, **kw):
        rows, st = self.study(**kw)
        return SL.run(self.db, 1000, st, self.kit), st

    def test_small_study_ends_in_follow_ups_not_a_claim_of_improvement(self):
        rep, _ = self.run_loop(weeks=14)
        for k, p in rep["problems"].items():
            for h in p["hypotheses"]:
                if "evaluation" in h:
                    self.assertFalse(h["evaluation"]["profitability_established"])
                    self.assertEqual(h["evaluation"]["calibration_delta"], 0.0)
                    self.assertEqual(h["evaluation"]["ceiling"], "AWAITING_PROSPECTIVE_VALIDATION")
        self.assertFalse(rep["study"]["proposal_eligible"])

    def test_failed_corrections_chain_into_alternatives_and_are_remembered(self):
        rep, _ = self.run_loop(weeks=14)
        eth = rep["problems"]["ETH_NEGATIVE_TRADE_VALUE"]
        ev = [h for h in eth["hypotheses"] if h.get("disposition") == "EXPERIMENT_FAILED"]
        self.assertGreaterEqual(len(ev), 1)
        gens = [h["generation"] for h in eth["hypotheses"] if "generation" in h]
        self.assertEqual(gens, sorted(gens))
        self.assertGreater(self.n("ev_memory"), 0)
        kids = self.db.execute("SELECT count(*) FROM ev_lineage WHERE parent_research_id IS NOT NULL").fetchone()[0]
        self.assertGreater(kids, 0)

    def test_an_equivalent_failed_hypothesis_is_not_tried_again(self):
        rep, _ = self.run_loop(weeks=14)
        flat = [(k, h["hypothesis"], h["disposition"]) for k, p in rep["problems"].items() for h in p["hypotheses"]]
        names = [x for x in flat if x[1] == "RAISE_ENTRY_EDGE_FLOOR"]
        self.assertGreaterEqual(len(names), 2)
        self.assertEqual(names[0][2], "EXPERIMENT_FAILED")
        self.assertTrue(all(x[2] == "DUPLICATE_PROPOSAL" for x in names[1:]))

    def test_capabilities_the_study_cannot_supply_are_named_not_estimated(self):
        rep, _ = self.run_loop(weeks=14)
        sims = [h for p in rep["problems"].values() for h in p["hypotheses"] if h.get("kind") == "SIMULATION"]
        self.assertTrue(sims)
        self.assertTrue(all(h["disposition"] == "REQUIRES_NEW_CAPABILITY" and "evaluation" not in h for h in sims))
        fu = rep["problems"]["ETH_NEGATIVE_TRADE_VALUE"]["follow_up"]
        self.assertIn("position-specific simulation inputs for untraded opportunities", fu["missing_capabilities"])

    def test_deployability_comes_from_fusions_own_parameter_list(self):
        rep, _ = self.run_loop(weeks=14)
        by = {h["hypothesis"]: h["evaluation"]["deployable_with_existing_parameters"] for p in rep["problems"].values() for h in p["hypotheses"] if "evaluation" in h}
        self.assertTrue(by["RAISE_ENTRY_EDGE_FLOOR"])
        self.assertFalse(by["ABSTAIN_ON_ASSET_WITH_NEGATIVE_MATURED_RESULT"])

    def test_no_action_is_a_legitimate_outcome(self):
        rep, _ = self.run_loop(weeks=14)
        self.assertEqual(rep["problems"]["WEIGHTING_NO_ACTION_EFFECT"]["disposition"], "RETAIN_INCUMBENT")
        self.assertIsNone(rep["problems"]["WEIGHTING_NO_ACTION_EFFECT"]["follow_up"]["sample"])

    def test_run_is_idempotent(self):
        rep, st = self.run_loop(weeks=14)
        counts = {t: self.n(t) for t in ("ev_studies", "ev_study_findings", "ev_lineage", "ev_events", "ev_memory", "ev_provenance")}
        again = SL.run(self.db, 5000, st, self.kit)
        self.assertEqual(counts, {t: self.n(t) for t in counts})
        sig = lambda r: {k: [(h["hypothesis"], h["disposition"]) for h in p["hypotheses"]] for k, p in r["problems"].items()}
        self.assertEqual(sig(rep), sig(again))

    def test_dry_run_records_nothing(self):
        _, st = self.study()
        rep = SL.run(self.db, 1000, st, self.kit, dry_run=True)
        self.assertTrue(rep["dry_run"])
        self.assertTrue(rep["problems"])
        for t in ("ev_studies", "ev_study_findings", "ev_lineage", "ev_events", "ev_memory"):
            self.assertEqual(self.n(t), 0, t)

    def test_provenance_separates_manual_study_from_autonomous_diagnosis(self):
        self.run_loop(weeks=14)
        r = self.db.execute("SELECT stage,origin FROM ev_provenance WHERE stage IN ('STUDY_EXECUTION','DIAGNOSIS')").fetchall()
        self.assertEqual({(x[0], x[1]) for x in r}, {("STUDY_EXECUTION", "MANUAL"), ("DIAGNOSIS", "AUTONOMOUS")})

    def test_nothing_is_published_to_any_inbox(self):
        before = {p for p in self.root.rglob("*") if p.is_file()}
        self.run_loop(weeks=14)
        new = {p for p in self.root.rglob("*") if p.is_file()} - before
        self.assertFalse([p for p in new if p.suffix == ".json" and p.name.startswith("C-")])

    def test_sample_plan_says_when_waiting_cannot_work(self):
        rep, _ = self.run_loop(weeks=14)
        s = rep["problems"]["ETH_NEGATIVE_TRADE_VALUE"]["follow_up"]["sample"]
        self.assertIn("independent_trades_needed", s)
        if not s["feasible_by_waiting"]:
            self.assertIn("position-specific simulation", s["advice"])


class WalkForward(Base):
    def test_a_rule_never_uses_the_weeks_it_is_applied_to(self):
        rows, st = self.study(weeks=20, eth_loser=True)
        opps = st.opportunities()
        trades = FD.trades_of(opps)
        weeks = sorted({r["week"] for r in opps})
        base = SL.rule_asset_abstain(trades, weeks)
        cut = weeks[12]
        changed = [dict(t, pnl=(-t["pnl"] if t["week"] >= weeks[11] else t["pnl"])) for t in trades]
        after = SL.rule_asset_abstain(changed, weeks)
        early = lambda s: {k for k in s if next(t["week"] for t in trades if (t["asset"], t["slot"]) == k) < cut}
        self.assertEqual(early(base), early(after), "weeks 11 and later cannot influence decisions for weeks before 12")

    def test_a_real_persistent_loser_is_corrected_but_only_exploratorily(self):
        rows, st = self.study(weeks=48, eth_loser=True, trade_rate=0.05, seed=5)
        rep = SL.run(self.db, 1, st, self.kit)
        ev = [h["evaluation"] for h in rep["problems"]["ETH_NEGATIVE_TRADE_VALUE"]["hypotheses"] if h.get("hypothesis") == "ABSTAIN_ON_ASSET_WITH_NEGATIVE_MATURED_RESULT"][0]
        self.assertGreaterEqual(ev["independent_removed"], FD.MIN_INDEPENDENT)
        self.assertGreater(ev["financial_delta"], 0)
        self.assertFalse(ev["profitability_established"])
        self.assertEqual(ev["ceiling"], "AWAITING_PROSPECTIVE_VALIDATION")
        if ev["financial_verdict"] == "HISTORICAL_IMPROVEMENT":
            self.assertEqual(rep["problems"]["ETH_NEGATIVE_TRADE_VALUE"]["disposition"], "WAIT_FOR_EVIDENCE")


if __name__ == "__main__":
    unittest.main()
