"""From a template-free discovery to a research question with competing explanations, and the research process questioning itself. Rows are written straight into the engine's own tables
(the evaluation machinery that fills them is tested elsewhere), so these tests exercise exactly the new path."""
import json
import sys

import common as C
import database as D
import discovery as DS
import lineage as L
import questions as Q
from common import Base
from test_correction import NOW0
from test_discovery import T0, world
from test_feedback import MIX, _ids, Feedback

NOW = T0 + 2000 * DS.POLICY["block_ms"] // 7


def fill(eng, rows):
    with D.tx(eng.db):
        for r in rows:
            eng.db.execute("INSERT INTO decision_reviews VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (r["review_id"], r["source_engine"], r["portfolio_id"], "D-" + r["review_id"], r["policy_id"], r["asset"], r["slot"], r["target_ms"], r["target_ms"] - 600_000, r["target_ms"] - 500_000,
                            r["target_ms"] - 400_000, "PROSPECTIVE_SHADOW", r["action"], r["side"], r["leverage"], r["margin_usd"], None, r["p_fused"], r["uncertainty"], r["regime"], r["first_stop"], "{}", "{}", "d"))
            eng.db.execute("INSERT INTO decision_evaluations VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (r["review_id"], 0, r["target_ms"] + 90_000_000, "PROFIT", None, r["realized_net_usd"], None, r["alt_net_usd"], r["alt_margin_usd"], None, None, None, None,
                            "SUPPORTED_BY_AVAILABLE_EVIDENCE", "PRESERVE_AND_MONITOR", "[]", "[]", "[]", "PROSPECTIVE_SHADOW"))
            if r["first_stop"]:
                eng.db.execute("INSERT INTO abstention_conditions VALUES(?,?,?,?,?)", (r["review_id"], r["first_stop"], "FIRST_STOP", 1, "{}"))


class Flow(Base):
    def test_a_planted_unnamed_weakness_becomes_a_question_with_the_full_contract_and_no_correction(self):
        eng = self.engine(NOW)
        fill(eng, world(n=1500, interaction=("R2", "LONG_FORECAST", -0.05)))
        out = DS.run(eng, NOW)
        self.assertEqual(out["trades"]["status"], "CANDIDATES_FOUND")
        self.assertEqual(eng.db.execute("select count(*) from discovery_runs").fetchone()[0], 3)       # all three scans recorded
        self.assertEqual(Q.run_untemplated(eng, NOW)["discovery_questions"][0][:2], "Q-")
        q = json.loads(eng.db.execute("select body from research_questions where status='OPEN'").fetchone()[0])
        for field in ("originating_observation", "discovery_method", "hypothesis", "alternative_explanations", "affected_population", "comparison_population", "economic_materiality",
                      "independent_sample_size", "supporting_evidence", "contradictory_evidence", "confounders", "required_capabilities", "proposed_experiments", "falsification_criteria",
                      "success_criteria", "priority", "research_budget"):
            self.assertIn(field, q)
        self.assertEqual(q["epistemic_status"], "ASSOCIATION")
        self.assertEqual(q["candidate_correction"], [])                                                  # no correction is proposed from an association
        self.assertGreaterEqual(len(q["alternative_explanations"]), 6)
        self.assertTrue(any("normal statistical variation" in x for x in q["alternative_explanations"]))
        self.assertEqual(eng.db.execute("select count(*) from correction_proposals").fetchone()[0], 0)

    def test_the_same_population_is_not_searched_or_questioned_twice(self):
        eng = self.engine(NOW)
        fill(eng, world(n=1500, interaction=("R2", "LONG_FORECAST", -0.05)))
        DS.run(eng, NOW)
        Q.run_untemplated(eng, NOW)
        n = [eng.db.execute(f"select count(*) from {t}").fetchone()[0] for t in ("discovery_runs", "discoveries", "discovery_sightings", "research_questions")]
        again = DS.run(eng, NOW + 1)
        Q.run_untemplated(eng, NOW + 1)
        self.assertEqual({v["status"] for v in again.values()}, {"UNCHANGED"})
        self.assertEqual(n, [eng.db.execute(f"select count(*) from {t}").fetchone()[0] for t in ("discovery_runs", "discoveries", "discovery_sightings", "research_questions")])

    def test_a_structureless_world_creates_no_question_but_records_that_it_looked(self):
        eng = self.engine(NOW)
        fill(eng, world(n=1500, seed=11))
        DS.run(eng, NOW)
        Q.run_untemplated(eng, NOW)
        self.assertEqual(eng.db.execute("select count(*) from discoveries").fetchone()[0], 0)
        self.assertEqual(eng.db.execute("select count(*) from research_questions").fetchone()[0], 0)
        self.assertGreater(eng.db.execute("select min(tested_cells) from discovery_runs").fetchone()[0], 100)

    def test_discovery_tables_are_append_only(self):
        eng = self.engine(NOW)
        fill(eng, world(n=1500, interaction=("R2", "LONG_FORECAST", -0.05)))
        DS.run(eng, NOW)
        for t in ("discovery_runs", "discoveries", "discovery_sightings"):
            with self.assertRaises(Exception):
                eng.db.execute(f"delete from {t}")

    def test_outcomes_the_system_cannot_yet_know_are_not_searched(self):
        eng = self.engine(NOW)
        rows = world(n=300)
        fill(eng, rows)
        with D.tx(eng.db):
            eng.db.execute("DROP TRIGGER decision_evaluations_no_update")
            eng.db.execute("UPDATE decision_evaluations SET financial_outcome='UNRESOLVED' WHERE review_id=?", (rows[0]["review_id"],))
        self.assertEqual(len(DS.load_rows(eng)), 299)


class ProcessSelfReview(Feedback):
    def test_a_method_that_rejects_everything_and_repeats_itself_questions_itself(self):
        eng = self.engine(NOW0)
        ids = self.seed_all(eng)
        self.reject_all(ids)
        L.sync(eng, NOW0 + 1000)
        out = Q.run_untemplated(eng, NOW0 + 2000)
        self.assertGreaterEqual(len(out["process_questions"]), 2)
        keys = {json.loads(r[0])["originating_observation"]["key"] for r in eng.db.execute("select body from research_questions where json_extract(body,'$.kind')='PROCESS_WEAKNESS'")}
        self.assertIn("ALL_PROPOSALS_REJECTED", keys)
        self.assertIn("REPEATED_REJECTED_CHANGE|min_edge|-1", keys)
        again = Q.run_untemplated(eng, NOW0 + 3000)
        self.assertEqual(again["process_questions"], [])                                                 # a finding already questioned is not questioned again

    def test_a_healthy_process_raises_nothing(self):
        eng = self.engine(NOW0)
        self.seed(eng)
        L.sync(eng, NOW0 + 1000)
        self.assertEqual(Q.run_untemplated(eng, NOW0 + 2000)["process_questions"], [])
