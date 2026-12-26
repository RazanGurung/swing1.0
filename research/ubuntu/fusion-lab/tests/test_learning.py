"""Bounded self-improvement: candidates are clamped numeric changes; promotion and rollback are driven only by the independent evaluator's conclusions."""
import json
import unittest

import common as C
import analysis as AN
import database as D
import evaluator as EV
import pipeline as P
from common import WorldCase, engine, rows
from test_pipeline import ctx as pctx

NOW = 1_000_000_000_000


class Learning(WorldCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.eng = engine(cls.tmp, NOW)
        cls.eng.set_meta("epoch_ms", 0)
        cls.primary = cls.eng.meta("primary_portfolio_id")
        cls.proto = cls.eng.proto
        for slot in range(100, 108):                      # eight genuine recorded decisions
            c = pctx(0.7)
            c.update(slot=slot, target_ms=(slot + 2) * C.B, now=(slot + 1) * C.B + 900_000, issued_ms=(slot + 1) * C.B + 600_000)
            rec = P.decide(c, "primary@1", cls.eng.params("primary@1"), cls.proto, cls.primary)
            with D.tx(cls.eng.db):
                cls.eng.record(rec, NOW)
        cls.dids = [r["decision_id"] for r in rows(cls.eng, "select decision_id from fusion_decisions where portfolio_id='fusion-primary' order by slot")]

    def mistakes(self, category, pattern, n):
        with D.tx(self.eng.db):
            for i in range(n):
                self.eng.db.execute("insert or ignore into fusion_mistakes(decision_id,portfolio_id,category,pattern,loss_usd,detail,at_ms) values(?,?,?,?,?,?,?)", (self.dids[i], self.primary, category, pattern, -10.0, "{}", NOW))

    def test_a_candidate_needs_a_recurring_pattern(self):
        self.mistakes("RISK", "leverage_bucket=10", 4)
        with D.tx(self.eng.db):
            self.assertEqual(AN.lifecycle(self.eng, NOW), [])
        self.assertEqual(rows(self.eng, "select count(*) n from fusion_candidates")[0]["n"], 0)

    def test_candidate_is_bounded_shadowed_and_leaves_the_frozen_baseline_alone(self):
        frozen_before = rows(self.eng, "select * from fusion_policies where policy_id='frozen_baseline@1'")
        self.mistakes("RISK", "leverage_bucket=10", 6)
        with D.tx(self.eng.db):
            acts = AN.lifecycle(self.eng, NOW)
        self.assertEqual(acts[0][1], "SHADOW_STARTED")
        cand = rows(self.eng, "select * from fusion_candidates")[0]
        mut = json.loads(cand["mutation"])
        base = self.eng.params("primary@1")
        new = self.eng.params(cand["policy_id"])
        bounds = self.proto["learning"]["bounds"]
        self.assertEqual(set(new), set(base), "a candidate cannot add or remove a rule")
        for k, (old, val) in mut.items():
            lo, hi = bounds[k]
            self.assertTrue(lo <= val <= hi)
            self.assertLessEqual(abs(val - old), abs(old) * self.proto["learning"]["max_step_fraction"] + 1e-9)
        self.assertEqual(new["fixed_leverage"], base["fixed_leverage"])
        self.assertEqual(rows(self.eng, "select * from fusion_policies where policy_id='frozen_baseline@1'"), frozen_before)
        self.assertIn("fusion-challenger-001", [p["portfolio_id"] for p in self.eng.active_portfolios()])
        evs = rows(self.eng, "select stage,verdict,evidence_class from fusion_candidate_events where candidate_id=?", cand["candidate_id"])
        self.assertEqual(evs[0]["stage"], "HISTORICAL_SCREEN")
        self.assertEqual(evs[0]["evidence_class"], "BACKTEST")
        self.assertEqual(evs[0]["verdict"], "NOT_REPLAYABLE", "too little stored evidence is reported, never invented")
        # the same hypothesis is not regenerated
        with D.tx(self.eng.db):
            self.assertEqual(AN.lifecycle(self.eng, NOW + 1), [])

    def report(self, subject, versus, conclusion, matched, weeks):
        return {("MATCHED_SINCE_START", subject, versus): dict(at_ms=NOW, conclusion=conclusion, body=dict(matched=matched, prospective_weeks=weeks, mean_difference=5.0, interval=[1.0, 9.0]))}

    def test_zz_promotion_rejection_and_rollback_follow_the_independent_evaluator(self):
        if not rows(self.eng, "select 1 from fusion_candidates"):
            self.mistakes("RISK", "leverage_bucket=10", 6)
            with D.tx(self.eng.db):
                AN.lifecycle(self.eng, NOW)
        orig = EV.latest_reports
        try:
            # not enough weeks or matched decisions: no promotion even though the evaluator is optimistic
            EV.latest_reports = lambda p: self.report("fusion-challenger-001", self.primary, "VALIDATED_IMPROVEMENT", 60, 4.0)
            with D.tx(self.eng.db):
                self.assertEqual(AN.lifecycle(self.eng, NOW + 10), [])
            self.assertEqual(self.eng.meta("primary_portfolio_id"), "fusion-primary")
            EV.latest_reports = lambda p: self.report("fusion-challenger-001", self.primary, "FUSION_OUTPERFORMING", 300, 20.0)
            with D.tx(self.eng.db):
                self.assertEqual(AN.lifecycle(self.eng, NOW + 11), [], "only a fully VALIDATED_IMPROVEMENT promotes")
            EV.latest_reports = lambda p: self.report("fusion-challenger-001", self.primary, "VALIDATED_IMPROVEMENT", 300, 20.0)
            with D.tx(self.eng.db):
                self.assertEqual(AN.lifecycle(self.eng, NOW + 12), [("cand-001", "PROMOTED")])
            self.assertEqual(self.eng.meta("primary_portfolio_id"), "fusion-challenger-001")
            self.assertEqual(self.eng.meta("previous_primary_portfolio_id"), "fusion-primary")
            self.assertIn("fusion-primary", [p["portfolio_id"] for p in self.eng.active_portfolios()], "the previous primary keeps running for rollback comparison")
            # monitoring: the promoted primary turns out worse than its predecessor
            EV.latest_reports = lambda p: self.report("fusion-challenger-001", "fusion-primary", "FUSION_UNDERPERFORMING", 40, 6.0)
            with D.tx(self.eng.db):
                self.assertEqual(AN.lifecycle(self.eng, NOW + 13), [("fusion-challenger-001", "ROLLED_BACK")])
            self.assertEqual(self.eng.meta("primary_portfolio_id"), "fusion-primary")
            self.assertEqual(rows(self.eng, "select status from fusion_candidates where candidate_id='cand-001'")[0]["status"], "ROLLED_BACK")
            frozen = rows(self.eng, "select params from fusion_policies where policy_id='frozen_baseline@1'")[0]["params"]
            self.assertEqual(json.loads(frozen), self.proto["policies"]["frozen_baseline@1"])
        finally:
            EV.latest_reports = orig

    def test_zzz_a_non_improving_challenger_is_rejected_and_stops_running(self):
        self.mistakes("DIRECTIONAL", "asset=BTC|side=1", 6)
        with D.tx(self.eng.db):
            acts = AN.lifecycle(self.eng, NOW + 20)
        cid = [a for a in acts if a[1] == "SHADOW_STARTED"]
        if not cid:
            self.skipTest("no new candidate was generated in this ordering")
        n = cid[0][0].split("-")[1]
        orig = EV.latest_reports
        try:
            EV.latest_reports = lambda p: self.report(f"fusion-challenger-{n}", self.eng.meta("primary_portfolio_id"), "COMPARABLE", 150, 10.0)
            with D.tx(self.eng.db):
                self.assertEqual(AN.lifecycle(self.eng, NOW + 21), [(cid[0][0], "REJECTED")])
        finally:
            EV.latest_reports = orig
        self.assertNotIn(f"fusion-challenger-{n}", [p["portfolio_id"] for p in self.eng.active_portfolios()])

    def test_bounds_clamp_and_unknown_categories_do_nothing(self):
        params = dict(self.eng.params("primary@1"), min_edge=0.06)
        new, ch = AN.propose(self.eng, params, dict(category="DIRECTIONAL", pattern="x"))
        self.assertLessEqual(new["min_edge"], 0.06)
        self.assertIsNone(AN.propose(self.eng, params, dict(category="INFRASTRUCTURE", pattern="x"))[0])
        self.assertEqual(AN.clamp(self.proto, "risk_aversion", 100.0), self.proto["learning"]["bounds"]["risk_aversion"][1])

    def test_infrastructure_faults_never_become_learning_patterns(self):
        self.mistakes("INFRASTRUCTURE", "unresolved_settlement", 8)
        self.assertNotIn("INFRASTRUCTURE", [p["category"] for p in AN.patterns(self.eng, 5)])

    def test_historical_screen_replay_uses_stored_alternatives(self):
        base = self.eng.params("primary@1")
        alts = [dict(leverage=0, ev_usd=0.0, risk_usd=0.0, p_liquidation=0.0, rejection=None)] + [
            dict(leverage=L, ev_usd=2.0 * L, risk_usd=3.0 * L, p_liquidation=0.0, rejection=None) for L in range(1, 21)]
        rows_ = [dict(target_ms=i, leverage=10, margin=500.0, pnl=-5.0, p_adjusted=0.7, alts=alts) for i in range(60)]
        safer = dict(base, risk_aversion=3.0, liq_penalty=3.0)
        res = AN.replay(self.eng, safer, base, rows_)
        self.assertEqual(len(res), 60)
        self.assertTrue(all(r[2] != r[1] for r in res), "a higher risk aversion changes the chosen leverage, and the approximate PnL scales with it")
        raised = AN.replay(self.eng, dict(base, min_edge=0.5), base, rows_)
        self.assertTrue(all(r[2] == 0.0 for r in raised), "an edge threshold above every stored edge removes every trade")


if __name__ == "__main__":
    unittest.main()
