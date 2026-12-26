"""Net paper performance: Central's own settlement mechanics (loaded unmodified and hash-pinned) applied to counterfactual positions on synthetic
public feeds. Nothing here touches a real ledger, feed or book archive."""
import json
import shutil
import sqlite3
import sys
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import configuration as C  # noqa: E402
import database as D  # noqa: E402
from adapters import mechanics  # noqa: E402
from tests import synth  # noqa: E402

B = C.B
H = 3_600_000
CENTRAL_SRC = Path(__file__).resolve().parents[2] / "central-lab"
SLIP, FEE = 0.0001, 0.0005


def install_central_code(home):
    dst = Path(home) / "central-lab"
    dst.mkdir(parents=True, exist_ok=True)
    for f in ("margin.py", "execution.py", "bridge.py"):
        shutil.copyfile(CENTRAL_SRC / f, dst / f)


def build_feeds(paths, start_ms, end_ms, price_at, hours_pad=2, rate=0.0):
    """marks every 30 s with the price path, hourly funding rates, and an (empty) archive of books."""
    paths.paper_feed_db.parent.mkdir(parents=True, exist_ok=True)
    paths.books_db.parent.mkdir(parents=True, exist_ok=True)
    f = sqlite3.connect(paths.paper_feed_db)
    f.executescript("create table marks(c,t,mark,oracle,maximum);create table rates(c,h,source,seen,rate);")
    for coin in C.ASSETS:
        t = start_ms
        rows = []
        while t <= end_ms:
            px = price_at(coin, t)
            rows.append((coin, t, px, px, 40))
            t += 30_000
        f.executemany("insert into marks values(?,?,?,?,?)", rows)
        for h in range(start_ms // H * H - hours_pad * H, end_ms // H * H + (hours_pad + 1) * H, H):
            f.execute("insert into rates values(?,?,?,?,?)", (coin, h, h, h, rate))
    f.commit()
    f.close()
    b = sqlite3.connect(paths.books_db)
    b.execute("create table books(coin,bucket,t,seen,bid,ask,depth)")
    b.commit()
    b.close()


def add_order(ledger_db, asset, slot, p, entry_px, exit_px, reason="target", leverage=2, margin=500):
    t = B * (slot + 2)
    side = 1 if p > 0.5 else -1
    notional = margin * leverage
    qty = notional / entry_px
    e = dict(source=t, seen=t, bid=entry_px - 0.05, ask=entry_px + 0.05, capacity=1e6, at=t + 60_000, px=entry_px, margin=margin, notional=notional, leverage=leverage, budget=50)
    exit_fill = exit_px * (1 - SLIP) if side == 1 else exit_px * (1 + SLIP)
    pnl = round(qty * (side * (exit_fill - entry_px) - FEE * (exit_fill + entry_px)), 8)
    x = dict(bid=exit_px - 0.1, ask=exit_px + 0.1, at=t + 2 * B + 60_000, px=exit_fill, reason=reason, settlement=dict(funding_usd=0.0))
    ledger_db.execute("create table if not exists orders(model,coin,start,issued,version,p,registered,status,entry,exit,pnl,primary key(model,coin,start))")
    ledger_db.execute("insert or replace into orders values('Central',?,?,0,1,?,0,'closed',?,?,?)", (asset, t, p, json.dumps(e), json.dumps(x), pnl))
    return e, x, pnl


def price_path(coin, t):
    return 100.0 + (t % (24 * H)) / (24 * H) * 2.0 * (1 if coin == "BTC" else -1) + 100.0 * 0


class Fixture:
    def __init__(self, test, slots=(1004, 1005, 1006, 1007, 1008, 1009, 1010, 1011), exit_reason="target", market=None):
        self.eng, self.ledger, self.clock, self.paths, self.tmp = synth.make_engine(market or synth.Market(seed=41, signal=0.1))
        test.addCleanup(self.eng.close)
        test.addCleanup(self.ledger.close)
        synth.run_slots(self.eng, self.ledger, self.clock, 1000, 16, step_min=240)
        install_central_code(self.tmp)
        self.orders = {}
        for i, s in enumerate(slots):
            for a in C.ASSETS:
                p = 0.62 if (i + (a == "ETH")) % 2 == 0 else 0.38
                entry = 100.0 + i
                exit_ = entry * (1.01 if (i % 3) else 0.985)
                self.orders[(a, s)] = add_order(self.ledger.db, a, s, p, entry, exit_, reason=exit_reason)
        self.ledger.db.commit()
        build_feeds(self.paths, B * 1004, B * 1016, lambda c, t: 100.0 + (t - B * 1004) / (B * 12) * 5.0)

    def run(self, **kw):
        self.clock["now"] += 10 * 60_000
        return self.eng.run("netpaper", force=True, trigger="manual")

    def drain(self, n=8):
        for _ in range(n):
            res = self.run()
        return res


class NetPaper(unittest.TestCase):
    def test_central_actual_and_same_side_use_the_recorded_result_unchanged(self):
        fx = Fixture(self)
        res = fx.run()
        self.assertEqual(res["status"], "COMPLETED", res)
        self.assertEqual(res["summary"]["netpaper"]["references"], 16)
        rows = {(r["strategy_id"], r["asset"], r["slot"]): r for r in fx.eng.db.execute("SELECT * FROM netpaper_trades")}
        for (a, s), (_e, _x, pnl) in fx.orders.items():
            c = rows[("central_actual", a, s)]
            self.assertEqual(c["status"], "SAME_SIDE_ACTUAL")
            self.assertEqual(c["pnl"], pnl)

    def test_opposite_side_is_settled_with_centrals_own_fee_slippage_and_funding_math(self):
        fx = Fixture(self)
        fx.drain()
        np_ = __import__("evaluation.netpaper", fromlist=["x"])
        checked = 0
        for r in fx.eng.db.execute("SELECT * FROM netpaper_trades WHERE status='COUNTERFACTUAL'"):
            e, x, central_pnl = fx.orders[(r["asset"], r["slot"])]
            side = r["side"]
            qty = e["notional"] / e["px"]
            fill = x["ask"] * (1 + SLIP) if side == -1 else x["bid"] * (1 - SLIP)     # closing a short buys at the ask, closing a long sells at the bid
            expected = round(max(-e["margin"], qty * (side * (fill - e["px"]) - FEE * (fill + e["px"])) + 0.0), 8)
            self.assertAlmostEqual(r["pnl"], expected, 6)
            self.assertNotEqual(side, 1 if fx.eng.db.execute("SELECT central_side FROM netpaper_reference WHERE asset=? AND slot=?", (r["asset"], r["slot"])).fetchone()[0] == 1 else -1)
            checked += 1
        self.assertGreater(checked, 0)
        self.assertIsNotNone(np_)

    def test_abstention_earns_and_risks_nothing_and_every_strategy_is_covered(self):
        fx = Fixture(self)
        fx.drain()
        ids = {r[0] for r in fx.eng.db.execute("SELECT DISTINCT strategy_id FROM netpaper_trades")}
        self.assertIn("central_actual", ids)
        self.assertTrue({f"member:{m}" for m in C.MEMBERS} <= ids)
        self.assertIn("equal_family@1", ids)
        for r in fx.eng.db.execute("SELECT * FROM netpaper_trades WHERE status='ABSTAINED'"):
            self.assertEqual((r["pnl"], r["margin_usd"]), (0.0, 0.0))

    def test_rerun_is_idempotent_and_results_are_immutable(self):
        fx = Fixture(self)
        for _ in range(6):                      # the per-run budget spreads the work over several ticks; run until nothing is left
            fx.run()
        n1 = fx.eng.db.execute("SELECT count(*) FROM netpaper_trades").fetchone()[0]
        snap = [tuple(r) for r in fx.eng.db.execute("SELECT * FROM netpaper_trades ORDER BY strategy_id, asset, slot")]
        fx.run()
        self.assertEqual(fx.eng.db.execute("SELECT count(*) FROM netpaper_trades").fetchone()[0], n1)
        self.assertEqual(snap, [tuple(r) for r in fx.eng.db.execute("SELECT * FROM netpaper_trades ORDER BY strategy_id, asset, slot")])
        for table in ("netpaper_trades", "netpaper_reference"):
            with self.assertRaises(Exception):
                fx.eng.db.execute(f"UPDATE {table} SET pnl=0" if table == "netpaper_trades" else f"UPDATE {table} SET central_pnl=0")

    def test_opposite_side_on_a_risk_stopped_reference_is_excluded_not_guessed(self):
        fx = Fixture(self, exit_reason="risk stop")
        fx.run()
        ex = fx.eng.db.execute("SELECT count(*) FROM netpaper_trades WHERE status='EXCLUDED'").fetchone()[0]
        self.assertGreater(ex, 0)
        self.assertEqual(fx.eng.db.execute("SELECT count(*) FROM netpaper_trades WHERE status='COUNTERFACTUAL'").fetchone()[0], 0)
        reasons = {r[0] for r in fx.eng.db.execute("SELECT reason FROM netpaper_trades WHERE status='EXCLUDED'")}
        self.assertTrue(all("risk stop" in r for r in reasons))

    def test_liquidation_of_the_counterfactual_position_uses_centrals_liquidation_rule(self):
        fx = Fixture(self, slots=(1004, 1005))
        # price spikes after entry, wiping out any short on the first slot's trades
        build_path = lambda c, t: 100.0 if t < B * 1006 + 600_000 else 400.0
        for f in (fx.paths.paper_feed_db, fx.paths.books_db):
            f.unlink()
        build_feeds(fx.paths, B * 1004, B * 1016, build_path)
        fx.run()
        liq = fx.eng.db.execute("SELECT * FROM netpaper_trades WHERE liquidated=1 AND status='COUNTERFACTUAL'").fetchall()
        self.assertTrue(liq)
        for r in liq:
            self.assertAlmostEqual(r["pnl"], -500.0, 6)

    def test_missing_feed_data_is_retried_then_excluded_never_invented(self):
        fx = Fixture(self, slots=(1004,))
        for f in (fx.paths.paper_feed_db, fx.paths.books_db):
            f.unlink()
        build_feeds(fx.paths, B * 1004, B * 1006, lambda c, t: 100.0)       # data ends before the position's exit time
        fx.eng.ext["netpaper"]["retry_incomplete_hours"] = 6
        fx.run()
        self.assertEqual(fx.eng.db.execute("SELECT count(*) FROM netpaper_trades WHERE status='COUNTERFACTUAL'").fetchone()[0], 0)
        fx.clock["now"] += 7 * 3600_000
        fx.run()
        reasons = [r[0] for r in fx.eng.db.execute("SELECT reason FROM netpaper_trades WHERE status='EXCLUDED'")]
        self.assertTrue(reasons and all("incomplete" in r for r in reasons))

    def test_changed_central_settlement_code_disables_the_evaluation(self):
        fx = Fixture(self)
        (Path(fx.tmp) / "central-lab" / "margin.py").write_text("# tampered\n" + (CENTRAL_SRC / "margin.py").read_text())
        res = fx.run()
        self.assertEqual(res["summary"]["netpaper"]["status"], "UNAVAILABLE")
        self.assertEqual(fx.eng.db.execute("SELECT count(*) FROM netpaper_trades").fetchone()[0], 0)
        self.assertTrue(fx.eng.db.execute("SELECT 1 FROM incidents WHERE kind='netpaper_unavailable'").fetchone())

    def test_unavailable_feed_is_reported_and_does_not_break_other_tasks(self):
        fx = Fixture(self)
        fx.paths.paper_feed_db.unlink()
        res = fx.run()
        self.assertEqual(res["status"], "COMPLETED")
        self.assertEqual(res["summary"]["netpaper"]["status"], "FEED_UNAVAILABLE")

    def test_no_central_trades_yet_is_reported_honestly(self):
        eng, ledger, clock, paths, tmp = synth.make_engine(synth.Market(seed=42))
        self.addCleanup(eng.close)
        self.addCleanup(ledger.close)
        synth.run_slots(eng, ledger, clock, 1000, 6, step_min=240)
        clock["now"] += 60_000
        res = eng.run("netpaper", force=True)
        self.assertEqual(res["summary"]["netpaper"]["status"], "NO_REFERENCE_TRADES")
        eng.run("export")
        doc = json.loads((paths.publish / "netpaper.json").read_text())["data"]
        self.assertEqual(doc["answer"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(doc["strategies"], [])

    def test_export_reports_roi_against_central_equal_weighting_and_the_best_model(self):
        fx = Fixture(self, slots=tuple(range(1004, 1012)))
        fx.drain()
        fx.eng.run("export")
        doc = json.loads((fx.paths.publish / "netpaper.json").read_text())["data"]
        self.assertEqual(doc["label"], "PRELIMINARY_NET_PAPER")
        self.assertIs(doc["statistically_confirmed"], False)
        self.assertEqual(set(doc["groups"]), {"central", "equal_weighting", "individual_models", "dynamic_policies", "incumbent_replica"})
        by = {s["strategy"]: s for s in doc["strategies"]}
        central = by["central_actual"]["result"]
        self.assertEqual(central["trades"], 16)
        total = sum(v[2] for v in fx.orders.values())
        self.assertAlmostEqual(central["net_pnl_usd"], round(total, 4), 3)
        self.assertAlmostEqual(central["net_roi_on_margin"], total / (16 * 500), 6)
        self.assertEqual(central["mean_pnl_difference_vs_central_usd"], 0.0)
        some = next(iter(doc["comparisons"].values()))
        self.assertEqual(set(some), {"vs_central", "vs_equal_family", "vs_best_member"})
        self.assertIn(doc["answer"], ("INSUFFICIENT_EVIDENCE", "PRELIMINARY_POSITIVE_SIGNAL", "NO_PRELIMINARY_NET_ROI_ADVANTAGE"))
        self.assertTrue(any("budget stop is not simulated" in m for m in [doc["method"]]))

    def test_netpaper_never_changes_a_verdict_or_a_shadow_decision(self):
        fx = Fixture(self)
        before = [tuple(r) for r in fx.eng.db.execute("SELECT * FROM shadow_decisions ORDER BY policy_id, asset, slot")]
        verdicts = [tuple(r) for r in fx.eng.db.execute("SELECT * FROM policy_status ORDER BY policy_id")]
        fx.run()
        self.assertEqual(before, [tuple(r) for r in fx.eng.db.execute("SELECT * FROM shadow_decisions ORDER BY policy_id, asset, slot")])
        self.assertEqual(verdicts, [tuple(r) for r in fx.eng.db.execute("SELECT * FROM policy_status ORDER BY policy_id")])

    def test_central_ledger_bytes_are_unchanged_by_the_whole_net_paper_pass(self):
        import hashlib
        fx = Fixture(self)
        fx.ledger.db.commit()
        digest = lambda: hashlib.sha256(Path(fx.ledger.path).read_bytes()).hexdigest()
        before = digest()
        fx.run()
        fx.eng.run("export")
        self.assertEqual(before, digest())

    def test_per_run_budget_bounds_the_expensive_work(self):
        fx = Fixture(self)
        fx.eng.ext["netpaper"]["max_new_trades_per_run"] = 3
        fx.run()
        first = fx.eng.db.execute("SELECT count(*) FROM netpaper_trades WHERE status='COUNTERFACTUAL'").fetchone()[0]
        self.assertLessEqual(first, 3)
        for _ in range(60):
            fx.run()
        self.assertGreater(fx.eng.db.execute("SELECT count(*) FROM netpaper_trades WHERE status='COUNTERFACTUAL'").fetchone()[0], first)


class MechanicsLoader(unittest.TestCase):
    def test_pins_match_the_repository_copy_of_centrals_code(self):
        pinned = C.load_extensions()[0]["netpaper"]["mechanics_sha256"]
        for name, sha in pinned.items():
            self.assertEqual(mechanics.file_sha(CENTRAL_SRC / name), sha, f"{name} changed in the repository: review it and update the pin deliberately")

    def test_loader_returns_centrals_real_functions(self):
        import tempfile
        tmp = tempfile.mkdtemp()
        install_central_code(tmp)
        paths = C.Paths(Path(tmp) / "weighting-lab", tmp)
        mech = mechanics.load(paths, C.load_extensions()[0]["netpaper"]["mechanics_sha256"])
        self.assertTrue(callable(mech["margin"].evaluate))
        self.assertEqual(mech["execution"].FEE, FEE)
        self.assertEqual(mech["execution"].SLIP, SLIP)
        self.assertEqual(mech["execution"].fill(dict(bid=10.0, ask=11.0), 1), 11.0 * (1 + SLIP))

    def test_missing_code_is_reported(self):
        import tempfile
        tmp = tempfile.mkdtemp()
        paths = C.Paths(Path(tmp) / "weighting-lab", tmp)
        with self.assertRaises(mechanics.MechanicsUnavailable):
            mechanics.load(paths, C.load_extensions()[0]["netpaper"]["mechanics_sha256"])


if __name__ == "__main__":
    unittest.main()
