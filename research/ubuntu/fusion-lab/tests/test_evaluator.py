"""The independent evaluator: statistical conclusions, matched units, evidence separation, read-only behaviour."""
import hashlib
import json
import sqlite3
import unittest
from pathlib import Path

import common as C
import evaluator as EV
import fixtures as F
import random
from common import B, H, SLOT, WorldCase, decision_time, engine, rows
from configuration import load_protocol
from test_engine import prime, table_dump

PROTO, _ = load_protocol()


def side(n, pnl, **kw):
    return dict(pnl=pnl, resolved=True, target_ms=n * B, provenance="PROSPECTIVE_SHADOW", action="TRADE", side=1, leverage=5, liquidated=0, fees_usd=1.0, funding_usd=0.0, **kw)


def series(diffs, base=0.0):
    a, b = {}, {}
    for i, d in enumerate(diffs):
        a[("BTC", i)] = side(i, base + d)
        b[("BTC", i)] = dict(pnl=base, resolved=True, target_ms=i * B, action="TRADE", side=1, leverage=3, traded=True)
    return a, b


class Statistics(unittest.TestCase):
    def concl(self, diffs, weeks_scale=1):
        a, b = series(diffs)
        c = EV.compare(PROTO, a, b, "Central", 10000.0, "seed")
        c["prospective_weeks"] = c["prospective_weeks"] * weeks_scale
        return EV.conclude(PROTO, c, 0.01, 0.01, 0, 0), c

    def test_too_few_matched_decisions(self):
        self.assertEqual(self.concl([5.0] * 5)[0], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(self.concl([5.0, -2.0] * 20)[0], "COLLECTING_EVIDENCE")

    def test_clear_improvement_needs_the_weeks_before_it_is_validated(self):
        rnd = random.Random(1)
        diffs = [4.0 + rnd.gauss(0, 1) for _ in range(150)]
        verdict, c = self.concl(diffs)                              # 150 slots * 4h = 25 days -> 3.6 weeks
        self.assertEqual(verdict, "FUSION_OUTPERFORMING")
        self.assertLess(c["prospective_weeks"], 16)
        verdict, c = self.concl(diffs, weeks_scale=6)               # the same evidence over 16+ weeks
        self.assertEqual(verdict, "VALIDATED_IMPROVEMENT")
        self.assertTrue(c["validated_requirements"]["interval_above_zero"])

    def test_clear_underperformance_comparable_and_inconclusive(self):
        rnd = random.Random(2)
        self.assertEqual(self.concl([-4.0 + rnd.gauss(0, 1) for _ in range(150)])[0], "FUSION_UNDERPERFORMING")
        self.assertEqual(self.concl([0.0 + rnd.gauss(0, 0.05) for _ in range(150)])[0], "COMPARABLE")
        self.assertEqual(self.concl([rnd.gauss(0.2, 30) for _ in range(150)])[0], "INCONCLUSIVE")

    def test_better_returns_with_worse_drawdown_are_not_validated(self):
        rnd = random.Random(3)
        a, b = series([4.0 + rnd.gauss(0, 1) for _ in range(150)])
        c = EV.compare(PROTO, a, b, "Central", 10000.0, "seed")
        c["prospective_weeks"] = 20
        self.assertEqual(EV.conclude(PROTO, c, 0.20, 0.01, 0, 0), "FUSION_OUTPERFORMING")
        c2 = EV.compare(PROTO, a, b, "Central", 10000.0, "seed")
        c2["prospective_weeks"] = 20
        self.assertEqual(EV.conclude(PROTO, c2, 0.01, 0.01, 3, 0), "FUSION_OUTPERFORMING", "extra liquidations block validation")

    def test_same_inputs_give_the_same_interval(self):
        d = [random.Random(5).gauss(1, 3) for _ in range(120)]
        self.assertEqual(self.concl(d)[1]["interval"], self.concl(d)[1]["interval"])

    def test_reconstructions_and_unresolved_decisions_are_never_counted(self):
        a, b = series([5.0] * 60)
        for k in list(a)[:30]:
            a[k]["provenance"] = "HISTORICAL_RECONSTRUCTION"
        for k in list(a)[30:40]:
            a[k]["resolved"] = False
            a[k]["pnl"] = None
        keys, diffs = EV.paired(a, b)
        self.assertEqual(len(keys), 20)
        self.assertEqual(len(EV.paired(a, b, prospective_only=False)[0]), 50)

    def test_twenty_leverage_alternatives_are_one_observation(self):
        a, b = series([5.0] * 12)
        for v in a.values():
            v["alternatives"] = list(range(21))
        self.assertEqual(EV.compare(PROTO, a, b, "x", 10000.0, "s")["matched"], 12)

    def test_decomposition_separates_where_the_difference_came_from(self):
        a = {("BTC", 1): side(1, 10.0), ("BTC", 2): side(2, -5.0), ("BTC", 3): dict(side(3, 0.0), action="NO_TRADE", side=None, leverage=0), ("BTC", 4): side(4, 8.0), ("BTC", 5): dict(side(5, 0.0), action="NO_TRADE", side=None, leverage=0)}
        b = {("BTC", 1): dict(pnl=4.0, resolved=True, target_ms=B, traded=True, side=1, leverage=5, action="TRADE"), ("BTC", 2): dict(pnl=-9.0, resolved=True, target_ms=2 * B, traded=True, side=-1, leverage=5, action="TRADE"),
             ("BTC", 3): dict(pnl=6.0, resolved=True, target_ms=3 * B, traded=True, side=1, leverage=2, action="TRADE"), ("BTC", 4): dict(pnl=0.0, resolved=True, target_ms=4 * B, traded=False, side=None, action="NO_TRADE"),
             ("BTC", 5): dict(pnl=0.0, resolved=True, target_ms=5 * B, traded=False, side=None, action="NO_TRADE")}
        d = EV.decompose(a, b, sorted(a))
        self.assertEqual(set(d), {"SAME_TRADE", "OPPOSITE_DIRECTION", "CENTRAL_ONLY", "FUSION_ONLY", "BOTH_NO_TRADE"})
        self.assertEqual(d["SAME_TRADE"]["difference"], 6.0)
        self.assertEqual(d["OPPOSITE_DIRECTION"]["difference"], 4.0)

    def test_metrics(self):
        a, _ = series([10.0, -4.0, 6.0, -2.0, -2.0])
        m = EV.metrics(a, 10000.0)
        self.assertEqual((m["trades"], m["net_pnl"], m["hit_rate"], m["longest_losing_streak"]), (5, 8.0, 0.4, 2))
        self.assertGreater(m["max_drawdown"], 0)
        self.assertEqual(m["profit_factor"], 2.0)


class ReadOnlyRun(WorldCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        prime(cls.w)
        e = engine(cls.tmp, decision_time()); e.set_meta("epoch_ms", 0); e.observe()
        cls.T = (SLOT + 2) * B
        for t in (cls.T + 8 * H + 900_000, cls.T + 9 * H):
            engine(cls.tmp, t).positions(t)
        cls.w.central_order("BTC", cls.T, 0.7, "closed", pnl=12.0, leverage=3)
        cls.w.central_order("ETH", cls.T, 0.7, "abstained", pnl=None)
        cls.now = cls.T + 10 * H
        cls.e = engine(cls.tmp, cls.now)

    def test_evaluator_writes_only_its_own_database(self):
        fus = self.tmp / "home/fusion-lab/state/fusion.db"
        before_f = table_dump(fus, ["fusion_decisions", "fusion_positions", "fusion_position_results", "fusion_ledger_events", "fusion_equity"])
        before_c = table_dump(self.tmp / "home/central-lab/state/ledger.db", ["orders", "decisions", "ticks"])
        out = EV.run(self.e, self.now)
        self.assertEqual(out["status"], "OK")
        self.assertEqual(table_dump(fus, ["fusion_decisions", "fusion_positions", "fusion_position_results", "fusion_ledger_events", "fusion_equity"]), before_f)
        self.assertEqual(table_dump(self.tmp / "home/central-lab/state/ledger.db", ["orders", "decisions", "ticks"]), before_c)
        self.assertTrue((self.tmp / "home/fusion-lab/state/evaluator.db").exists())

    def test_reports_cover_windows_benchmarks_and_never_overclaim(self):
        EV.run(self.e, self.now)
        rep = EV.latest_reports(self.e.paths.evaluator_db)
        for w in ("24H", "7D", "30D", "90D", "ALL", "MATCHED_SINCE_START"):
            self.assertIn((w, "ALL", "ALL"), rep)
        body = rep[("MATCHED_SINCE_START", "ALL", "ALL")]["body"]
        for name in ("Central", "fusion-primary", "fusion-frozen-baseline", "Cash", "fusion-ablation-fixed-1x", "fusion-ablation-no-regime", "fusion-ablation-no-weighting", "fusion-ablation-no-rehabilitation",
                     "fusion-ablation-no-adaptive-entry-exit", "Passive BTC", "Passive ETH"):
            self.assertIn(name, body["rows"], name)
        self.assertEqual(body["rows"]["Central"]["trades"], 1)
        self.assertEqual(body["rows"]["Central"]["net_pnl"], 12.0)
        concl = rep[("MATCHED_SINCE_START", "fusion-primary", "Central")]
        self.assertEqual(concl["conclusion"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(concl["body"]["matched"], 2)
        self.assertEqual(rep[("MATCHED_SINCE_START", "fusion-primary", "fusion-frozen-baseline")]["body"]["matched"], 2)
        self.assertEqual(rep[("MATCHED_SINCE_START", "fusion-frozen-baseline", "Central")]["body"]["versus"], "Central")

    def test_reports_are_recorded_history_not_overwritten(self):
        EV.run(self.e, self.now)
        EV.run(self.e, self.now + 1)
        n = sqlite3.connect(self.e.paths.evaluator_db).execute("select count(distinct at_ms) from ev_reports").fetchone()[0]
        self.assertGreaterEqual(n, 2)


if __name__ == "__main__":
    unittest.main()
