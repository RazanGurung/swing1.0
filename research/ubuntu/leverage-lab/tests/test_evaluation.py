"""Independent evaluation, mistake memory and the bounded challenger lifecycle."""
import json
import unittest

import analysis as AN
import common as C
import configuration as CF
import evaluator as EV
import portfolios as PF
import stats
from common import B

PROTO = CF.load_protocol()[0]
FAR = 10 ** 13


def ser(pnls, step=B, conf=True, start=0):
    return {f"o{i}": dict(pnl=p, liq=False, confirmed=conf, slot=i // 2 + start, asset="BTC" if i % 2 else "ETH", decided_ms=i * step // 2, margin=500, leverage=3, action="TRADE") for i, p in enumerate(pnls)}


class Conclusions(unittest.TestCase):
    def cmp(self, a, b):
        return EV.compare(None, "A", "B", PROTO, ser(a), ser(b))

    def test_too_few_matched_is_insufficient(self):
        self.assertEqual(self.cmp([1] * 5, [0] * 5)["conclusion"], "INSUFFICIENT_EVIDENCE")

    def test_before_the_conclusion_threshold_it_is_only_collecting(self):
        r = self.cmp([5.0] * 40, [0.0] * 40)
        self.assertEqual(r["conclusion"], "COLLECTING_EVIDENCE")
        self.assertIn("preliminary", r["reason"])

    def test_clear_improvement_is_outperforming_but_not_validated_without_16_weeks(self):
        a, b = [5.0 + (i % 3) for i in range(160)], [0.0] * 160
        r = EV.compare(None, "A", "B", PROTO, ser(a), ser(b))
        self.assertEqual(r["conclusion"], "OUTPERFORMING")
        v = EV.validate(r, 0.001, PROTO)
        self.assertEqual(v["conclusion"], "OUTPERFORMING")                     # 160 half-slots span far less than 16 weeks
        self.assertTrue(any("prospective weeks" in w for w in v["validation_blockers"]))

    def test_validated_only_when_every_requirement_holds(self):
        step = 7 * 86_400_000 * 17 // 160 * 2                                   # spans > 16 weeks
        a, b = [5.0 + (i % 3) for i in range(160)], [0.0] * 160
        r = EV.compare(None, "A", "B", PROTO, ser(a, step), ser(b, step))
        self.assertEqual(EV.validate(r, 0.001, PROTO)["conclusion"], "VALIDATED_IMPROVEMENT")
        self.assertEqual(EV.validate(r, 0.2, PROTO)["conclusion"], "OUTPERFORMING")                       # Holm p too large
        r2 = EV.compare(None, "A", "B", PROTO, ser(a, step, conf=False), ser(b, step))
        self.assertIn("too little confirmed", " ".join(EV.validate(r2, 0.001, PROTO)["validation_blockers"]))

    def test_extra_liquidations_block_validation(self):
        step = 7 * 86_400_000 * 17 // 160 * 2
        a, b = ser([5.0 + (i % 3) for i in range(160)], step), ser([0.0] * 160, step)
        a["o3"]["liq"] = True
        r = EV.compare(None, "A", "B", PROTO, a, b)
        self.assertIn("more liquidations", " ".join(EV.validate(r, 0.001, PROTO).get("validation_blockers", [])))

    def test_underperformance_and_comparable(self):
        self.assertEqual(self.cmp([-5.0 - (i % 3) for i in range(160)], [0.0] * 160)["conclusion"], "UNDERPERFORMING")
        self.assertEqual(self.cmp([0.1 * ((-1) ** i) for i in range(160)], [0.0] * 160)["conclusion"], "COMPARABLE")

    def test_unmatched_opportunities_are_ignored_not_zero_filled(self):
        a, b = ser([5.0] * 120), ser([0.0] * 60)
        self.assertEqual(EV.compare(None, "A", "B", PROTO, a, b)["matched"], 60)

    def test_btc_and_eth_of_one_slot_are_one_independent_observation(self):
        a, b = ser([4.0] * 20), ser([0.0] * 20)
        r = EV.compare(None, "A", "B", PROTO, a, b)
        self.assertEqual(r["slots"], 10)

    def test_holm_correction_is_monotone_and_conservative(self):
        adj = stats.holm([0.01, 0.04, 0.03])
        self.assertTrue(all(x >= p for x, p in zip(adj, [0.01, 0.04, 0.03])))
        self.assertAlmostEqual(adj[0], 0.03)

    def test_reconstructed_opportunities_never_count_toward_conclusions(self):
        tmp, eng = C.fresh_engine()
        for slot in range(100, 112):
            C.add_opp(eng, slot, C.grid(lambda l, m: (5.0, 0)), provenance="HISTORICAL_RECONSTRUCTION")
        PF.build_examples(eng, FAR)
        PF.run(eng, FAR)
        self.assertEqual(EV.series(eng.db, "lev-fixed-3x", True), {})
        self.assertEqual(len(EV.series(eng.db, "lev-fixed-3x", False)), 12)


class Mistakes(C.Base):
    def setUp(self):
        self.tmp, self.eng = C.fresh_engine()

    def make(self, n, f, orig, vol="HIGH", regime="chop"):
        for s in range(100, 100 + n):
            C.add_opp(self.eng, s, C.grid(f), vol=vol, regime=regime, orig=orig, fusion_id=f"F{s}")
        PF.build_examples(self.eng, FAR)

    def fake_fusion(self, pnl, status="SETTLED"):
        import sources
        sources.fusion_results = lambda db, ids: {i: dict(net_pnl_usd=pnl, status=status, leverage=10, margin_usd=500.0, evidence="CONFIRMED") for i in ids}

    def test_overleverage_and_avoidable_liquidation_are_found_with_the_alternative(self):
        self.make(6, lambda l, m: (-m * 0.5, 1) if l >= 8 else (m * l * 0.002, 0), ("TRADE", 10, 500.0))
        self.fake_fusion(-500.0, "LIQUIDATED")
        self.assertGreater(AN.detect(self.eng, FAR), 0)
        kinds = {r["kind"] for r in self.eng.db.execute("select kind from leverage_mistakes")}
        self.assertIn("AVOIDABLE_LIQUIDATION", kinds)
        m = dict(self.eng.db.execute("select * from leverage_mistakes where kind='AVOIDABLE_LIQUIDATION' limit 1").fetchone())
        self.assertLess(m["alternative_leverage"], 10)
        self.assertGreater(m["estimated_regret"], 0)
        self.assertEqual(m["original_leverage"], 10)

    def test_one_regret_is_not_a_validated_mistake_but_repetition_is_recorded(self):
        self.make(6, lambda l, m: (-m * 0.5, 1) if l >= 8 else (m * l * 0.002, 0), ("TRADE", 10, 500.0))
        self.fake_fusion(-500.0, "LIQUIDATED")
        AN.detect(self.eng, FAR)
        st = [r[0] for r in self.eng.db.execute("select validation_status from leverage_mistakes where kind='AVOIDABLE_LIQUIDATION' order by mistake_id")]
        self.assertEqual(st[0], "RETROSPECTIVE_REGRET_ONLY")
        self.assertIn("RECURRING_NEEDS_VALIDATION", st)                      # only after the recurrence threshold
        self.assertEqual(st.index("RECURRING_NEEDS_VALIDATION"), self.eng.proto["learning"]["min_recurring_mistakes"] - 1)

    def test_underleverage_found_when_a_winning_trade_could_have_earned_more(self):
        self.make(6, lambda l, m: (m * l * 0.002, 0), ("TRADE", 2, 500.0))
        self.fake_fusion(10.0)
        AN.detect(self.eng, FAR)
        self.assertIn("UNDERLEVERAGE", {r[0] for r in self.eng.db.execute("select kind from leverage_mistakes")})

    def test_missed_trade_when_most_alternatives_would_have_paid(self):
        self.make(3, lambda l, m: (m * 0.05, 0), ("NO_TRADE", 0, None))
        self.fake_fusion(0.0)
        AN.detect(self.eng, FAR)
        self.assertIn("MISSED_TRADE", {r[0] for r in self.eng.db.execute("select kind from leverage_mistakes")})

    def test_detection_is_idempotent(self):
        self.make(3, lambda l, m: (-m * 0.5, 1) if l >= 8 else (m * l * 0.002, 0), ("TRADE", 10, 500.0))
        self.fake_fusion(-500.0, "LIQUIDATED")
        AN.detect(self.eng, FAR)
        n = self.eng.db.execute("select count(*) from leverage_mistakes").fetchone()[0]
        self.assertEqual(AN.detect(self.eng, FAR), 0)
        self.assertEqual(self.eng.db.execute("select count(*) from leverage_mistakes").fetchone()[0], n)

    def tearDown(self):
        import importlib
        import sources
        importlib.reload(sources)


class Challengers(C.Base):
    def setUp(self):
        self.tmp, self.eng = C.fresh_engine()
        PF.ensure(self.eng)

    def test_mutations_are_bounded_and_cannot_touch_the_ceiling(self):
        base = CF.load_protocol()[0]["policies"]["joint@1"]
        for kind in ("OVERLEVERAGE", "AVOIDABLE_LIQUIDATION", "MARGIN_TOO_LARGE", "UNNECESSARY_TRADE", "UNDERLEVERAGE", "MARGIN_TOO_SMALL", "MISSED_TRADE"):
            p = AN.mutate(PROTO, base, kind)
            for k, (lo, hi) in PROTO["learning"]["bounds"].items():
                self.assertTrue(lo <= p[k] <= hi, (kind, k))
                if base[k]:
                    self.assertLessEqual(abs(p[k] - base[k]) / base[k], PROTO["learning"]["max_step_fraction"] + 1e-9)
            self.assertEqual(set(p), set(base))                               # no new parameter, no generated code
            self.assertNotIn("max_leverage", p)

    def test_challenger_needs_a_recurring_pattern(self):
        for i in range(3):
            self._mistake(i)
        self.assertEqual(AN.propose(self.eng, FAR), 0)
        for i in range(3, 6):
            self._mistake(i)
        self.assertEqual(AN.propose(self.eng, FAR), 1)
        self.assertEqual(AN.propose(self.eng, FAR), 0)                        # no duplicate for the same pattern

    def _mistake(self, i):
        oid = C.add_opp(self.eng, 200 + i, {(5, 500.0): (1.0, 0)})
        self.eng.db.execute("INSERT INTO leverage_mistakes(opportunity_id,kind,pattern,recurrence_count,validation_status,at_ms,estimated_regret) VALUES(?,?,?,?,?,?,?)",
                            (oid, "OVERLEVERAGE", "OVERLEVERAGE|BTC|HIGH|chop", i + 1, "X", 1, 20.0))

    def test_cap_on_active_challengers(self):
        cap = PROTO["learning"]["max_challengers"]
        for i in range(cap + 3):
            self.eng.db.execute("INSERT INTO leverage_policy_versions VALUES(?,?,?,?,?,?,?,?,?,?)", (f"p{i}", "{}", f"h{i}", None, 1, None, None, None, None, None))
            self.eng.db.execute("INSERT INTO leverage_challengers VALUES(?,?,?,?,?,?,?,?,?)", (f"c{i}", f"p{i}", "joint@1", "{}", f"x{i}", 1, "HISTORICAL_RESEARCH", "ACTIVE", None))
        for i in range(6):
            self._mistake(i)
        self.assertEqual(AN.propose(self.eng, FAR), 0)

    def test_promotion_requires_independent_validated_improvement(self):
        self._challenger_in_shadow()
        # an OUTPERFORMING but not validated report is not enough
        self._report("OUTPERFORMING", matched=500, weeks=30)
        AN.advance(self.eng, FAR)
        self.assertEqual(self.eng.meta("adaptive_policy"), "adaptive_champion@1")
        self._report("VALIDATED_IMPROVEMENT", matched=50, weeks=30)          # validated but too few matched
        AN.advance(self.eng, FAR)
        self.assertEqual(self.eng.meta("adaptive_policy"), "adaptive_champion@1")
        self._report("VALIDATED_IMPROVEMENT", matched=500, weeks=30)
        AN.advance(self.eng, FAR)
        self.assertEqual(self.eng.meta("adaptive_policy"), "challenger-t@1")
        self.assertEqual(self.eng.db.execute("select count(*) from leverage_promotions").fetchone()[0], 1)
        # the frozen champion is untouched
        self.assertEqual(PF.policy_params(self.eng, "frozen_champion@1"), PROTO["policies"]["joint@1"])

    def test_rollback_restores_the_previous_policy_when_the_promoted_one_underperforms(self):
        self._challenger_in_shadow()
        self._report("VALIDATED_IMPROVEMENT", matched=500, weeks=30)
        AN.advance(self.eng, FAR)
        self.assertEqual(self.eng.meta("adaptive_policy"), "challenger-t@1")
        self.eng.set_meta("adaptive_promoted_ms", 0)
        for slot in range(300, 345):
            C.add_opp(self.eng, slot, C.grid(lambda l, m: (-2.0 * l if l > 1 else 1.0, 0)))
        PF.build_examples(self.eng, FAR)
        # force the adaptive portfolio to lose to the frozen one in the monitor's view
        for pid, pnl in (("lev-adaptive-champion", -5.0), ("lev-frozen-champion", 5.0)):
            for slot in range(300, 345):
                oid = f"O-synth-BTC-{slot}"
                self.eng.db.execute("INSERT INTO leverage_positions VALUES(?,?,NULL,'TRADE',3,500.0,1,2,?,'SETTLED',NULL,?,NULL)", (pid, oid, pnl + (slot % 3) * 0.1, slot * B))
        r = AN.monitor(self.eng, FAR)
        self.assertIsNotNone(r)
        self.assertEqual(self.eng.meta("adaptive_policy"), "adaptive_champion@1")
        self.assertEqual(self.eng.db.execute("select count(*) from leverage_rollbacks").fetchone()[0], 1)

    def _challenger_in_shadow(self):
        PF.register_policy(self.eng, "challenger-t@1", dict(PROTO["policies"]["joint@1"], lambda_liq=1.25), parent="joint@1")
        self.eng.db.execute("INSERT INTO leverage_challengers VALUES('C-t','challenger-t@1','adaptive_champion@1','{}','h',1,'PROSPECTIVE_SHADOW','ACTIVE','lev-challenger-t')")
        self.eng.db.execute("INSERT INTO leverage_portfolios VALUES('lev-challenger-t','CHALLENGER','challenger-t@1','{}',0,10000.0,'t')")

    def _report(self, conclusion, matched, weeks):
        self.eng.db.execute("INSERT INTO leverage_evaluations(at_ms,window,subject,versus,question,conclusion,body) VALUES(1,'prospective','lev-challenger-t','lev-adaptive-champion','Q9',?,?)",
                            (conclusion, json.dumps(dict(conclusion=conclusion, matched=matched, weeks=weeks))))


if __name__ == "__main__":
    unittest.main()
