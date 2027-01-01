"""Pattern discovery (direction, regime, episodes, leverage, no-stacking, uncertainty, consensus) and the reconciliation against an audit fixture. Synthetic data; the real-study run is documented separately."""
import csv
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import study_fixture as SF  # noqa: E402

from promotionlab.evolution import episodes as EP, findings as FD, reconcile as RC, studies as SU  # noqa: E402

SEALED = SF.FIRST + 60 * SF.WIDTH
COLS = ["Week", "Slot", "Entry UTC", "Regime", "Side", "Leverage", "Net USD", "At 1x USD", "Gross USD", "Fees and slippage USD", "Keep earliest nonoverlap", "Original missing-input gate",
        "Raw direction correct"] + list(EP.AuditCsv.MEMBERS)


def write_audit(path, opps, asset="ETH", at_1x=None, tamper=False):
    import datetime as dt
    weeks = sorted({r["week"] for r in opps})
    ts = sorted((t for t in FD.trades_of(opps) if t["asset"] == asset), key=lambda t: t["slot"])
    lk = {(r["asset"], r["slot"]): r for r in opps}
    last, out = -9, []
    for t in ts:
        keep = t["slot"] - last >= 2
        last = t["slot"] if keep else last
        arm = lk[(t["asset"], t["slot"])]["arms"]["missing"]
        gate = "TRADE" if arm["lev"] > 0 else (arm["reason"] or "EDGE_DOES_NOT_COVER_COSTS")
        net = t["pnl"] + (1.0 if tamper and t is ts[0] else 0.0)
        m = {k: 0.55 + 0.001 * (t["slot"] % 7) * (i + 1) for i, k in enumerate(EP.AuditCsv.MEMBERS)}
        out.append({"Week": weeks.index(t["week"]) + 1, "Slot": t["slot"], "Entry UTC": (dt.datetime(1970, 1, 1) + dt.timedelta(seconds=(t["slot"] + 2) * 14400)).strftime("%Y-%m-%d %H:%M"),
                    "Regime": t["regime"], "Side": "LONG" if t["side"] == 1 else "SHORT", "Leverage": t["lev"], "Net USD": net, "At 1x USD": net / t["lev"] if at_1x is None else at_1x,
                    "Gross USD": net + 2.0, "Fees and slippage USD": 2.0, "Keep earliest nonoverlap": keep, "Original missing-input gate": gate, "Raw direction correct": t["win"], **m})
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, COLS)
        w.writeheader()
        w.writerows(out)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        SF.make_study(self.root / "v2", weeks=20, eth_loser=True, seed=3)
        self.opps = SU.IntelligenceV2(self.root / "v2", sealed_from=SEALED).opportunities()

    def tearDown(self):
        self.tmp.cleanup()


class Discovery(Base):
    def test_one_sided_trades_are_compared_with_the_whole_population(self):
        p = EP.direction_profile(self.opps, "ETH")
        self.assertEqual(p["opportunities"], sum(1 for r in self.opps if r["asset"] == "ETH"))
        self.assertIn("long_leaning", p["sides"])
        self.assertIn("short_leaning", p["sides"])
        self.assertIn("not by itself evidence", p["note"])
        ids = {e["id"] for e in p["competing_explanations"]}
        self.assertTrue({"SELECTION_ASYMMETRY", "MEAN_FORECAST_BIAS", "GENUINE_BULLISH_MARKET"} <= ids)

    def test_selection_asymmetry_is_decided_by_pass_rates_not_assumed(self):
        mk = lambda p, lev: dict(asset="ETH", slot=1, y=1, week=1, arms={"full": dict(p=p, lev=lev, side=1 if p >= .5 else -1, reason=None if lev else "EDGE_DOES_NOT_COVER_COSTS", fallbacks=[])})
        sym = [mk(0.6, 2)] * 5 + [mk(0.4, 2)] * 5 + [mk(0.6, 0)] * 5 + [mk(0.4, 0)] * 5
        st = {e["id"]: e["status"] for e in EP.direction_profile(sym, "ETH")["competing_explanations"]}
        self.assertEqual(st["SELECTION_ASYMMETRY"], "NOT_SUPPORTED")
        asym = [mk(0.6, 2)] * 10 + [mk(0.4, 0)] * 10
        st = {e["id"]: e["status"] for e in EP.direction_profile(asym, "ETH")["competing_explanations"]}
        self.assertEqual(st["SELECTION_ASYMMETRY"], "SUPPORTED")

    def test_regime_labels_aggregate_to_trend_and_unknown_stays_unknown(self):
        ts = [dict(regime="bearish_high", win=False, pnl=-1.0), dict(regime="bearish_normal", win=True, pnl=2.0), dict(regime=None, win=True, pnl=1.0)]
        r = EP.regime_profile(ts)
        self.assertEqual(r["by_trend"]["bearish"]["trades"], 2)
        self.assertEqual(r["by_trend"]["unknown"]["trades"], 1)

    def test_a_loss_cluster_is_found_and_the_result_depends_on_it(self):
        ts = [dict(week=w, slot=w * 42 + i * 3, side=1, win=True, pnl=10.0, lev=2, asset="ETH") for w in range(10) for i in range(3)]
        ts += [dict(week=5, slot=5 * 42 + 20 + i * 3, side=1, win=False, pnl=-40.0, lev=3, asset="ETH") for i in range(8)]
        e = EP.loss_episodes(ts)
        self.assertEqual(e["worst"]["unit"], 5)
        self.assertTrue(e["result_depends_on_one_episode"])
        self.assertTrue(e["sign_flips_without_worst"])
        self.assertEqual(e["worst"]["same_direction_share"], 1.0)
        spread = [dict(t, week=i % 10, pnl=-1.0) for i, t in enumerate(ts)]
        self.assertFalse(EP.loss_episodes([dict(t, pnl=-1.0) for t in spread])["result_depends_on_one_episode"])

    def test_the_trade_belongs_to_its_entry_day(self):
        t = dict(week=1, slot=6 * 100 - 2, side=1, win=False, pnl=-1.0, lev=2)       # entry is two slots later: first slot of day 100
        self.assertEqual(EP.concentration_within([t], "week", 1)["worst_day"]["day_index"], 100)

    def test_no_stacking_replay_is_earliest_first_per_asset(self):
        ts = [dict(asset="ETH", slot=s, pnl=1.0) for s in (10, 11, 12, 13)] + [dict(asset="BTC", slot=10, pnl=5.0)]
        r = EP.no_stacking_replay(ts)
        self.assertEqual((r["no_stacking"]["trades"], r["independent"]["trades"]), (3, 5))
        self.assertIn("NOT_A_CONTINUOUS_PORTFOLIO", r["label"])

    def test_leveraged_pnl_is_never_scaled_into_a_1x_result(self):
        ts = [dict(asset="ETH", slot=1, lev=3, win=False, pnl=-30.0), dict(asset="ETH", slot=9, lev=2, win=True, pnl=20.0)]
        self.assertEqual(EP.leverage_profile(ts)["fixed_1x"]["status"], "UNAVAILABLE")
        part = EP.leverage_profile(ts, {("ETH", 1): -10.0})
        self.assertEqual(part["fixed_1x"]["status"], "UNAVAILABLE")
        self.assertIsNone(part["fixed_1x"]["leverage_effect"])
        full = EP.leverage_profile(ts, {("ETH", 1): -10.0, ("ETH", 9): 9.0})
        self.assertAlmostEqual(full["fixed_1x"]["leverage_effect"], (-10.0) - (-1.0), 9)

    def test_uncertainty_groups_partition_the_trades(self):
        g = EP.uncertainty_groups(self.opps, "ETH")
        n = sum(1 for r in self.opps if r["asset"] == "ETH" and r["arms"]["full"]["lev"] > 0)
        self.assertEqual(g["also_accepted_under_legacy"]["trades"] + g["newly_accepted"]["trades"], n)
        self.assertIn("not proof", g["note"])

    def test_primary_rows_leave_unsupplied_quantities_unavailable(self):
        d = RC.discover(self.opps)
        self.assertEqual(d["costs"]["status"], "UNAVAILABLE")
        self.assertEqual(d["consensus"]["status"], "UNAVAILABLE")
        self.assertEqual(d["leverage"]["fixed_1x"]["status"], "UNAVAILABLE")


class Consensus(unittest.TestCase):
    def test_agreement_is_discounted_for_correlated_members(self):
        base = [0.55 + 0.01 * i for i in range(20)]
        corr = [{m: b + 0.001 * k for k, m in enumerate("abcdef")} for b in base]
        r = EP.consensus(corr)
        self.assertEqual(r["all_members_same_side_share"], 1.0)
        self.assertLess(r["effective_independent_members"], 2.0)
        self.assertEqual(r["nominal_members"], 6)

    def test_a_constant_member_has_no_signal_and_is_not_called_broken(self):
        rows = [{"a": 0.6, "b": 0.5 + 0.01 * i, "c": 0.55 + 0.02 * ((i * 7) % 5)} for i in range(15)]
        r = EP.consensus(rows)
        self.assertEqual(r["members_with_no_variation"], ["a"])
        self.assertNotIn("malfunction", str(r["reading"]))

    def test_independent_members_count_nearly_fully(self):
        import random
        rnd = random.Random(1)
        rows = [{m: 0.5 + (rnd.random() - 0.3) * 0.2 for m in "abcd"} for _ in range(200)]
        self.assertGreater(EP.consensus(rows)["effective_independent_members"], 3.2)


class Reconcile(Base):
    def test_discovery_agrees_with_an_independent_audit(self):
        write_audit(self.root / "audit.csv", self.opps)
        rep = RC.reconcile(self.opps, EP.AuditCsv(self.root / "audit.csv"))
        bad = [c for c in rep["checks"] if not c["agrees"]]
        self.assertEqual(bad, [], bad)
        self.assertTrue(rep["all_agree"])
        self.assertEqual(rep["discovered"]["costs"]["status"], "SUPPLIED_BY_AUDIT_FIXTURE")

    def test_a_disagreeing_audit_is_reported(self):
        write_audit(self.root / "audit.csv", self.opps, tamper=True)
        rep = RC.reconcile(self.opps, EP.AuditCsv(self.root / "audit.csv"))
        self.assertFalse(rep["all_agree"])
        self.assertIn("net", {c["check"] for c in rep["checks"] if not c["agrees"]})

    def test_the_fixture_never_changes_the_primary_diagnosis(self):
        write_audit(self.root / "audit.csv", self.opps)
        a = RC.discover(self.opps)
        b = RC.discover(self.opps, fixture=EP.AuditCsv(self.root / "audit.csv"))
        for k in ("trades", "net", "wins", "long", "week_episodes", "replay", "uncertainty", "regimes"):
            self.assertEqual(a[k], b[k], k)
        self.assertEqual(EP.AuditCsv.evidence_class, "AUDIT_FIXTURE_NOT_PRIMARY")


if __name__ == "__main__":
    unittest.main()
