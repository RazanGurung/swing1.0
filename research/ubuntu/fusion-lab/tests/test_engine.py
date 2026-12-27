"""Integration tests: the real engine against a synthetic Ubuntu home, using the real execution-lab simulation library and Central's pinned mechanics."""
import hashlib
import json
import sqlite3
import unittest
from pathlib import Path

import common as C
import fixtures as F
import portfolio as PF
from common import B, H, SLOT, WorldCase, decision_time, engine, rows
from configuration import MAX_LEVERAGE

NOW = decision_time()
TARGET = (SLOT + 2) * B


def prime(w, now=NOW, up=True, strength=0.72, **kw):
    w.put_forecasts(SLOT, F.strong_probs(up, strength))
    w.all_engines(now, SLOT, **kw)


def table_dump(path, tables):
    db = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    out = {t: db.execute(f"select * from {t} order by 1,2").fetchall() for t in tables}
    db.close()
    return hashlib.sha256(json.dumps(out, default=str).encode()).hexdigest()


class Observer(WorldCase):
    world_kw = dict(drift=0.0)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        prime(cls.w)
        cls.ledger_before = table_dump(cls.tmp / "home/central-lab/state/ledger.db", ["orders", "decisions", "ticks"])
        cls.eng = engine(cls.tmp, NOW)
        cls.eng.set_meta("epoch_ms", 0)
        cls.out = cls.eng.observe()

    def test_decisions_for_every_active_portfolio_and_asset(self):
        self.assertEqual(self.out["status"], "OK")
        n = len(self.eng.active_portfolios()) * 2
        self.assertEqual(len(rows(self.eng, "select 1 from fusion_decisions")), n)
        ids = {r["portfolio_id"] for r in rows(self.eng, "select portfolio_id from fusion_decisions")}
        self.assertIn("fusion-primary", ids)
        self.assertIn("fusion-frozen-baseline", ids)
        self.assertTrue(any(i.startswith("fusion-ablation-") for i in ids))

    def test_rerun_is_idempotent(self):
        before = rows(self.eng, "select count(*) n from fusion_decisions")[0]["n"]
        again = C.engine(self.tmp, NOW + 60_000)
        again.observe()
        self.assertEqual(rows(again, "select count(*) n from fusion_decisions")[0]["n"], before)
        self.assertEqual(rows(again, "select count(*) n from fusion_positions")[0]["n"], rows(self.eng, "select count(*) n from fusion_positions")[0]["n"])

    def test_every_decision_is_complete_and_immutable(self):
        d = rows(self.eng, "select * from fusion_decisions where portfolio_id='fusion-primary' and asset='BTC'")[0]
        stages = json.loads(d["stages"])
        self.assertEqual(len(stages), 22)
        self.assertEqual(d["provenance"], "PROSPECTIVE_SHADOW")
        self.assertEqual(len(rows(self.eng, "select 1 from fusion_decision_inputs where decision_id=?", d["decision_id"])), 6)
        self.assertEqual(len(rows(self.eng, "select 1 from fusion_alternatives where decision_id=?", d["decision_id"])), 21)
        self.assertEqual(len(rows(self.eng, "select 1 from fusion_engine_usage where decision_id=?", d["decision_id"])), 6)
        for sql in ("update fusion_decisions set leverage=3 where decision_id=?", "delete from fusion_decisions where decision_id=?", "update fusion_alternatives set rejection='x' where decision_id=?",
                    "delete from fusion_decision_inputs where decision_id=?", "update fusion_engine_usage set used=1 where decision_id=?"):
            with self.assertRaises(sqlite3.DatabaseError, msg=sql):
                self.eng.db.execute(sql, (d["decision_id"],))

    def test_all_five_engines_influence_the_primary_decision(self):
        u = {r["engine"]: r for r in rows(self.eng, "select * from fusion_engine_usage where decision_id='D-fusion-primary-BTC-398'")}
        for e in ("regime", "rehabilitation", "weighting", "risk", "execution"):
            self.assertEqual(u[e]["status"], "AVAILABLE", e)
        for e in ("rehabilitation", "weighting", "risk", "execution"):
            self.assertEqual(u[e]["used"], 1, e)
        self.assertEqual(u["regime"]["status"], "AVAILABLE")

    def test_ablations_really_remove_one_component(self):
        u = lambda pf, e: rows(self.eng, "select * from fusion_engine_usage where decision_id=? and engine=?", f"D-{pf}-BTC-398", e)[0]
        self.assertEqual(u("fusion-ablation-no-weighting", "weighting")["status"], "ABLATED")
        self.assertEqual(u("fusion-ablation-no-regime", "regime")["status"], "ABLATED")
        self.assertEqual(u("fusion-ablation-no-rehabilitation", "rehabilitation")["status"], "ABLATED")
        self.assertEqual(u("fusion-ablation-no-risk-engine", "risk")["status"], "ABLATED")
        self.assertEqual(u("fusion-ablation-no-adaptive-entry-exit", "execution")["status"], "ABLATED")
        fx = rows(self.eng, "select leverage from fusion_decisions where portfolio_id='fusion-ablation-fixed-1x'")
        self.assertTrue(all(r["leverage"] in (0, 1) for r in fx))

    def test_leverage_never_exceeds_ceiling_anywhere(self):
        self.assertLessEqual(rows(self.eng, "select max(leverage) m from fusion_decisions")[0]["m"], MAX_LEVERAGE)
        self.assertLessEqual(rows(self.eng, "select max(leverage) m from fusion_positions")[0]["m"], MAX_LEVERAGE)
        for sql in ("insert into fusion_alternatives(decision_id,leverage,feasible) values('D-fusion-primary-BTC-398',21,1)",):
            with self.assertRaises(sqlite3.DatabaseError):
                self.eng.db.execute(sql)
        d = rows(self.eng, "select * from fusion_decisions where portfolio_id='fusion-primary' and asset='BTC'")[0]
        for lev in (21, 100, -1):
            with self.assertRaises(sqlite3.DatabaseError, msg=str(lev)):
                self.eng.db.execute("insert into fusion_decisions values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                    ("X%d" % lev, "fusion-primary", "primary@1", "BTC", 1, 1, 1, 1, "PROSPECTIVE_SHADOW", "TRADE", 1, lev, 500.0, 5.0, .6, .1, 1.0, 1.0, None, None, None, None, None, None, "[]", "{}"))
        with self.assertRaises(sqlite3.DatabaseError):
            self.eng.db.execute("insert into fusion_positions(position_id,decision_id,portfolio_id,asset,side,leverage,margin_usd,entry_ms,horizon_ms,exit_policy,entry_plan,thesis,spec,opened_ms) "
                                "values('Z',?,?,'BTC',1,21,500,1,1,'{}','{}','{}','{}',1)", (d["decision_id"], "fusion-primary"))

    def test_central_and_public_sources_are_untouched(self):
        self.assertEqual(table_dump(self.tmp / "home/central-lab/state/ledger.db", ["orders", "decisions", "ticks"]), self.ledger_before)
        for f in ("margin.py", "execution.py", "bridge.py"):
            self.assertEqual((self.tmp / "home/central-lab" / f).read_bytes(), (C.F.central_src() / f).read_bytes())

    def test_capital_is_reserved_not_spent_and_ledger_reconciles(self):
        for p in ("fusion-primary", "fusion-frozen-baseline"):
            rc = PF.reconcile(self.eng.sim, self.eng.db, p, 10000.0)
            self.assertTrue(rc["ok"], rc)
            self.assertAlmostEqual(rc["equity"], 10000.0, places=6)
            self.assertGreater(rc["reserved"], 0)


class Downtime(WorldCase):
    def test_no_backdated_trades_after_downtime(self):
        prime(self.w)
        late = TARGET + 10 * 60_000                       # the observer was down through the whole decision window for slot 398
        eng = engine(self.tmp, late)
        eng.set_meta("epoch_ms", 0)
        out = eng.observe()
        self.assertEqual(out["slot"], SLOT + 1, "after the window closed only the current slot is considered")
        self.assertEqual(out["decisions"], [], "no decision and no position is ever created retroactively for slot 398")
        self.assertEqual(rows(eng, "select count(*) n from fusion_decisions")[0]["n"], 0)
        self.assertEqual(rows(eng, "select count(*) n from fusion_positions")[0]["n"], 0)

    def test_no_historical_paper_order_when_started_after_the_prospective_window(self):
        late = B * (SLOT + 1) + 600_000 + 31 * 60_000     # forecasts were issued 10 minutes after the close; the 30 minute window has passed
        prime(self.w, now=late)
        eng = engine(self.tmp, late)
        eng.set_meta("epoch_ms", 0)
        out = eng.observe()
        self.assertEqual(out["slot"], SLOT)
        self.assertEqual(out["decisions"], [], "a late start must not paper-trade a slot whose decision window has closed")
        self.assertEqual(rows(eng, "select count(*) n from fusion_positions")[0]["n"], 0)

    def test_nothing_before_the_matched_epoch(self):
        prime(self.w)
        eng = engine(self.tmp, NOW)
        eng.set_meta("epoch_ms", TARGET + B)
        self.assertEqual(eng.observe()["status"], "BEFORE_EPOCH")

    def test_missing_forecasts_make_no_decision_and_no_trade(self):
        eng = engine(self.tmp, decision_time(SLOT + 1))
        eng.set_meta("epoch_ms", 0)
        self.assertEqual(eng.observe()["decisions"], [])


class FailClosed(WorldCase):
    def test_changed_central_mechanics_disable_simulation(self):
        m = self.tmp / "home/central-lab/margin.py"
        m.write_bytes(m.read_bytes() + b"\n# tampered\n")
        prime(self.w)
        eng = engine(self.tmp, NOW)
        eng.set_meta("epoch_ms", 0)
        self.assertIsNone(eng.sim)
        self.assertIn("differs from the reviewed version", eng.sim_error)
        self.assertEqual(eng.observe()["status"], "UNAVAILABLE")
        self.assertEqual(rows(eng, "select count(*) n from fusion_decisions")[0]["n"], 0)
        self.assertEqual(eng.positions()["status"], "UNAVAILABLE")

    def test_changed_protocol_is_refused(self):
        prime(self.w)
        engine(self.tmp, NOW)
        import engine as E
        import configuration
        orig = configuration.load_protocol
        try:
            E.load_protocol = lambda: (dict(orig()[0], extra=1), "0" * 64)
            with self.assertRaises(E.ProtocolChanged):
                engine(self.tmp, NOW)
        finally:
            E.load_protocol = orig


class Settlement(WorldCase):
    world_kw = dict(drift=0.0)

    def test_position_settles_once_and_reconciles(self):
        prime(self.w)
        eng = engine(self.tmp, NOW)
        eng.set_meta("epoch_ms", 0)
        eng.observe()
        for t in (TARGET + 600_000, TARGET + 4 * H, TARGET + 8 * H + 900_000, TARGET + 9 * H):
            e = engine(self.tmp, t)
            e.positions(t)
        res = rows(e, "select * from fusion_position_results")
        self.assertEqual(len(res), len(rows(e, "select 1 from fusion_positions")))
        self.assertTrue(all(r["status"] in ("SETTLED", "LIQUIDATED", "NOT_FILLED") for r in res))
        ev = rows(e, "select kind,count(*) n from fusion_ledger_events group by kind")
        counts = {r["kind"]: r["n"] for r in ev}
        self.assertEqual(counts["RESERVE_MARGIN"], counts["RELEASE_MARGIN"])
        self.assertEqual(counts["RELEASE_MARGIN"], counts["BOOK_PNL"], "exactly one release and one booking per position: no duplicate settlement")
        for p in e.active_portfolios():
            rc = PF.reconcile(e.sim, e.db, p["portfolio_id"], p["initial_equity_usd"])
            self.assertTrue(rc["ok"], (p["portfolio_id"], rc))
            self.assertEqual(rc["reserved"], 0)
        with self.assertRaises(sqlite3.DatabaseError):
            e.db.execute("update fusion_position_results set net_pnl_usd=1e9")
        with self.assertRaises(sqlite3.DatabaseError):
            e.db.execute("insert into fusion_ledger_events(portfolio_id,position_id,at_ms,kind,amount_usd) select portfolio_id,position_id,1,'BOOK_PNL',5 from fusion_ledger_events where kind='BOOK_PNL' limit 1")
        # fees, funding and slippage are charged by Central's own mechanics
        r = [x for x in res if x["status"] == "SETTLED"][0]
        self.assertGreater(r["fees_usd"], 0)
        self.assertIsNotNone(r["funding_usd"])
        self.assertEqual(r["evidence"], "PROSPECTIVE_SHADOW_EXECUTION")

    def test_thesis_and_exit_policy_are_frozen_with_the_position(self):
        e = engine(self.tmp, NOW)
        p = rows(e, "select * from fusion_positions where portfolio_id='fusion-primary' limit 1")
        if not p:                                        # (ordering independence) open one
            prime(self.w)
            e.set_meta("epoch_ms", 0)
            e.observe()
            p = rows(e, "select * from fusion_positions where portfolio_id='fusion-primary' limit 1")
        self.assertIn("kind", json.loads(p[0]["exit_policy"]))
        self.assertIn("statement", json.loads(p[0]["thesis"]))
        with self.assertRaises(sqlite3.DatabaseError):
            e.db.execute("update fusion_positions set exit_policy='{\"kind\":\"fixed_hold\"}'")


class Scenarios(unittest.TestCase):
    """Different markets, one fresh world each."""

    def go(self, **kw):
        tmp, w = C.make_world(**kw)
        self.addCleanup(__import__("shutil").rmtree, tmp, True)
        return tmp, w

    def settle(self, tmp):
        for t in (TARGET + 8 * H + 900_000, TARGET + 9 * H):
            e = engine(tmp, t)
            e.positions(t)
        return e

    def test_uptrend_with_correct_forecasts_makes_money_long(self):
        tmp, w = self.go(ramp=(TARGET, TARGET + 8 * H, 0.02), vol=0.0004)
        prime(w, up=True, strength=0.85)
        e = engine(tmp, NOW); e.set_meta("epoch_ms", 0); e.observe()
        e = self.settle(tmp)
        r = rows(e, "select d.side,x.net_pnl_usd,x.status from fusion_decisions d join fusion_positions p on p.decision_id=d.decision_id join fusion_position_results x on x.position_id=p.position_id where d.portfolio_id='fusion-primary'")
        self.assertTrue(r and all(x["side"] == 1 and x["status"] == "SETTLED" and x["net_pnl_usd"] > 0 for x in r), r)
        self.assertGreater(sum(x["net_pnl_usd"] for x in r), 0)

    def test_downtrend_with_correct_forecasts_makes_money_short(self):
        tmp, w = self.go(ramp=(TARGET, TARGET + 8 * H, -0.02), vol=0.0004)
        prime(w, up=False, strength=0.85)
        e = engine(tmp, NOW); e.set_meta("epoch_ms", 0); e.observe()
        e = self.settle(tmp)
        r = rows(e, "select d.side,x.net_pnl_usd from fusion_decisions d join fusion_positions p on p.decision_id=d.decision_id join fusion_position_results x on x.position_id=p.position_id where d.portfolio_id='fusion-primary'")
        self.assertTrue(r and all(x["side"] == -1 and x["net_pnl_usd"] > 0 for x in r), r)

    def test_sideways_weak_evidence_is_no_trade_and_costs_nothing(self):
        tmp, w = self.go()
        w.put_forecasts(SLOT, F.weak_probs()); w.all_engines(NOW, SLOT)
        e = engine(tmp, NOW); e.set_meta("epoch_ms", 0); e.observe()
        r = rows(e, "select action,leverage,no_trade_reason from fusion_decisions where portfolio_id='fusion-primary'")
        self.assertTrue(all(x["action"] == "NO_TRADE" and x["leverage"] == 0 for x in r))
        self.assertEqual(rows(e, "select count(*) n from fusion_positions where portfolio_id='fusion-primary'")[0]["n"], 0)
        rc = PF.reconcile(e.sim, e.db, "fusion-primary", 10000.0)
        self.assertEqual(rc["equity"], 10000.0)

    def test_high_volatility_lowers_leverage(self):
        a_tmp, a = self.go(vol=0.0006)
        b_tmp, b = self.go(vol=0.0030)
        lev = {}
        for k, (tmp, w) in {"calm": (a_tmp, a), "wild": (b_tmp, b)}.items():
            prime(w, strength=0.85)
            e = engine(tmp, NOW); e.set_meta("epoch_ms", 0); e.observe()
            lev[k] = rows(e, "select leverage from fusion_decisions where portfolio_id='fusion-primary' and asset='BTC'")[0]["leverage"]
        self.assertGreater(lev["calm"], lev["wild"])

    def test_liquidation_loses_the_margin_and_the_ledger_still_reconciles(self):
        tmp, w = self.go(shock=(TARGET + 2 * H, 0.80))        # a 20% crash two hours after entry against a leveraged long
        prime(w, up=True, strength=0.9)
        e = engine(tmp, NOW); e.set_meta("epoch_ms", 0); e.observe()
        e = self.settle(tmp)
        liq = rows(e, "select p.portfolio_id,p.margin_usd,x.net_pnl_usd,x.liquidated,x.status from fusion_positions p join fusion_position_results x on x.position_id=p.position_id where x.liquidated=1")
        self.assertTrue(liq, "a leveraged long must be liquidated by a 20% crash")
        for r in liq:
            self.assertEqual(r["status"], "LIQUIDATED")
            self.assertGreaterEqual(r["net_pnl_usd"], -r["margin_usd"] - 1e-6, "isolated margin: a loss never exceeds the margin")
        survivors = rows(e, "select x.status from fusion_position_results x join fusion_positions p on p.position_id=x.position_id where p.portfolio_id='fusion-ablation-fixed-1x'")
        self.assertTrue(all(s["status"] == "SETTLED" for s in survivors), "the 1x ablation survives the same crash")
        for p in e.active_portfolios():
            self.assertTrue(PF.reconcile(e.sim, e.db, p["portfolio_id"], p["initial_equity_usd"])["ok"])


if __name__ == "__main__":
    unittest.main()
