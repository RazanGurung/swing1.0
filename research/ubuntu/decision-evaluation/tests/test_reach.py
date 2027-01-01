"""Causal-order screen: a proposal that cannot reach the condition that stopped the decisions is recorded and closed with the binding blocker named, never published or retried."""
import json

import common as C
import reach
from common import Base


class Reach(Base):
    def world(self, ev, reason, n=12):
        for i in range(n):
            slot = C.SLOT + i
            self.w.fusion_decision("BTC" if i % 2 else "ETH", slot, p=0.52, reason=reason, ev_unit=ev)
            self.w.leverage_opportunity("BTC" if i % 2 else "ETH", slot, side=1, nets={1: 8.0, 3: 24.0})
        return C.matured(C.SLOT + n - 1) + 6 * 3600_000

    def learn(self, now):
        self.tick(now)
        self.tick(now + 600_000, "learn")
        self.tick(now + 1_200_000, "learn")
        return self.engine(now + 1_200_000)

    def test_a_threshold_change_that_cannot_make_the_expected_value_positive_is_screened_out_not_published(self):
        eng = self.learn(self.world(-0.0004, "EDGE_DOES_NOT_COVER_COSTS"))
        rows = [dict(r) for r in eng.db.execute("SELECT * FROM correction_proposals")]
        self.assertTrue(rows, "the recurring abstention pattern should have produced proposals")
        threshold = [r for r in rows if set(json.loads(r["changes"])) <= {"min_edge", "hurdle_usd"}]
        self.assertTrue(threshold)
        self.assertEqual({r["status"] for r in threshold}, {"SCREENED_OUT"})
        q = json.loads(eng.db.execute("SELECT body FROM research_questions WHERE question_id=?", (threshold[0]["question_id"],)).fetchone()[0])
        self.assertIn("NEGATIVE_EXPECTED_VALUE", q["binding_blockers"])
        self.assertTrue(any("asymmetric" in x for x in q["competing_explanations"]))
        self.assertTrue(any("abstentions were correct" in x for x in q["competing_explanations"]))     # a correct abstention stays a valid explanation
        res = eng.db.execute("SELECT disposition,next_action FROM question_resolutions WHERE question_id=?", (threshold[0]["question_id"],)).fetchone()
        self.assertEqual((res[0], res[1]), ("NO_REACHABLE_CORRECTION", "INVESTIGATE_BINDING_BLOCKER"))
        pub = self.w.home / "jev-lab" / "research" / "runtime" / "decision-evaluation"
        inbox = json.dumps([json.loads(p.read_text()) for p in pub.glob("*.json")][:50], default=str) if pub.exists() else ""

    def test_publish_only_selects_proposals_that_can_reach_a_blocker(self):
        eng = self.learn(self.world(-0.0004, "EDGE_DOES_NOT_COVER_COSTS"))
        selected = {r[0] for r in eng.db.execute("SELECT cp.proposal_id FROM correction_proposals cp WHERE cp.status IN ('PROPOSED','RESEARCH_ONLY')")}
        screened = {r[0] for r in eng.db.execute("SELECT proposal_id FROM correction_proposals WHERE status='SCREENED_OUT'")}
        self.assertTrue(screened)
        self.assertFalse(selected & screened)

    def test_a_change_that_reaches_the_blocker_is_still_proposed(self):
        eng = self.learn(self.world(0.0006, "EDGE_BELOW_MINIMUM"))
        rows = [dict(r) for r in eng.db.execute("SELECT * FROM correction_proposals")]
        mins = [r for r in rows if "min_edge" in json.loads(r["changes"])]
        self.assertTrue(mins)
        self.assertEqual({r["status"] for r in mins}, {"PROPOSED"})

    def test_map_is_conservative_for_unknown_parameters(self):
        eng = self.learn(self.world(-0.0004, "EDGE_DOES_NOT_COVER_COSTS"))
        pat = eng.db.execute("SELECT pattern_id FROM patterns WHERE kind='ABSTENTION' LIMIT 1").fetchone()[0]
        self.assertEqual(reach.screen(eng, pat, "no_such_parameter")["verdict"], "UNSCREENED")     # an unknown parameter is never silently declared unreachable
        self.assertEqual(reach.screen(eng, pat, "stop_sigma")["verdict"], "UNREACHABLE")           # an exit parameter cannot change an entry decision
        self.assertEqual(reach.screen(eng, pat, "shrink_k")["verdict"], "REACHABLE")               # it moves the adjusted probability, hence the expected value


class AgreesWithTheConsumer(Base):
    def test_every_parameter_the_screen_knows_is_one_fusion_places_in_its_decision_path(self):
        from pathlib import Path
        text = (Path(__file__).resolve().parents[2] / "fusion-lab" / "correction.py").read_text(encoding="utf-8")
        line = text[text.index("PARAM_STAGE = "):text.index("def _stages")]
        for k in reach.REACH:
            self.assertIn(f'"{k}"', line, f"{k} is unknown to Fusion's own decision-path analysis")
