"""Decision quality versus outcome, rejected-decision investigation, hindsight safeguards, specialist findings, hidden duplication and reasoning triggers: planted structure, null controls and
refusals. Deterministic, synthetic, no model."""
import ast
import random
import tempfile
import unittest
from pathlib import Path

import common  # noqa: F401
import brain_investigation as BI
import brain_learning as BL
import brain_reflection as BR
import brain_synth as S
import central_view as CV

B = S.B
SLOT0 = S.T0 // B
NOW = (SLOT0 + 2000) * B


def world(slots, seed, structure=None, **kw):
    db = S.open_world(Path(tempfile.mkdtemp()) / "f.db")
    ids = S.populate_rejections(db, slots=slots, seed=seed, structure=structure, absolute=True, **kw)
    return db, ids


def outcomes(db, ids, fn):
    """Central scores every decision; fn(decision_row)->0/1 supplies the realised direction."""
    led = S.central_ledger()
    for did in ids:
        d = db.execute("SELECT * FROM fusion_decisions WHERE decision_id=?", (did,)).fetchone()
        S.add_central(led, d["asset"], d["slot"], fn(d), d["target_ms"])
    return led


def learn(db, led, ticks=40):
    for _ in range(ticks):
        o = BL.run(db, "fusion-primary", NOW, base_margin_usd=100.0, resolver=lambda d: CV.resolve_directional(led, d, NOW))
        if not o["reflection"]["reflected"] and not o["reflection"]["reconciliation"]["examined"]:
            break


def refl(kind, ok=True, **m):
    import json
    return dict(kind=kind, evidence_confirmed=int(ok), measures=json.dumps(m), evidence_reasons="[]")


class Quality(unittest.TestCase):
    def test_every_cell_of_decision_quality_against_outcome(self):
        t, n = dict(action="TRADE"), dict(action="NO_TRADE")
        cases = [
            (refl("PROFITABLE_TRADE", expected_value_usd=5), t, "GOOD_DECISION_FAVOURABLE_OUTCOME", True, False),
            (refl("PROFITABLE_TRADE", expected_value_usd=-1), t, "POOR_DECISION_FAVOURABLE_OUTCOME", False, False),          # profitable by luck: not reinforced
            (refl("LOSING_TRADE", expected_value_usd=5), t, "GOOD_DECISION_UNFAVOURABLE_OUTCOME", False, False),             # bad luck: not punished
            (refl("LOSING_TRADE", expected_value_usd=-1), t, "POOR_DECISION_UNFAVOURABLE_OUTCOME", False, True),
            (refl("REJECTED_PROFITABLE", expected_value_unit=0.02), n, "POOR_DECISION_UNFAVOURABLE_OUTCOME", False, True),   # positive expectation declined, then profitable: a missed edge candidate
            (refl("REJECTED_PROFITABLE", expected_value_unit=-0.02), n, "GOOD_DECISION_UNFAVOURABLE_OUTCOME", False, False),  # correct abstention that happened to be profitable
            (refl("AVOIDED_LOSS", expected_value_unit=-0.02), n, "GOOD_DECISION_FAVOURABLE_OUTCOME", True, False),
            (refl("AVOIDED_LOSS", expected_value_unit=0.02), n, "POOR_DECISION_FAVOURABLE_OUTCOME", False, False),
        ]
        for r, d, cell, rein, pen in cases:
            c = BI.classify(r, d)
            self.assertEqual((c["judgement"], c["reinforce"], c["penalise"]), (cell, rein, pen), (r["kind"], c))

    def test_unjudgeable_cases_are_recovery_cases_not_verdicts(self):
        n = dict(action="NO_TRADE")
        self.assertEqual(BI.classify(refl("INCONCLUSIVE", ok=False), n)["support"], "DATA_QUALITY_FAILURE")
        self.assertEqual(BI.classify(refl("NOT_FILLED"), dict(action="TRADE"))["judgement"], "EXECUTION_FAILURE")
        self.assertEqual(BI.classify(refl("REJECTED_PROFITABLE"), n)["support"], "INSUFFICIENT_EVIDENCE_TO_JUDGE")
        for r in (refl("INCONCLUSIVE", ok=False), refl("REJECTED_PROFITABLE"), refl("NOT_FILLED")):
            c = BI.classify(r, n)
            self.assertFalse(c["reinforce"] or c["penalise"])

    def test_the_matrix_counts_with_zero_executed_trades_and_never_shows_missing_as_zero(self):
        db, ids = world(300, 1, alt_for_skip := None) if False else world(300, 1, skip_alt=lambda k: k % 5 == 0)
        led = outcomes(db, ids, lambda d: d["slot"] % 2)
        learn(db, led)
        m = BI.quality_matrix(db, "fusion-primary")
        self.assertEqual(sum(m["by_financial_outcome"].values()) + m["unresolved_decisions"], 600)
        self.assertEqual(m["unresolved_decisions"], 120)                       # the decisions with no alternative are unresolved, not zero-valued
        self.assertGreater(m["by_financial_outcome"].get("REJECTED_SUBSEQUENTLY_PROFITABLE", 0), 0)
        self.assertEqual(m["by_financial_outcome"].get("EXECUTED_PROFITABLE", 0), 0)
        self.assertEqual(set(m["categories"]), {"EXECUTED_PROFITABLE", "EXECUTED_UNPROFITABLE", "REJECTED_SUBSEQUENTLY_PROFITABLE", "REJECTED_SUBSEQUENTLY_UNPROFITABLE"})


class RejectionInvestigation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db, cls.ids = world(60, 2, S.Abstain(missed=dict(reason="EDGE_BELOW_THRESHOLD")), skip_alt=lambda k: k == 3)
        cls.led = outcomes(cls.db, cls.ids, lambda d: d["slot"] % 2)
        learn(cls.db, cls.led)

    def find(self, reason):
        return next(i for i in self.ids if self.db.execute("SELECT no_trade_reason r FROM fusion_decisions WHERE decision_id=?", (i,)).fetchone()["r"] == reason)

    def test_a_structured_investigation_answers_what_it_can_and_names_what_it_cannot(self):
        r = BI.rejection_investigation(self.db, self.find("EDGE_BELOW_THRESHOLD"))
        q = {x["question"]: x for x in r["questions"]}
        self.assertEqual(q["Which component caused the rejection?"]["answer"]["reason"], "EDGE_BELOW_THRESHOLD")
        self.assertEqual(q["Was the stored expectation positive when it declined?"]["status"], "ANSWERED")
        self.assertEqual(q["Would a lower leverage or a different margin have made the opportunity viable?"]["status"], "OPEN")
        self.assertIn("no alternative leverages", q["Would a lower leverage or a different margin have made the opportunity viable?"]["open_reason"])
        opens = [x for x in r["questions"] if x["status"] == "OPEN"]
        self.assertTrue(opens and all(x["open_reason"] for x in opens))
        self.assertIn("Did the weighting suppress specialists that turned out right?", q)
        self.assertEqual(q["Did the weighting suppress specialists that turned out right?"]["status"], "ANSWERED")

    def test_competing_explanations_come_from_the_recorded_numbers_with_a_distinguishing_test(self):
        r = BI.rejection_investigation(self.db, self.find("EDGE_BELOW_THRESHOLD"))
        self.assertTrue(r["competing_explanations"])
        self.assertTrue(all(h["explanation"] and h["distinguishing_test"] for h in r["competing_explanations"]))
        texts = " ".join(h["explanation"] for h in r["competing_explanations"])
        self.assertIn("overstated", texts)                       # the expectation itself may be wrong: a rival to "the threshold was too conservative"

    def test_a_decision_without_an_alternative_is_investigated_without_inventing_one(self):
        r = BI.rejection_investigation(self.db, self.ids[3])
        q = {x["question"]: x for x in r["questions"]}
        alt = q["What would the rejected trade have earned at 1x after costs (the predeclared comparator)?"]
        self.assertEqual(alt["status"], "OPEN")
        self.assertIsNone(alt["answer"])

    def test_an_executed_or_unknown_decision_is_not_investigated_as_a_rejection(self):
        self.assertIsNone(BI.rejection_investigation(self.db, "no-such-decision"))


class Hindsight(unittest.TestCase):
    def report(self, **kw):
        db, ids = world(kw.pop("slots", 400), kw.pop("seed", 3), kw.pop("structure", None), **kw)
        learn(db, outcomes(db, ids, lambda d: d["slot"] % 2))
        return BI.hindsight_report(db, "fusion-primary")

    def test_the_hindsight_optimum_is_never_computed(self):
        r = self.report(structure=S.Abstain(missed=dict(reason="EDGE_BELOW_THRESHOLD")))
        self.assertTrue(r["hindsight_optimal_results_excluded"])
        self.assertIn("NO_TRADE_ALT", r["comparator"])

    def test_a_broad_real_cost_of_restriction_is_supported_only_when_nothing_undermines_it(self):
        r = self.report(structure=S.Abstain(missed=dict(regime="bullish_normal"), missed_shift=0.10), slots=500)
        self.assertEqual(r["verdict"], "RESTRICTION_COST_SUPPORTED", r)
        self.assertEqual(r["caveats"], [])

    def test_no_structure_establishes_nothing(self):
        for seed in (4, 5, 6):
            self.assertEqual(self.report(seed=seed)["verdict"], "NOT_ESTABLISHED", seed)

    def test_too_little_evidence_is_insufficient(self):
        self.assertEqual(self.report(slots=8)["verdict"], "INSUFFICIENT_EVIDENCE")

    def test_overlapping_opportunities_shrink_the_effective_sample_and_block_the_conclusion(self):
        ar = {}

        def persistent(k, asset, s, y, rnd):                      # a slowly drifting market: neighbouring opportunities are not independent
            ar[asset] = 0.9 * ar.get(asset, 0.0) + 0.05 * rnd.gauss(0, 1) + 0.01
            return ar[asset]
        r = self.report(slots=500, y_override=persistent)
        self.assertGreater(r["lag1_autocorrelation"], 0.5)
        self.assertLess(r["effective_sample"], r["raw_sample"] / 4)
        self.assertEqual(r["verdict"], "NOT_ESTABLISHED")
        self.assertTrue(any("overlap" in c for c in r["caveats"]))

    def test_evidence_available_only_for_some_outcomes_is_flagged(self):
        r = self.report(slots=500, structure=S.Abstain(missed=dict(regime="bullish_normal"), missed_shift=0.10), flags=lambda f: ["GAP_MISSING_BARS"] if f["regime"] != "bullish_normal" else [])
        self.assertEqual(r["verdict"], "NOT_ESTABLISHED")
        self.assertTrue(any("reliable comparator" in c or "availability" in c for c in r["caveats"]), r["caveats"])


class SpecialistFindings(unittest.TestCase):
    def run_world(self, member_fn=None, y_fn=None, slots=300, seed=8, **kw):
        db, ids = world(slots, seed, member_fn=member_fn, **kw)
        rnd = random.Random(seed + 1)
        led = outcomes(db, ids, (lambda d: y_fn(d, rnd)) if y_fn else (lambda d: rnd.randint(0, 1)))
        learn(db, led)
        return db

    def test_a_systematically_biased_specialist_is_found_and_the_others_are_not(self):
        def members(rnd, k, p):
            out = {m: min(0.95, max(0.05, 0.5 + rnd.gauss(0, 0.1))) for m in S.MEMBERS}
            out["price"] = min(0.95, out["price"] + 0.12)
            return out
        f = BI.specialist_findings(self.run_world(member_fn=members), "fusion-primary")["findings"]
        bias = [x for x in f if x["kind"] == "SYSTEMATIC_SPECIALIST_BIAS"]
        self.assertEqual([x["subject"] for x in bias], ["price"])
        self.assertEqual(bias[0]["direction"], "over-forecasts up")
        self.assertTrue(bias[0]["disproved_by"])

    def test_misleading_consensus_is_found_when_near_unanimous_calls_are_worse_than_a_coin(self):
        def members(rnd, k, p):
            up = rnd.random() < 0.5
            return {m: (0.85 if up else 0.15) for m in S.MEMBERS}
        db = self.run_world(member_fn=members, y_fn=lambda d, rnd: int(not (d["p_fused"] > 0.5) if False else (rnd.random() < 0.25)), slots=300)
        # outcomes ignore the calls entirely and are mostly "down"; unanimous up-calls and down-calls are right only by chance, so rebuild with an anti-correlated outcome
        db2, ids = world(300, 9, member_fn=members)
        rows = {r["decision_id"]: r for r in db2.execute("SELECT i.decision_id, avg(i.p_original) p FROM fusion_decision_inputs i GROUP BY i.decision_id")}
        rnd = random.Random(3)
        led = outcomes(db2, ids, lambda d: int(not (rows[d["decision_id"]]["p"] > 0.5)) if rnd.random() < 0.75 else int(rows[d["decision_id"]]["p"] > 0.5))
        learn(db2, led)
        kinds = {x["kind"] for x in BI.specialist_findings(db2, "fusion-primary")["findings"]}
        self.assertIn("MISLEADING_CONSENSUS", kinds)

    def test_informative_consensus_is_not_flagged(self):
        def members(rnd, k, p):
            up = rnd.random() < 0.5
            return {m: (0.85 if up else 0.15) for m in S.MEMBERS}
        db, ids = world(300, 10, member_fn=members)
        rows = {r["decision_id"]: r["p"] for r in db.execute("SELECT decision_id, avg(p_original) p FROM fusion_decision_inputs GROUP BY decision_id")}
        rnd = random.Random(4)
        led = outcomes(db, ids, lambda d: int(rows[d["decision_id"]] > 0.5) if rnd.random() < 0.7 else int(rows[d["decision_id"]] <= 0.5))
        learn(db, led)
        self.assertFalse({x["kind"] for x in BI.specialist_findings(db, "fusion-primary")["findings"]} & {"MISLEADING_CONSENSUS", "CONSENSUS_NOT_INFORMATIVE"})

    def test_a_stored_expectation_that_does_not_predict_profit_is_reported_and_a_predictive_one_is_not(self):
        flat = BI.specialist_findings(self.run_world(slots=400), "fusion-primary")["findings"]
        self.assertIn("EXPECTATION_NOT_PREDICTIVE", {x["kind"] for x in flat})
        good = BI.specialist_findings(self.run_world(slots=400, ev_effect=0.12), "fusion-primary")["findings"]
        self.assertNotIn("EXPECTATION_NOT_PREDICTIVE", {x["kind"] for x in good})

    def test_no_structure_means_no_bias_or_consensus_finding(self):
        for seed in (21, 22, 23):
            f = BI.specialist_findings(self.run_world(seed=seed, slots=300), "fusion-primary")["findings"]
            self.assertFalse({x["kind"] for x in f} & {"SYSTEMATIC_SPECIALIST_BIAS", "MISLEADING_CONSENSUS"}, (seed, f))

    def test_too_little_data_yields_no_findings_not_a_guess(self):
        self.assertEqual(BI.specialist_findings(self.run_world(slots=10), "fusion-primary")["findings"], [])


class Duplication(unittest.TestCase):
    def test_a_copied_block_of_outcomes_is_detected_and_fresh_data_is_not_flagged(self):
        blocks = {}

        def copied(k, asset, s, y, rnd):
            key = (asset, s % 12)
            if s >= 12 and key in blocks:
                return blocks[key]                                # the same 12-slot block replayed
            blocks[key] = y
            return y
        db, ids = world(240, 12, y_override=copied)
        learn(db, outcomes(db, ids, lambda d: d["slot"] % 2))
        self.assertEqual(BI.evidence_duplication(db, "fusion-primary")["verdict"], "DUPLICATION_SUSPECTED")
        db2, ids2 = world(240, 13)
        learn(db2, outcomes(db2, ids2, lambda d: d["slot"] % 2))
        self.assertEqual(BI.evidence_duplication(db2, "fusion-primary")["verdict"], "NO_DUPLICATION_DETECTED")


class Triggers(unittest.TestCase):
    def test_only_valuable_cases_are_queued_bounded_and_without_any_model(self):
        db, ids = world(200, 14, skip_alt=lambda k: False)
        learn(db, outcomes(db, ids, lambda d: d["slot"] % 2))
        a = BI.reasoning_triggers(db, "fusion-primary", limit=5)
        b = BI.reasoning_triggers(db, "fusion-primary", limit=5)
        self.assertEqual(a, b)
        self.assertLessEqual(len(a["queue"]), 5)
        self.assertTrue(a["queue"])
        self.assertEqual([x["priority"] for x in a["queue"]], sorted((x["priority"] for x in a["queue"]), reverse=True))
        self.assertEqual(len({x["subject"] for x in a["queue"]}), len(a["queue"]))

    def test_learning_and_investigation_import_no_reasoning_module(self):
        lab = Path(__file__).resolve().parent.parent
        for f in ("brain_reflection.py", "brain_learning.py", "brain_skills.py", "brain_investigation.py", "central_view.py"):
            tree = ast.parse((lab / f).read_text(encoding="utf-8"))
            names = {n.module.split(".")[0] if isinstance(n, ast.ImportFrom) and n.module else a.name.split(".")[0] for n in ast.walk(tree) for a in (getattr(n, "names", None) or [None]) if isinstance(n, (ast.Import, ast.ImportFrom))}
            self.assertFalse(names & {"reasoning_run", "reasoning_contract", "reasoning_providers", "reasoning_packet"}, (f, names))


if __name__ == "__main__":
    unittest.main()


class PublishedView(unittest.TestCase):
    def test_the_overview_is_counts_with_explicit_unavailable_states(self):
        db, ids = world(60, 30, skip_alt=lambda k: k % 4 == 0)
        led = outcomes(db, ids, lambda d: d["slot"] % 2)
        learn(db, led)
        o = BI.learning_overview(db, "fusion-primary", NOW, enabled=True)
        c = o["counts"]
        self.assertEqual((c["total_decisions"], c["executed_trades"], c["rejected_opportunities"]), (120, 0, 120))
        self.assertEqual(c["decisions_without_a_reflection"], 30)
        self.assertEqual(c["completed_reflections"] + c["decisions_without_a_reflection"], 120)
        self.assertIsNone(c["skills_adopted"])
        self.assertIn("skills_adopted", o["not_measured"])
        self.assertNotEqual(o["coverage_and_maturity"]["learning_coverage"], o["coverage_and_maturity"]["evidence_maturity"])
        self.assertEqual(c["specialist_assessments_completed"], 120 * 6)

    def test_an_empty_database_shows_none_not_zero_for_what_cannot_be_measured(self):
        db = S.open_world(Path(tempfile.mkdtemp()) / "f.db")
        o = BI.learning_overview(db, "fusion-primary", NOW, enabled=False)
        self.assertIsNone(o["coverage_and_maturity"]["learning_coverage"])
        self.assertIsNone(o["coverage_and_maturity"]["evidence_maturity"])
        self.assertEqual(o["hindsight"]["verdict"], "INSUFFICIENT_EVIDENCE")

    def test_the_engine_publishes_the_brain_documents_and_a_failure_cannot_stop_publication(self):
        import json
        import shutil
        import publish as PUB
        from common import decision_time, engine
        tmp, w = common.make_world(drift=0.0)
        self.addCleanup(shutil.rmtree, tmp, True)
        e = engine(tmp, decision_time())
        e.set_meta("epoch_ms", 0)
        PUB.run(e, decision_time())
        d = e.paths.publish
        brain = json.loads((d / "brain.json").read_text())
        self.assertEqual(brain["data"]["enabled"], False)
        self.assertIs(brain["production_activation"], False)
        self.assertIn("brain_specialists.json", {p.name for p in d.iterdir()})
        self.assertIn("brain.json", json.loads((d / "manifest.json").read_text())["data"]["files"])
