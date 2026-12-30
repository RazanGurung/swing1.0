"""Specialist contract, registry and effective-member resolution. Pure unit tests; the pipeline is the real one."""
import copy
import unittest

import common  # noqa: F401
import pipeline as P
import specialists as SP
from configuration import load_protocol
from test_pipeline import MEMBERS, PRIMARY, PROTO, ctx, run

NOW = 399 * 14_400_000 + 900_000
TARGET = 400 * 14_400_000
AGE = 43_200_000


def report(m, p=0.7, **over):
    r = SP.from_member_forecast(m, p, "BTC", NOW - 300_000, TARGET)
    r.update(over)
    return r


def reg(**changes):
    r = SP.frozen_registry(PROTO)
    r["enabled"] = True
    r["specialists"] = copy.deepcopy(r["specialists"])
    for k, v in changes.items():
        if v is None:
            r["specialists"].pop(k, None)
        else:
            r["specialists"][k] = v
    return r


NEW = dict(version="1", type="DIRECTIONAL_MODEL", family="ml", status="ACTIVE")


class Contract(unittest.TestCase):
    def test_valid_report_is_available(self):
        self.assertEqual(SP.validate_report(report("price"), NOW, AGE, "BTC", TARGET)[0], "AVAILABLE")

    def test_each_defect_has_its_own_status_and_nothing_is_repaired(self):
        cases = [("direction_probability", 1.2, "INVALID"), ("direction_probability", float("nan"), "INVALID"), ("direction_probability", True, "INVALID"),
                 ("uncertainty", -0.1, "INVALID"), ("recommendation", "BUY", "INVALID"), ("schema", "v0", "INVALID"),
                 ("available_at_ms", NOW + 3_600_000, "FUTURE_DATED"), ("available_at_ms", TARGET + 1, "FUTURE_DATED"), ("asset", "ETH", "INVALID"), ("target_time_ms", TARGET + 14_400_000, "INVALID")]
        for k, v, want in cases:
            r = report("price")
            r[k] = v
            self.assertEqual(SP.validate_report(r, NOW, AGE, "BTC", TARGET)[0], want, k)
        self.assertEqual(SP.validate_report(report("price", available_at_ms=NOW - AGE - 10, issued_at_ms=NOW - AGE - 20), NOW, AGE, "BTC", TARGET)[0], "STALE")
        r = report("price")
        del r["evidence_digest"]
        self.assertEqual(SP.validate_report(r, NOW, AGE, "BTC", TARGET)[0], "INVALID")
        self.assertEqual(SP.validate_report(None, NOW, AGE)[0], "INVALID")

    def test_probability_one_half_is_a_valid_probability_with_full_uncertainty(self):
        r = report("price", 0.5)
        self.assertEqual(r["uncertainty"], 1.0)
        self.assertEqual(SP.validate_report(r, NOW, AGE, "BTC", TARGET)[0], "AVAILABLE")


class Registry(unittest.TestCase):
    def test_disabled_or_absent_registry_is_exactly_the_frozen_protocol(self):
        for r in (None, SP.frozen_registry(PROTO)):
            members, fams, prior, info = SP.effective(PROTO, r)
            self.assertEqual(members, PROTO["decision"]["model_members"])
            self.assertEqual(fams, PROTO["decision"]["families"])
            self.assertEqual((prior, info), ({}, None))

    def test_enabled_frozen_registry_reproduces_the_six(self):
        members, fams, prior, info = SP.effective(PROTO, reg())
        self.assertEqual(members, MEMBERS)
        self.assertEqual(fams, PROTO["decision"]["families"])
        self.assertEqual(prior, {})
        self.assertEqual(info["shadow"], [])

    def test_unsafe_registries_are_refused_not_repaired(self):
        bad = [reg(x=dict(NEW, status="BOGUS")), reg(x=dict(NEW, family="macro")), reg(x=dict(NEW, version="")), reg(**{"a|b": NEW})]
        for r in bad:
            with self.assertRaises(SP.RegistryError):
                SP.effective(PROTO, r)
        all_off = reg()
        for m in all_off["specialists"].values():
            m["status"] = "DISABLED"
        with self.assertRaises(SP.RegistryError):
            SP.effective(PROTO, all_off)
        with self.assertRaises(SP.RegistryError):
            SP.effective(PROTO, dict(reg(), schema="x"))

    def test_add_remove_shadow_retire(self):
        members, fams, prior, info = SP.effective(PROTO, reg(trend=NEW))
        self.assertEqual(members[-1], "trend")
        self.assertIn("trend", fams["ml"])
        self.assertTrue(all(k in prior for k in prior) and prior["activity|trend"] == SP.SAME_FAMILY_RHO and prior["trend|volume_reference"] == SP.CROSS_FAMILY_RHO)
        m2, _, _, i2 = SP.effective(PROTO, reg(trend=dict(NEW, status="SHADOW")))
        self.assertNotIn("trend", m2)
        self.assertEqual(i2["shadow"], ["trend"])
        m3, _, _, i3 = SP.effective(PROTO, reg(levels=dict(reg()["specialists"]["levels"], status="RETIRED")))
        self.assertNotIn("levels", m3)
        self.assertEqual(i3["disabled"], ["levels"])

    def test_registry_digest_changes_with_any_membership_change(self):
        a = SP.effective(PROTO, reg())[3]["digest"]
        self.assertNotEqual(a, SP.effective(PROTO, reg(trend=NEW))[3]["digest"])
        self.assertNotEqual(a, SP.effective(PROTO, reg(trend=dict(NEW, status="SHADOW")))[3]["digest"])

    def test_frozen_protocol_object_is_never_mutated(self):
        before = copy.deepcopy(PROTO)
        SP.effective(PROTO, reg(trend=NEW))
        self.assertEqual(before, PROTO)


class Resolution(unittest.TestCase):
    def reports(self, p=0.7, ms=MEMBERS):
        return {m: report(m, p) for m in ms}

    def test_missing_specialist_is_excluded_and_reported_never_neutral(self):
        rs = self.reports(ms=[m for m in MEMBERS if m != "levels"])
        patch, fc, un = SP.resolve(PROTO, reg(), rs, "BTC", TARGET, NOW, AGE)
        self.assertNotIn("levels", fc)
        self.assertEqual(un["levels"]["status"], "MISSING")
        self.assertNotIn("levels", patch["effective_members"])
        self.assertTrue(all(v == 0.7 for v in fc.values()))

    def test_future_dated_and_stale_reports_are_not_used(self):
        rs = self.reports()
        rs["price"] = report("price", available_at_ms=NOW + 10_000_000)
        rs["activity"] = report("activity", available_at_ms=NOW - AGE - 5, issued_at_ms=NOW - AGE - 9)
        _, fc, un = SP.resolve(PROTO, reg(), rs, "BTC", TARGET, NOW, AGE)
        self.assertEqual((un["price"]["status"], un["activity"]["status"]), ("FUTURE_DATED", "STALE"))
        self.assertEqual(sorted(fc), sorted(set(MEMBERS) - {"price", "activity"}))

    def test_shadow_specialist_is_scored_but_cannot_influence(self):
        rs = self.reports()
        rs["trend"] = report("trend", 0.9)
        patch, fc, _ = SP.resolve(PROTO, reg(trend=dict(NEW, status="SHADOW")), rs, "BTC", TARGET, NOW, AGE)
        self.assertNotIn("trend", fc)
        self.assertEqual(patch["specialist_registry"]["shadow_forecasts"], {"trend": 0.9})

    def test_disabled_registry_returns_no_patch_so_the_decision_is_unchanged(self):
        patch, fc, _ = SP.resolve(PROTO, None, self.reports(), "BTC", TARGET, NOW, AGE)
        self.assertEqual(patch, {})
        base = run(ctx(0.7))
        again = run(dict(ctx(0.7), **patch))
        self.assertEqual(base["stages"], again["stages"])
        self.assertEqual(SP.canonical(base), SP.canonical(again))


class InThePipeline(unittest.TestCase):
    def decide(self, registry, reports, weights=None):
        patch, fc, _ = SP.resolve(PROTO, registry, reports, "BTC", TARGET, NOW, AGE)
        c = ctx(forecasts=fc or None)
        if weights:
            c["inputs"]["weighting"].data["weights"] = weights
        return run(dict(c, **patch))

    def test_enabled_frozen_registry_gives_the_same_decision_as_no_registry(self):
        rs = {m: report(m, 0.7) for m in MEMBERS}
        a, b = run(ctx(0.7)), self.decide(reg(), rs)
        for k in ("action", "side", "leverage", "p_fused", "uncertainty", "ev_usd"):
            self.assertEqual(a[k], b[k], k)
        self.assertEqual([x["weight"] for x in a["inputs"]], [x["weight"] for x in b["inputs"]])

    def test_added_specialist_enters_the_fusion_with_a_recorded_weight(self):
        rs = {m: report(m, 0.6) for m in MEMBERS}
        rs["trend"] = report("trend", 0.95)
        r = self.decide(reg(trend=NEW), rs, weights={m: 1 / 7 for m in MEMBERS + ["trend"]})
        row = {x["member"]: x for x in r["inputs"]}
        self.assertIn("trend", row)
        self.assertEqual(row["trend"]["p_original"], 0.95)
        self.assertGreater(row["trend"]["weight"], 0)
        self.assertGreater(r["p_fused"], run(ctx(0.6))["p_fused"])
        mf = next(s for s in r["stages"] if s["stage"] == "MODEL_FORECASTS")
        self.assertEqual(mf["data"]["registry"]["members"][-1], "trend")

    def test_a_new_specialist_has_no_influence_until_weighting_has_evidence_for_it(self):
        rs = {m: report(m, 0.6) for m in MEMBERS}
        rs["trend"] = report("trend", 0.95)
        r = self.decide(reg(trend=NEW), rs)          # the champion weights know only the six
        row = {x["member"]: x for x in r["inputs"]}
        self.assertEqual((row["trend"]["eligible"], row["trend"]["exclusion_reason"], row["trend"]["weight"]), (0, "NO_WEIGHTING_EVIDENCE", 0.0))
        self.assertAlmostEqual(r["p_fused"], run(ctx(0.6))["p_fused"], places=12)

    def test_missing_added_specialist_degrades_without_a_neutral_fill(self):
        rs = {m: report(m, 0.7) for m in MEMBERS}
        r = self.decide(reg(trend=NEW), rs)
        self.assertNotIn("trend", [x["member"] for x in r["inputs"]])
        mf = next(s for s in r["stages"] if s["stage"] == "MODEL_FORECASTS")
        self.assertEqual(mf["data"]["registry"]["unavailable"]["trend"]["status"], "MISSING")

    def test_removing_a_specialist_removes_it_from_the_record(self):
        r = self.decide(reg(levels=dict(reg()["specialists"]["levels"], status="DISABLED")), {m: report(m, 0.7) for m in MEMBERS})
        self.assertNotIn("levels", [x["member"] for x in r["inputs"]])

    def test_no_valid_specialist_at_all_is_a_no_trade_not_a_guess(self):
        r = self.decide(reg(), {})
        self.assertEqual((r["action"], r["no_trade_reason"]), ("NO_TRADE", "NO_FORECASTS"))

    def test_direct_misuse_with_an_absent_active_member_fails_closed(self):
        c = ctx(0.7)
        c["effective_members"] = MEMBERS + ["trend"]
        r = run(c)
        self.assertEqual((r["action"], r["no_trade_reason"]), ("NO_TRADE", "SPECIALIST_FORECAST_UNAVAILABLE"))
        self.assertEqual(len(r["stages"]), 22)

    def test_leverage_ceiling_still_holds_with_extra_specialists(self):
        rs = {m: report(m, 0.99) for m in MEMBERS}
        rs["trend"] = report("trend", 0.99)
        r = self.decide(reg(trend=NEW), rs, weights={m: 1 / 7 for m in MEMBERS + ["trend"]})
        self.assertLessEqual(r["leverage"], 20)


if __name__ == "__main__":
    unittest.main()
