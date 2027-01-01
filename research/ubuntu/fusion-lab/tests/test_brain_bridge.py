"""Skills and abstention findings reach the EXISTING receiver and the existing experiment contract; nothing new decides anything."""
import json
import shutil
import sqlite3
import unittest

import analysis as AN
import brain_bridge as BB
import brain_learning as BL
import brain_skills as BS
import brain_synth as S
import common as C
import correction as CR
import database as D
from common import decision_time, engine, rows

NOW = decision_time()
T = S.T0 + 10 ** 10
MISS = dict(reason="EDGE_BELOW_THRESHOLD", regime="bullish_normal")
JUST = dict(reason="NEGATIVE_EV", families="DISAGREE")


def build(seed, structure, slots=600):
    tmp, w = C.make_world(drift=0.0)
    e = engine(tmp, NOW)
    e.set_meta("epoch_ms", 0)
    S.populate_rejections(e.db, slots=slots, seed=seed, structure=structure)
    last = None
    for _ in range(40):
        o = BL.run(e.db, "fusion-primary", T, base_margin_usd=100.0)
        state = (o["reflection"]["reflected"], e.db.execute("SELECT count(*) FROM brain_skill_events").fetchone()[0])
        if state[0] == 0 and state == last:
            break
        last = state
    return tmp, e


class Mapping(unittest.TestCase):
    def test_categories(self):
        mk = BS.make_spec
        self.assertEqual(BB.categorise(mk("STRENGTH", dict(reason="X"), population="ABSTAINED"))[0], "OPPORTUNITY")
        self.assertIsNone(BB.categorise(mk("CAUTION", dict(reason="X"), population="ABSTAINED"))[0])
        self.assertIsNone(BB.categorise(mk("STRENGTH", dict(regime="bearish_high")))[0])
        self.assertEqual(BB.categorise(mk("CAUTION", dict(leverage_band="8-12")))[0], "RISK")
        self.assertEqual(BB.categorise(mk("CAUTION", dict(asset="BTC")))[0], "DIRECTIONAL")
        self.assertEqual(BB.categorise(mk("CAUTION", dict(regime="bearish_high")))[0], "MARKET_CONDITION")


class Bridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp, cls.e = build(1, S.Abstain(missed=MISS, justified=JUST))
        with D.tx(cls.e.db):
            cls.first = BB.run(cls.e, T)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_only_the_missed_edge_skill_became_a_proposal(self):
        link = {(r["skill_id"]): r for r in BB.linkage(self.e.db)}
        self.assertEqual(len(link), 3)
        offered = [r for r in link.values() if r["proposal_id"]]
        self.assertEqual(len(offered), 1)
        self.assertEqual(offered[0]["category"], "OPPORTUNITY")
        self.assertEqual({r["status"] for r in link.values() if not r["proposal_id"]}, {"NO_CHANGE_APPLICABLE"})

    def test_the_proposal_went_through_the_real_receiver_and_its_gate_still_applied(self):
        pid = [r for r in BB.linkage(self.e.db) if r["proposal_id"]][0]["proposal_id"]
        states = [r["state"] for r in rows(self.e, "SELECT state FROM fusion_proposal_events WHERE proposal_id=? ORDER BY event_id", pid)]
        self.assertEqual(states[:2], ["DISCOVERED", "UNDER_REVIEW"])
        self.assertIn(states[-1], ("REJECTED_WITH_REASON", "ACCEPTED_FOR_EXPERIMENT", "INCOMPATIBLE", "DUPLICATE"))
        # the synthetic rejections stop before the stages the changed parameters act on, so the decision-path check refuses the change, with its reason on record
        self.assertEqual(states[-1], "REJECTED_WITH_REASON")
        reason = rows(self.e, "SELECT reason FROM fusion_proposal_events WHERE proposal_id=? AND state='REJECTED_WITH_REASON'", pid)[0]["reason"]
        self.assertIn("would not alter any", reason)
        self.assertEqual(rows(self.e, "SELECT count(*) n FROM fusion_candidate_origin WHERE proposal_id=?", pid)[0]["n"], 0)

    def test_the_proposal_is_bounded_and_from_the_approved_tunables_only(self):
        pid = [r for r in BB.linkage(self.e.db) if r["proposal_id"]][0]["proposal_id"]
        body = json.loads(rows(self.e, "SELECT body FROM fusion_proposal_events WHERE proposal_id=? AND state='DISCOVERED'", pid)[0]["body"])["canonical"]
        bounds = CR.tunable_bounds(self.e.proto)
        step = self.e.proto["learning"]["max_step_fraction"]
        self.assertTrue(body["changes"])
        for k, (cur, new) in body["changes"].items():
            self.assertIn(k, bounds)
            lo, hi = bounds[k]
            self.assertTrue(lo <= new <= hi)
            self.assertLessEqual(abs(new / cur - 1), step + 1e-9)
        self.assertEqual(body["source_engine"], "FUSION")

    def test_second_run_offers_nothing_again(self):
        for _ in range(6):                                         # let the bounded failure investigation reach its end first
            with D.tx(self.e.db):
                BB.run(self.e, T)
        before = [rows(self.e, f"SELECT count(*) n FROM {t}")[0]["n"] for t in ("brain_skill_proposals", "brain_questions", "fusion_proposal_events")]
        with D.tx(self.e.db):
            again = BB.run(self.e, T)
        self.assertEqual(again["skills"], dict(offered=0, accepted=0, rejected=0, no_change=0))
        after = [rows(self.e, f"SELECT count(*) n FROM {t}")[0]["n"] for t in ("brain_skill_proposals", "brain_questions", "fusion_proposal_events")]
        self.assertEqual(before, after)

    def test_questions_published_for_the_skill_and_for_excessive_abstention_with_zero_trades(self):
        self.assertEqual(rows(self.e, "SELECT count(*) n FROM fusion_decisions WHERE action='TRADE'")[0]["n"], 0)
        qs = {r["kind"]: r for r in rows(self.e, "SELECT * FROM brain_questions")}
        self.assertEqual(set(qs), {"SKILL_MECHANISM", "ABSTENTION_COST"})
        a = qs["ABSTENTION_COST"]
        self.assertEqual(a["subject"], "EDGE_BELOW_THRESHOLD")
        self.assertEqual(a["origin"], "AUTONOMOUS_PATTERN_DISCOVERY")
        cha = json.loads(a["challenger"])
        self.assertTrue(cha["changes"])
        inc = json.loads(a["incumbent"])
        for k, (cur, new) in cha["changes"].items():
            self.assertEqual(inc["params"][k], cur)
            self.assertEqual(cha["params"][k], new)
        self.assertNotIn("EXCESSIVE", json.dumps(self.first.get("abstention_questions")) or "")

    def test_the_new_tables_are_append_only(self):
        with self.assertRaises(sqlite3.DatabaseError):
            self.e.db.execute("UPDATE brain_questions SET hypothesis='x'")
        with self.assertRaises(sqlite3.DatabaseError):
            self.e.db.execute("DELETE FROM brain_skill_proposals")


class FailureInvestigation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp, cls.e = build(1, S.Abstain(missed=MISS))
        cls.ticks = []
        for _ in range(8):
            with D.tx(cls.e.db):
                cls.ticks.append(BB.run(cls.e, T))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_a_failed_correction_is_investigated_with_what_is_and_is_not_determined(self):
        inv = rows(self.e, "SELECT * FROM brain_failure_investigations ORDER BY at_ms, depth")
        self.assertTrue(inv)
        causes = json.loads(inv[0]["causes"])
        self.assertEqual(causes[0]["cause"], "NO_DECISION_EFFECT")
        self.assertEqual(causes[0]["status"], "INDICATED")
        nd = json.loads(inv[0]["not_determined"])
        self.assertIn("DATA_LEAKAGE", nd)
        self.assertIn("OVERFITTING", nd)
        self.assertTrue(all(v for v in nd.values()), "every undetermined cause states what would determine it")

    def test_materially_different_alternatives_are_offered_but_never_an_equivalent_one(self):
        props = [r["proposal_id"] for r in rows(self.e, "SELECT proposal_id FROM brain_skill_proposals WHERE proposal_id IS NOT NULL")] + \
                [r["alternative_proposal_id"] for r in rows(self.e, "SELECT alternative_proposal_id FROM brain_failure_investigations WHERE alternative_proposal_id IS NOT NULL")]
        self.assertGreaterEqual(len(props), 2)
        changes = [json.loads(rows(self.e, "SELECT body FROM fusion_proposal_events WHERE proposal_id=? AND state='DISCOVERED'", p)[0]["body"])["canonical"]["changes"] for p in props]
        for i in range(len(changes)):
            for j in range(i + 1, len(changes)):
                self.assertTrue(BB.materially_different(changes[i], changes[j]), (changes[i], changes[j]))

    def test_the_chain_is_bounded_and_ends_in_a_recorded_decision(self):
        inv = rows(self.e, "SELECT * FROM brain_failure_investigations")
        self.assertLessEqual(len(inv), BB.MAX_DEPTH + 1)
        self.assertIn(inv[-1]["outcome"], ("RETAIN_INCUMBENT", "NO_FURTHER_ALTERNATIVE_WITHIN_BUDGET"))
        before = rows(self.e, "SELECT count(*) n FROM fusion_proposal_events")[0]["n"]
        with D.tx(self.e.db):
            BB.run(self.e, T)
        self.assertEqual(rows(self.e, "SELECT count(*) n FROM fusion_proposal_events")[0]["n"], before)

    def test_the_alternatives_went_through_the_same_receiver_and_gates(self):
        for r in rows(self.e, "SELECT alternative_proposal_id p FROM brain_failure_investigations WHERE alternative_proposal_id IS NOT NULL"):
            states = [x["state"] for x in rows(self.e, "SELECT state FROM fusion_proposal_events WHERE proposal_id=? ORDER BY event_id", r["p"])]
            self.assertEqual(states[:2], ["DISCOVERED", "UNDER_REVIEW"])

    def test_materially_different_rule(self):
        a = {"min_edge": [0.02, 0.018]}
        self.assertFalse(BB.materially_different(a, {"min_edge": [0.02, 0.0185]}), "the same hypothesis again")
        self.assertTrue(BB.materially_different(a, {"hurdle_usd": [1.0, 0.9]}))
        self.assertTrue(BB.materially_different(a, {"min_edge": [0.02, 0.022]}), "opposite direction")
        self.assertTrue(BB.materially_different(a, {"min_edge": [0.02, 0.012]}), "several times the step")
        self.assertTrue(BB.materially_different(a, {"min_edge": [0.02, 0.018], "hurdle_usd": [1.0, 0.9]}))

    def test_the_table_is_append_only(self):
        with self.assertRaises(sqlite3.DatabaseError):
            self.e.db.execute("DELETE FROM brain_failure_investigations")


class AcceptedPath(unittest.TestCase):
    def test_an_accepted_proposal_is_handed_to_the_existing_challenger_start(self):
        tmp, e = build(1, S.Abstain(missed=MISS))
        self.addCleanup(shutil.rmtree, tmp, True)
        real = CR.universe
        CR.universe = lambda eng, changes, now, record=True: dict(verdict="EFFECTIVE", decisions=100, by_classification={CR.CONFIRMED: 60}, examples=[])
        self.addCleanup(setattr, CR, "universe", real)
        with D.tx(e.db):
            BB.run(e, T)
        pid = [r for r in BB.linkage(e.db) if r["proposal_id"]][0]["proposal_id"]
        self.assertEqual(CR.proposal_state(e.db, pid), "ACCEPTED_FOR_EXPERIMENT")
        self.assertIn(pid, [p for p, _ in CR.accepted_unstarted(e)])
        # acceptance for an experiment is not adoption: the active policy, the portfolios and the promotion ledger are untouched, and promotion still needs the frozen protocol's prospective gates
        self.assertEqual(rows(e, "SELECT policy_id FROM fusion_portfolios WHERE portfolio_id='fusion-primary'")[0]["policy_id"], "primary@1")
        self.assertEqual(rows(e, "SELECT count(*) n FROM fusion_promotion_requests")[0]["n"], 0)
        self.assertEqual(rows(e, "SELECT count(*) n FROM fusion_candidates")[0]["n"], 0)


class NullAndDisabled(unittest.TestCase):
    def test_no_structure_publishes_nothing(self):
        tmp, e = build(21, S.Abstain(), slots=450)
        self.addCleanup(shutil.rmtree, tmp, True)
        with D.tx(e.db):
            out = BB.run(e, T)
        self.assertEqual(out["skills"]["offered"], 0)
        self.assertEqual(out.get("abstention_questions"), [])
        self.assertEqual(rows(e, "SELECT count(*) n FROM brain_questions")[0]["n"], 0)

    def test_gated_off_by_default_in_the_analysis_run(self):
        import inspect
        src = inspect.getsource(AN.run)
        self.assertIn('eng.meta("brain_challenger_bridge_enabled", False)', src)
        tmp, w = C.make_world(drift=0.0)
        self.addCleanup(shutil.rmtree, tmp, True)
        e = engine(tmp, NOW)
        out = AN.run(e, NOW)
        self.assertNotIn("brain_bridge", out)

    def test_consume_still_reads_inbox_files_through_the_shared_ingest(self):
        import inspect
        self.assertIn("ingest(eng, doc, now, f.name)", inspect.getsource(CR.consume))


if __name__ == "__main__":
    unittest.main()
