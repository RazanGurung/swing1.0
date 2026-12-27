"""Virtual portfolio accounting: reservation, release, no double spending, no replenishment, reconciliation."""
import unittest

import common as C
import portfolios as PF

FAR = 10 ** 13


def run_all(eng):
    PF.build_examples(eng, FAR)
    return PF.run(eng, FAR)


class Accounting(C.Base):
    def setUp(self):
        self.tmp, self.eng = C.fresh_engine()

    def rows(self, pid):
        return [dict(r) for r in self.eng.db.execute("select p.*, o.slot from leverage_positions p join leverage_opportunities o using(opportunity_id) where portfolio_id=? order by o.decided_ms,o.asset", (pid,))]

    def test_fixed_portfolio_books_exactly_the_settled_outcome_without_scaling(self):
        for slot in range(100, 106):
            C.add_opp(self.eng, slot, C.grid(lambda l, m, s=slot: ((s - 102) * 3.0 * l, 0)))
        run_all(self.eng)
        for r in self.rows("lev-fixed-5x"):
            self.assertEqual(r["action"], "TRADE")
            self.assertAlmostEqual(r["net_pnl_usd"], (r["slot"] - 102) * 3.0 * 5)
            self.assertEqual((r["leverage"], r["margin_usd"]), (5, 500.0))
        self.assertTrue(all(r["action"] == "NO_TRADE" and r["net_pnl_usd"] is None for r in self.rows("lev-no-trade")))

    def test_equity_equals_initial_plus_booked_pnl_and_reconciles(self):
        for slot in range(100, 110):
            C.add_opp(self.eng, slot, C.grid(lambda l, m, s=slot: ((-1) ** s * 10.0 * l, 0)))
        run_all(self.eng)
        for pid in ("lev-fixed-1x", "lev-fixed-10x", "lev-fixed-20x", "lev-no-trade"):
            rec = PF.reconcile(self.eng, pid)
            self.assertTrue(rec["ok"], (pid, rec))
            booked = sum(r["net_pnl_usd"] or 0 for r in self.rows(pid))
            self.assertAlmostEqual(rec["equity"], 10000 + booked)

    def test_margin_is_reserved_once_and_released_once(self):
        for slot in range(100, 104):
            C.add_opp(self.eng, slot, C.grid(lambda l, m: (5.0, 0)))
        run_all(self.eng)
        led = self.eng.db.execute("select kind,count(*) n from leverage_ledger where portfolio_id='lev-fixed-3x' group by kind").fetchall()
        counts = {r["kind"]: r["n"] for r in led}
        self.assertEqual(counts["RESERVE_MARGIN"], counts["RELEASE_MARGIN"])
        self.assertEqual(counts["RESERVE_MARGIN"], counts["BOOK_PNL"])
        self.assertEqual(self.eng.db.execute("select count(*) from (select 1 from leverage_ledger group by portfolio_id,opportunity_id,kind having count(*)>1)").fetchone()[0], 0)

    def test_rerun_never_duplicates_decisions(self):
        for slot in range(100, 104):
            C.add_opp(self.eng, slot, C.grid(lambda l, m: (5.0, 0)))
        run_all(self.eng)
        n = self.eng.db.execute("select count(*) from leverage_positions").fetchone()[0]
        run_all(self.eng)
        self.assertEqual(self.eng.db.execute("select count(*) from leverage_positions").fetchone()[0], n)

    def test_losses_cannot_exceed_margin_and_there_is_no_replenishment(self):
        # two simultaneous opportunities (BTC and ETH, same slot), each losing the full margin of a 1000 USD trade; with enough of them capital is exhausted
        for slot in range(100, 100 + 30):
            C.add_opp(self.eng, slot, C.grid(lambda l, m: (-float(m), 1), levs=[20], margins=(1000,)), asset="BTC")
        eng = self.eng
        # a bespoke fixed-like portfolio that always trades 20x/1000 to exhaust capital
        from configuration import canonical
        eng.db.execute("INSERT INTO leverage_portfolios VALUES('lev-test-all-in','FIXED','fixed_20x@1',?,0,10000.0,'test')", (canonical(dict(type="fixed", cell="G:20:1000")),))
        run_all(eng)
        rows = self.rows("lev-test-all-in")
        trades = [r for r in rows if r["action"] == "TRADE"]
        self.assertEqual(len(trades), 10)                              # 10 x 1000 USD of margin, each lost in full
        self.assertTrue(all(r["action"] in ("INSOLVENT", "CAPITAL_UNAVAILABLE") for r in rows[10:]))
        self.assertTrue(any(r["action"] == "INSOLVENT" for r in rows[10:]))
        rec = PF.reconcile(eng, "lev-test-all-in")
        self.assertTrue(rec["ok"])
        self.assertAlmostEqual(rec["equity"], 0.0)
        self.assertGreaterEqual(rec["lowest_cash"], -1e-6)

    def test_overlapping_positions_cannot_double_spend_margin(self):
        # slot spacing is 4h but each position lives 12h -> three are open at once; 3 x 1500 margin on a 3000 account cannot all fit
        from configuration import canonical
        for slot in range(100, 110):
            C.add_opp(self.eng, slot, {(5, 1500.0): (10.0, 0)})
        self.eng.db.execute("INSERT INTO leverage_portfolios VALUES('lev-test-big','FIXED','x',?,0,3000.0,'test')", (canonical(dict(type="fixed", cell="G:5:1500")),))
        run_all(self.eng)
        rows = [r for r in self.rows("lev-test-big")]
        self.assertTrue(rows)
        rec = PF.reconcile(self.eng, "lev-test-big")
        self.assertTrue(rec["ok"], rec)
        self.assertGreaterEqual(rec["lowest_cash"], -1e-6)
        self.assertTrue(any(r["action"] == "CAPITAL_UNAVAILABLE" for r in rows))

    def test_unusable_outcomes_are_not_eligible_and_never_zero_pnl(self):
        C.add_opp(self.eng, 100, C.grid(lambda l, m: (5.0, 0)), evidence="PARTIAL_EVIDENCE")
        C.add_opp(self.eng, 101, C.grid(lambda l, m: (5.0, 0)))
        run_all(self.eng)
        r = self.rows("lev-fixed-3x")
        self.assertEqual(r[0]["action"], "NOT_ELIGIBLE")
        self.assertIsNone(r[0]["net_pnl_usd"])
        self.assertEqual(r[1]["action"], "TRADE")

    def test_head_of_line_a_pending_opportunity_holds_back_later_ones(self):
        C.add_opp(self.eng, 101, C.grid(lambda l, m: (5.0, 0)))
        oid = C.add_opp(self.eng, 100, C.grid(lambda l, m: (5.0, 0)))
        self.eng.db.execute("drop trigger leverage_opportunities_no_update") if False else None
        self.eng.db.execute("UPDATE leverage_settlement_queue SET state='PENDING' WHERE scenario_id LIKE ?", (f"S-{oid}-%",))
        run_all(self.eng)
        self.assertEqual(self.eng.db.execute("select count(*) from leverage_positions").fetchone()[0], 0)        # nothing is decided until the earlier one settles

    def test_challenger_portfolio_only_sees_opportunities_after_its_creation(self):
        from configuration import canonical
        for slot in range(100, 110):
            C.add_opp(self.eng, slot, C.grid(lambda l, m: (5.0, 0)))
        start = (105 + 1) * C.B
        self.eng.db.execute("INSERT INTO leverage_portfolios VALUES('lev-challenger-x','CHALLENGER','joint@1',?,?,10000.0,'t')", (canonical(dict(type="policy", policy_id="joint@1")), start))
        run_all(self.eng)
        ds = [r["decided_ms"] for r in self.eng.db.execute("select decided_ms from leverage_positions where portfolio_id='lev-challenger-x'")]
        self.assertTrue(ds and min(ds) >= start)


if __name__ == "__main__":
    unittest.main()
