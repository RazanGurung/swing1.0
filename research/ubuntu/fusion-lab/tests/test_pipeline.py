"""Pure unit tests of the 22-stage decision (no database, no simulator)."""
import copy
import math
import unittest

import common  # noqa: F401
import adapters as A
import pipeline as P
from configuration import MAX_LEVERAGE, LeverageError, check_leverage, load_protocol

PROTO, _ = load_protocol()
PRIMARY = PROTO["policies"]["primary@1"]
MEMBERS = PROTO["decision"]["model_members"]


def inp(engine, status=A.AVAILABLE, reason="", data=None):
    return A.Input(engine, status, reason, generated_ms=1, snapshot_id="s", data=data or {})


def ctx(p=0.70, **over):
    fc = {m: p for m in MEMBERS}
    c = dict(asset="BTC", slot=398, target_ms=400 * 14_400_000, now=399 * 14_400_000 + 900_000, issued_ms=399 * 14_400_000 + 600_000, forecasts=fc, central=dict(p=0.6, decision="long"),
             inputs={"regime": inp("regime", data=dict(regime="bullish_normal")), "rehabilitation": inp("rehabilitation", data=dict(levels={m: "FUSION_RESEARCH_ELIGIBLE" for m in MEMBERS})),
                     "weighting": inp("weighting", data=dict(weights={m: 1 / 6 for m in MEMBERS}, policy_id="w@1", p=0.7)),
                     "risk": inp("risk", data=dict(decision="LONG", recommended_leverage=5, maximum_feasible_leverage=15, risk_budget_usd=100.0)),
                     "execution": inp("execution", data=dict(entry_action="ENTER_NOW", entry_policy="immediate", exit_policy="central", leverage=5))},
             market=dict(sigma_1h=0.003, mark=60000.0, maximum=40, funding_rate=0.00001, bid=59998.0, ask=60002.0, samples=48, reason=None),
             portfolio=dict(equity=10000.0, peak=10000.0, cash=10000.0, base_margin=500.0, open=[]), regime_skill={}, correlation={}, knowledge=None)
    c.update(over)
    return c


def run(c=None, params=None, pid="fusion-primary"):
    return P.decide(c or ctx(), "primary@1", dict(PRIMARY, **(params or {})), PROTO, pid)


class Stages(unittest.TestCase):
    def test_all_22_stages_in_order_for_trade_and_no_trade(self):
        for c in (ctx(0.70), ctx(0.50), ctx(forecasts=None)):
            r = run(c)
            self.assertEqual([s["stage"] for s in r["stages"]], list(P.STAGES))
            self.assertEqual(len(r["stages"]), 22)

    def test_trade_has_reasoned_leverage_within_ceiling(self):
        r = run()
        self.assertEqual(r["action"], "TRADE")
        self.assertTrue(1 <= r["leverage"] <= MAX_LEVERAGE)
        self.assertEqual(r["side"], 1)
        chosen = [a for a in r["alternatives"] if a.get("chosen")]
        self.assertEqual(len(chosen), 1)
        self.assertEqual(chosen[0]["leverage"], r["leverage"])
        self.assertEqual({a["leverage"] for a in r["alternatives"]}, set(range(0, 21)))
        self.assertTrue(all(a["rejection"] or a.get("chosen") for a in r["alternatives"]), "every non-chosen alternative must say why it was rejected")

    def test_no_trade_is_a_real_decision_for_weak_evidence(self):
        r = run(ctx(0.51))
        self.assertEqual(r["action"], "NO_TRADE")
        self.assertEqual(r["leverage"], 0)
        self.assertIn(r["no_trade_reason"], ("EDGE_DOES_NOT_COVER_COSTS", "EDGE_BELOW_MINIMUM"))

    def test_deterministic_and_hash_stable(self):
        a, b = run(), run()
        self.assertEqual(a["hash"], b["hash"])
        self.assertNotEqual(a["hash"], run(ctx(0.72))["hash"])

    def test_short_side(self):
        r = run(ctx(0.30))
        self.assertEqual((r["action"], r["side"]), ("TRADE", -1))

    def test_confidence_is_not_mapped_to_leverage(self):
        """Higher confidence may raise the optimum, but the choice is the argmax of a priced action space, so a risk cap binds regardless of confidence."""
        cap = ctx(0.95, inputs=dict(ctx()["inputs"], risk=inp("risk", data=dict(decision="LONG", recommended_leverage=3, maximum_feasible_leverage=3, risk_budget_usd=100.0))))
        self.assertLessEqual(run(cap)["leverage"], 3)
        high_vol = ctx(0.95, market=dict(ctx()["market"], sigma_1h=0.02))
        self.assertLess(run(high_vol)["leverage"], run(ctx(0.95))["leverage"])

    def test_leverage_ceiling_validation(self):
        for good in (0, 1, 10, 20, 5.0):
            check_leverage(good)
        for bad in (-1, 21, 100, 2.5, float("nan"), float("inf"), "5", None, True, [3]):
            with self.assertRaises(LeverageError, msg=repr(bad)):
                check_leverage(bad)
        with self.assertRaises(LeverageError):
            check_leverage(0, allow_zero=False)

    def test_fixed_1x_ablation_uses_only_one_x_or_nothing(self):
        r = run(params=dict(fixed_leverage=1))
        self.assertIn(r["leverage"], (0, 1))
        self.assertEqual({a["leverage"] for a in r["alternatives"]}, {0, 1})


class EngineInputs(unittest.TestCase):
    def test_unknown_regime_is_not_sideways_and_uses_regime_free_fallback(self):
        c = ctx()
        c["inputs"]["regime"] = A.Input("regime", A.UNKNOWN_REGIME, "abstained", data=dict(regime=None))
        r = run(c)
        self.assertIsNone(r["regime"])
        self.assertEqual(r["regime_fallback"], "UNKNOWN_REGIME")
        stage = next(s for s in r["stages"] if s["stage"] == "REGIME_CONTEXT")
        self.assertEqual(stage["status"], "FALLBACK")
        self.assertNotIn("sideways", stage["summary"].replace("never treated as sideways", ""))

    def test_missing_stale_regime_records_fallback(self):
        for st in (A.MISSING, A.STALE, A.INVALID, A.FUTURE):
            c = ctx()
            c["inputs"]["regime"] = A.Input("regime", st, "x")
            r = run(c)
            self.assertEqual(r["regime_fallback"], "REGIME_UNAVAILABLE")
            self.assertIn(("regime", st), [(u["engine"], u["status"]) for u in r["engine_usage"]])

    def test_regime_conditioned_member_skill_changes_weights_only_with_evidence(self):
        skill = {("bullish_normal", m): (50, 0.20 if m == "price" else 0.30) for m in MEMBERS}
        a = run(ctx(skill_ := 0.7, regime_skill=skill))
        b = run(ctx(0.7, regime_skill={}))
        wa = {i["member"]: i["weight"] for i in a["inputs"]}
        wb = {i["member"]: i["weight"] for i in b["inputs"]}
        self.assertGreater(wa["price"], wb["price"])
        self.assertEqual(b["regime_fallback"], "REGIME_EVIDENCE_THIN")
        self.assertIsNone(a["regime_fallback"])

    def test_rejected_model_has_zero_influence_and_candidate_does_not_restore_it(self):
        levels = {m: "FUSION_RESEARCH_ELIGIBLE" for m in MEMBERS}
        levels["price"] = "REJECTED"
        c = ctx(0.7)
        c["inputs"]["rehabilitation"] = inp("rehabilitation", data=dict(levels=levels))
        c["forecasts"]["price"] = 0.99
        r = run(c)
        w = {i["member"]: i for i in r["inputs"]}
        self.assertEqual(w["price"]["weight"], 0.0)
        self.assertEqual(w["price"]["eligible"], 0)
        self.assertEqual(w["price"]["exclusion_reason"], "REJECTED_BY_REHABILITATION")
        self.assertEqual(w["price"]["p_original"], 0.99, "the original forecast is retained")
        self.assertAlmostEqual(r["p_fused"], 0.7, places=6)
        for lv in ("UNDER_REHABILITATION",):
            levels["price"] = lv
            c["inputs"]["rehabilitation"] = inp("rehabilitation", data=dict(levels=levels))
            self.assertGreater(run(c)["p_fused"], 0.7)        # reduced but not zero influence

    def test_all_models_excluded_is_a_no_trade(self):
        c = ctx()
        c["inputs"]["rehabilitation"] = inp("rehabilitation", data=dict(levels={m: "REJECTED" for m in MEMBERS}))
        r = run(c)
        self.assertEqual((r["action"], r["no_trade_reason"]), ("NO_TRADE", "ALL_MODELS_EXCLUDED"))
        self.assertEqual(len(r["stages"]), 22)

    def test_correlated_members_are_not_double_counted(self):
        base = {m: 0.5 for m in MEMBERS}
        base.update(price=0.9, activity=0.9, combined=0.9)           # three correlated ML members shout "up"
        c = ctx(0.5, forecasts=base)
        c["inputs"]["weighting"] = inp("weighting", status=A.MISSING)        # baseline weights
        r = run(c, params=dict(min_edge=0.0, hurdle_usd=-1e9))
        naive = sum(base[m] * (0.5 / 3) for m in ("price", "activity", "combined")) + sum(base[m] * (0.5 / 3) for m in ("structure", "levels", "volume_reference"))
        self.assertLess(r["p_fused"], naive, "correlated ML members must be shrunk relative to a naive family-equal average")

    def test_weighting_champion_used_when_available_and_fallback_when_not(self):
        r = run()
        self.assertEqual(next(u for u in r["engine_usage"] if u["engine"] == "weighting")["used"], 1)
        c = ctx()
        c["inputs"]["weighting"] = A.Input("weighting", A.FALLBACK, "fallback_required")
        r = run(c)
        u = next(u for u in r["engine_usage"] if u["engine"] == "weighting")
        self.assertEqual((u["used"], u["fallback"]), (0, "CONSERVATIVE_BASELINE"))
        self.assertGreater(r["uncertainty"], run()["uncertainty"], "thin evidence raises uncertainty")

    def test_risk_engine_can_only_lower_the_cap(self):
        c = ctx(0.9)
        c["inputs"]["risk"] = inp("risk", data=dict(decision="LONG", recommended_leverage=2, maximum_feasible_leverage=4, risk_budget_usd=100.0))
        r = run(c)
        self.assertLessEqual(r["leverage"], 4)
        rej = {a["leverage"]: a["rejection"] for a in r["alternatives"]}
        self.assertEqual(rej[10], "RISK_ENGINE_CAP_4")
        # the risk engine NEVER raises the ceiling
        c["inputs"]["risk"] = inp("risk", data=dict(decision="LONG", recommended_leverage=20, maximum_feasible_leverage=20, risk_budget_usd=1e9))
        self.assertLessEqual(run(c)["leverage"], 20)

    def test_risk_engine_no_trade_raises_the_hurdle(self):
        c = ctx(0.62)
        base = run(c)
        c["inputs"]["risk"] = inp("risk", data=dict(decision="NO_TRADE", recommended_leverage=0, maximum_feasible_leverage=10, risk_budget_usd=100.0))
        r = run(c)
        self.assertGreaterEqual(base["score_usd"] or 0, (r["score_usd"] or 0))

    def test_execution_plan_and_frozen_exit_policy(self):
        c = ctx()
        c["inputs"]["execution"] = inp("execution", data=dict(entry_action="WAIT", entry_policy="staged", exit_policy="hybrid", leverage=3))
        r = run(c)
        self.assertEqual(r["plan"]["entry"]["kind"], "staged")
        self.assertEqual(len(r["plan"]["entry"]["tranches"]), 2)
        self.assertEqual(r["plan"]["exit"]["kind"], "hybrid")
        self.assertIn("thesis", r["plan"])
        c["inputs"]["execution"] = inp("execution", data=dict(entry_action="x", entry_policy="telepathy", exit_policy="martingale", leverage=3))
        r = run(c)
        self.assertEqual(r["plan"]["exit"]["kind"], "central", "an exit policy outside the approved set is never adopted")
        self.assertEqual(r["plan"]["entry"]["kind"], "immediate")

    def test_missing_every_engine_still_decides_with_recorded_fallbacks(self):
        c = ctx()
        for e in ("regime", "rehabilitation", "weighting", "risk", "execution"):
            c["inputs"][e] = A.Input(e, A.MISSING, "not published")
        r = run(c)
        five = [u for u in r["engine_usage"] if u["engine"] != "knowledge"]
        self.assertEqual(len(five), 5)
        self.assertTrue(all(u["used"] == 0 and u["fallback"] for u in five))
        self.assertGreaterEqual(r["uncertainty"], 0.15)      # forecast-evidence fallbacks (regime, rehabilitation, weighting) raise uncertainty

    def test_knowledge_veto_and_fail_open(self):
        veto = lambda action: A.Input("knowledge", A.AVAILABLE, data=dict(active=[dict(test="trend_filter", key="k")], shadow=[]))
        r = run(ctx(knowledge=veto))
        self.assertEqual((r["action"], r["no_trade_reason"]), ("NO_TRADE", "KNOWLEDGE_VETO"))
        shadow_only = lambda action: A.Input("knowledge", A.AVAILABLE, data=dict(active=[], shadow=[dict(test="x", key="k")]))
        self.assertEqual(run(ctx(knowledge=shadow_only))["action"], "TRADE")
        stale = lambda action: A.Input("knowledge", A.STALE, "stale")
        self.assertEqual(run(ctx(knowledge=stale))["action"], "TRADE")


class MarketAndCapital(unittest.TestCase):
    def test_missing_market_evidence_is_unresolved_not_zero(self):
        c = ctx(market=dict(sigma_1h=None, mark=1, maximum=40, funding_rate=None, bid=None, ask=None, samples=3, reason="only 3 hourly returns observed"))
        r = run(c)
        self.assertEqual(r["no_trade_reason"], "INSUFFICIENT_MARKET_EVIDENCE")

    def test_unknown_funding_is_costed_conservatively(self):
        a = run(ctx(0.62, market=dict(ctx()["market"], funding_rate=None)))
        b = run(ctx(0.62, market=dict(ctx()["market"], funding_rate=0.0)))
        sa = next(s for s in a["stages"] if s["stage"] == "EXPECTED_VALUE")["data"]
        sb = next(s for s in b["stages"] if s["stage"] == "EXPECTED_VALUE")["data"]
        self.assertGreater(sa["cost"], sb["cost"])
        self.assertFalse(sa["funding_known"])

    def test_drawdown_scales_then_pauses(self):
        scaled = run(ctx(portfolio=dict(equity=9600.0, peak=10000.0, cash=9600.0, base_margin=500.0, open=[])))
        self.assertEqual(scaled["margin_usd"], 250.0)
        paused = run(ctx(portfolio=dict(equity=9000.0, peak=10000.0, cash=9000.0, base_margin=500.0, open=[])))
        self.assertEqual(paused["no_trade_reason"], "DRAWDOWN_PAUSE")

    def test_no_stacking_and_capital_checks(self):
        r = run(ctx(portfolio=dict(equity=10000.0, peak=10000.0, cash=10000.0, base_margin=500.0, open=[dict(asset="BTC", side=1, risk_usd=50.0, notional=2000.0)])))
        self.assertEqual(r["no_trade_reason"], "ALREADY_EXPOSED")
        r = run(ctx(portfolio=dict(equity=10000.0, peak=10000.0, cash=100.0, base_margin=500.0, open=[])))
        self.assertEqual(r["no_trade_reason"], "INSUFFICIENT_CAPITAL")

    def test_correlated_other_asset_exposure_tightens_portfolio_risk(self):
        free = run(ctx(0.8))
        loaded = run(ctx(0.8, portfolio=dict(equity=10000.0, peak=10000.0, cash=9500.0, base_margin=500.0, open=[dict(asset="ETH", side=1, risk_usd=250.0, notional=5000.0)])))
        self.assertLessEqual(loaded["leverage"], free["leverage"])
        reasons = {a["rejection"] for a in loaded["alternatives"]}
        self.assertTrue(reasons & {"PORTFOLIO_RISK_CAP", "TRADE_RISK_BUDGET"} or loaded["leverage"] < free["leverage"])

    def test_prospective_window_is_30_minutes(self):
        c = ctx()
        self.assertEqual(run(c)["provenance"], "PROSPECTIVE_SHADOW")
        late = ctx(now=c["issued_ms"] + 31 * 60_000)
        self.assertEqual(run(late)["provenance"], "HISTORICAL_RECONSTRUCTION")
        after_target = ctx(now=c["target_ms"] + 1000)
        self.assertEqual(run(after_target)["provenance"], "HISTORICAL_RECONSTRUCTION")


if __name__ == "__main__":
    unittest.main()
