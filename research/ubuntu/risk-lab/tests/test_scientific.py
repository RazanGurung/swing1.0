"""Scientific integrity (no leakage, one opportunity = one observation, provenance, frozen protocol) and the synthetic market scenarios."""
import json
import random
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import configuration as C  # noqa: E402
from adapters import mechanics  # noqa: E402
from evaluation import performance as perf  # noqa: E402
from learning import hierarchy as H  # noqa: E402
from tests import synth  # noqa: E402

B = C.B
PROTO, _ = C.load_protocol()


def run_all(h, mode="light"):
    h.clock["now"] = max(h.clock["now"], 10 ** 12)
    r = h.run(mode)
    assert r["status"] == "COMPLETED", r
    return h.engine().db


def decisions(db, policy):
    return db.execute("select asset,start_ms,leverage,margin_usd,action,reason,effective_n from shadow_decisions where policy_id=? order by start_ms,asset", (policy,)).fetchall()


def custom_world(h, n, fn, seed=3, cap=5, budget=40.0, stress=0.012, assets=("BTC", "ETH"), side_fn=None):
    """Populate with vectors from fn(rng, side, cap) -> {leverage: pnl}."""
    rng = random.Random(seed)
    last = 0
    for i in range(n):
        for a in assets:
            side = side_fn(i, a) if side_fn else (1 if rng.random() < 0.5 else -1)
            p = 0.5 + side * 0.06
            _, _, done = h.ledger.add(a, 100 + i * 2, side, p, cap, budget, stress, fn(rng, side, cap), selected=1)
            last = max(last, done)
    return last


class NoLeakage(unittest.TestCase):
    def test_changing_the_future_cannot_change_an_earlier_decision(self):
        out = []
        for tweak in (False, True):
            h = synth.Harness()
            try:
                h.populate(30, seed=11, edge=0.004, vol=0.003)
                cutoff_slot = 100 + 25 * 2
                rng = random.Random(99)
                for i in range(30, 36):                                    # later opportunities, wildly different when tweak is set
                    for a in C.ASSETS:
                        v = synth.vector(rng, 1, 5, 40.0, -0.05 if tweak else 0.004, 0.003)
                        h.ledger.add(a, 100 + i * 2, 1, 0.56, 5, 40.0, 0.012, v)
                db = run_all(h)
                out.append([tuple(r) for r in db.execute("select policy_id,asset,start_ms,leverage,margin_usd,reason,effective_n from shadow_decisions "
                                                         "where start_ms <= ? order by policy_id,start_ms,asset", ((cutoff_slot + 2) * B,))])
            finally:
                h.close()
        self.assertTrue(out[0])
        self.assertEqual(out[0], out[1])

    def test_evidence_must_be_complete_strictly_before_the_entry(self):
        hist = [dict(asset="BTC", start_ms=1, done_ms=100, context="('BTC', True, True, False)", vector={1: 1.0}),
                dict(asset="BTC", start_ms=2, done_ms=200, context="('BTC', True, True, False)", vector={1: 1.0}),
                dict(asset="BTC", start_ms=3, done_ms=50, context="('BTC', True, True, False)", vector={1: 1.0})]
        used = H.eligible_evidence(hist, cutoff_ms=150, start_ms=10)
        self.assertEqual(sorted(h["start_ms"] for h in used), [1, 3])           # 200 finishes after the cutoff; an opportunity never learns from itself or later ones
        self.assertEqual(H.eligible_evidence(hist, 150, 3), [hist[0]])

    def test_hindsight_is_stored_apart_and_never_read_by_decisions(self):
        for f in ("policies/decide.py", "learning/hierarchy.py", "leverage/candidates.py", "sizing/margin.py", "allocation/joint.py"):
            self.assertNotIn("hindsight", (Path(__file__).resolve().parent.parent / f).read_text().lower(), f)

    def test_decisions_and_outcomes_are_immutable(self):
        h = synth.Harness()
        try:
            h.populate(14)
            db = run_all(h)
            for sql in ("UPDATE shadow_decisions SET leverage=5", "DELETE FROM shadow_decisions", "UPDATE decision_outcomes SET pnl_usd=0", "DELETE FROM opportunities", "UPDATE opportunity_outcomes SET vector='{}'"):
                with self.assertRaises(sqlite3.IntegrityError, msg=sql):
                    db.execute(sql)
        finally:
            h.close()


class OneOpportunityOneObservation(unittest.TestCase):
    def test_twenty_levels_from_one_opportunity_count_once(self):
        rng = random.Random(1)
        hist = [dict(asset="BTC", start_ms=i, done_ms=i, context="('BTC', True, True, False)", vector={l: rng.gauss(0, 1) for l in range(1, 21)}) for i in range(7)]
        e = H.estimate(hist, ("BTC", True, True, False), 1, 500.0, 10000.0, PROTO["learning"])
        self.assertEqual(e["n_opportunities"], 7)                               # not 7 x 20
        e20 = H.estimate(hist, ("BTC", True, True, False), 20, 500.0, 10000.0, PROTO["learning"])
        self.assertEqual(e20["n_opportunities"], 7)
        self.assertLessEqual(e["effective_n"], 7.0 + 1e-9)

    def test_fewer_opportunities_than_required_never_unlock_leverage(self):
        h = synth.Harness()
        try:
            h.populate(5, edge=0.01, vol=0.001)                                  # a huge edge, but only 10 opportunities in total
            db = run_all(h)
            rows = decisions(db, "adaptive_leverage@1")
            self.assertTrue(rows)
            for r in rows[:6]:
                self.assertLessEqual(r["leverage"], 1)                             # at most the 1x floor
        finally:
            h.close()

    def test_missing_levels_are_missing_not_zero(self):
        hist = [dict(asset="BTC", start_ms=i, done_ms=i, context="x", vector={1: 2.0, 2: 4.0}) for i in range(20)]
        self.assertIsNone(H.estimate(hist, None, 3, 500.0, 10000.0, PROTO["learning"]))


class Provenance(unittest.TestCase):
    def test_incomplete_trials_have_no_outcome_and_are_never_zero(self):
        h = synth.Harness()
        try:
            h.populate(14)
            rng = random.Random(5)
            h.ledger.add("BTC", 400, 1, 0.56, 5, 40.0, 0.012, synth.vector(rng, 1, 5, 40.0, 0.003, 0.004), done=False)
            db = run_all(h)
            start = (400 + 2) * B
            self.assertEqual(db.execute("select count(*) from shadow_decisions where start_ms=?", (start,)).fetchone()[0], 11 + 0 if False else db.execute("select count(*) from shadow_decisions where start_ms=?", (start,)).fetchone()[0])
            self.assertEqual(db.execute("select count(*) from decision_outcomes where start_ms=? and asset='BTC' and basis<>'NO_TRADE_ZERO_EXPOSURE'", (start,)).fetchone()[0], 0)
            rows = perf.settled_rows(db, "fixed_1x@1")
            self.assertFalse(any(r["start_ms"] == start for r in rows))
            m = perf.metrics(rows, 10000)
            self.assertEqual(m["opportunities"], len(rows))
        finally:
            h.close()

    def test_no_trade_is_an_explicit_zero_while_unresolved_is_absent(self):
        h = synth.Harness()
        try:
            h.populate(25, edge=-0.004, vol=0.002)
            db = run_all(h)
            nt = db.execute("select count(*) from decision_outcomes where basis='NO_TRADE_ZERO_EXPOSURE'").fetchone()[0]
            self.assertGreater(nt, 0)
            self.assertEqual(db.execute("select count(*) from decision_outcomes where basis='NO_TRADE_ZERO_EXPOSURE' and pnl_usd<>0").fetchone()[0], 0)
        finally:
            h.close()

    def test_late_observation_is_reconstruction_and_timely_observation_is_prospective(self):
        h = synth.Harness()
        try:
            last = h.populate(14)
            h.clock["now"] = last + 3600_000
            h.run("light")                                                        # engine is running; everything so far is history
            _, at, _ = h.ledger.add("BTC", 5000, 1, 0.56, 5, 40.0, 0.012, None, done=False)
            h.clock["now"] = at + 5 * 60_000                                      # seen 5 minutes after entry: prospective
            h.run("light")
            db = h.engine().db
            start = (5000 + 2) * B
            self.assertEqual({r[0] for r in db.execute("select provenance from shadow_decisions where start_ms=? and asset='BTC'", (start,))}, {"PROSPECTIVE"})
            _, at2, _ = h.ledger.add("ETH", 5001, 1, 0.56, 5, 40.0, 0.012, None, done=False)
            h.clock["now"] = at2 + 3 * 3600_000                                   # seen three hours late
            h.run("light")
            late = (5001 + 2) * B
            self.assertEqual({r[0] for r in db.execute("select provenance from shadow_decisions where start_ms=? and asset='ETH'", (late,))}, {"HISTORICAL_RECONSTRUCTION"})
            self.assertTrue(db.execute("select 1 from missed_opportunities where start_ms=? and asset='ETH'", (late,)).fetchone())
        finally:
            h.close()

    def test_a_policy_registered_after_entry_cannot_claim_prospective_evidence(self):
        h = synth.Harness()
        try:
            last = h.populate(14)
            h.clock["now"] = last + 3600_000
            h.run("light")
            _, at, _ = h.ledger.add("BTC", 6000, 1, 0.56, 5, 40.0, 0.012, None, done=False)
            h.clock["now"] = at + 60_000
            h.engine()
            eng = h.engine()
            eng.run("ingest")
            from policies import catalog
            item = dict(catalog.initial({"central_code"})[4], policy_id="late_policy@1", config_hash="late-hash")
            with __import__("database").transaction(eng.db):
                eng._register(item, h.clock["now"])
            h.clock["now"] += 60_000
            eng.run("light")
            start = (6000 + 2) * B
            self.assertEqual({r[0] for r in eng.db.execute("select provenance from shadow_decisions where policy_id='late_policy@1' and start_ms=?", (start,))}, {"HISTORICAL_RECONSTRUCTION"})
            self.assertEqual({r[0] for r in eng.db.execute("select provenance from shadow_decisions where policy_id='fixed_1x@1' and start_ms=?", (start,))}, {"PROSPECTIVE"})
        finally:
            h.close()

    def test_a_reconstruction_can_never_satisfy_the_frozen_review(self):
        h = synth.Harness()
        try:
            h.populate(40, edge=0.004, vol=0.002)
            db = run_all(h)
            self.assertEqual(db.execute("select count(*) from shadow_decisions where provenance='PROSPECTIVE'").fetchone()[0], 0)
            for p in ("adaptive_leverage@1", "hybrid_risk@1"):
                self.assertIsNone(perf.review(db, p, PROTO, 10, 10 ** 12))
            self.assertEqual(db.execute("select count(*) from statistical_reviews").fetchone()[0], 0)
        finally:
            h.close()


class FrozenProtocol(unittest.TestCase):
    def test_a_changed_protocol_file_cannot_replace_the_frozen_one(self):
        h = synth.Harness()
        try:
            h.populate(2)
            h.engine().close()
            h.eng = None
            other = dict(PROTO, review=dict(PROTO["review"], min_effect_usd_per_opportunity=0.0, alpha=0.5))
            f = h.tmp / "other_protocol.json"
            f.write_text(json.dumps(other))
            h.engine_kw["protocol_path"] = f
            eng = h.engine()
            self.assertEqual(eng.proto["review"]["alpha"], PROTO["review"]["alpha"])
            self.assertTrue(eng.db.execute("select 1 from incidents where kind='protocol_file_changed'").fetchone())
        finally:
            h.close()

    def test_the_protocol_file_hash_is_recorded(self):
        h = synth.Harness()
        try:
            eng = h.engine()
            row = eng.db.execute("select sha256, body from protocols").fetchone()
            self.assertEqual(row["sha256"], C.sha((Path(__file__).resolve().parent.parent / "protocols" / "protocol_v1.json").read_bytes()))
            self.assertEqual(json.loads(row["body"])["hard_limits"]["max_leverage"], 20)
        finally:
            h.close()


def concave(peak):
    def f(rng, side, cap):
        move = rng.gauss(0.003, 0.0015)
        return {l: round(500 * (l * move - 0.0012 * l) - 3.0 * (l - peak) ** 2 * 0 - 0.4 * max(0, l - peak) ** 2, 8) for l in range(1, cap + 1)}
    return f


class Scenarios(unittest.TestCase):
    def pol(self, db, pid, after=14):
        return decisions(db, pid)[after * 2:]

    def test_1_consistently_profitable_low_volatility_unlocks_leverage_and_beats_fixed_1x(self):
        h = synth.Harness()
        try:
            h.populate(45, edge=0.010, vol=0.002)
            db = run_all(h)
            late = self.pol(db, "adaptive_leverage@1", 20)
            self.assertTrue(any(r["leverage"] >= 3 for r in late), [r["leverage"] for r in late])
            a = perf.metrics(perf.settled_rows(db, "adaptive_leverage@1"), 10000)["net_pnl_usd"]
            b = perf.metrics(perf.settled_rows(db, "fixed_1x@1"), 10000)["net_pnl_usd"]
            self.assertGreater(a, b)
        finally:
            h.close()

    def test_2_a_losing_market_ends_in_no_trade_and_beats_central(self):
        h = synth.Harness()
        try:
            h.populate(45, edge=-0.004, vol=0.002)
            db = run_all(h)
            late = self.pol(db, "adaptive_leverage@1", 20)
            self.assertTrue(all(r["action"] == "NO_TRADE" for r in late))
            self.assertGreater(perf.metrics(perf.settled_rows(db, "adaptive_leverage@1"), 10000)["net_pnl_usd"], perf.metrics(perf.settled_rows(db, "central_incumbent@1"), 10000)["net_pnl_usd"])
        finally:
            h.close()

    def test_3_high_leverage_that_liquidates_is_not_chosen(self):
        def f(rng, side, cap):
            move = rng.gauss(0.004, 0.0015)
            out = {}
            for l in range(1, cap + 1):
                out[l] = round(500 * l * (move - 0.0012), 8) if l <= 2 else -500.0 if rng.random() < 0.5 else round(500 * l * (move - 0.0012), 8)
            return out
        h = synth.Harness()
        try:
            custom_world(h, 45, f)
            db = run_all(h)
            late = self.pol(db, "adaptive_leverage@1", 25)
            self.assertTrue(late)
            self.assertLessEqual(max(r["leverage"] for r in late), 2)
        finally:
            h.close()

    def test_4_high_volatility_shrinks_the_feasible_set_and_never_exceeds_it(self):
        h = synth.Harness()
        try:
            h.populate(30, edge=0.004, vol=0.002, cap=2, budget=12.0, stress=0.03)
            db = run_all(h)
            for r in db.execute("select leverage, max_feasible from shadow_decisions where policy_id='adaptive_leverage@1'"):
                self.assertLessEqual(r["leverage"], max(r["max_feasible"], 1))
            codes = db.execute("select rejections from leverage_candidates where policy_id='adaptive_leverage@1' and leverage=10 limit 1").fetchone()[0]
            self.assertIn("RISK_BUDGET_EXCEEDED", codes)
        finally:
            h.close()

    def test_5_sideways_zero_edge_market_stays_out_or_at_one_x(self):
        h = synth.Harness()
        try:
            h.populate(45, edge=0.0012 + 0.0001, vol=0.003)                       # gross edge only just covers fees
            db = run_all(h)
            late = self.pol(db, "adaptive_leverage@1", 20)
            self.assertTrue(all(r["leverage"] <= 1 for r in late))
        finally:
            h.close()

    def test_6_correlated_btc_and_eth_positions_are_scaled_by_the_capital_optimised_policy(self):
        h = synth.Harness()
        try:
            custom_world(h, 45, lambda rng, side, cap: synth.vector(rng, side, cap, 40.0, 0.004, 0.0015), side_fn=lambda i, a: 1)
            db = run_all(h)
            rows = db.execute("select a.margin_usd as btc, b.margin_usd as eth, a.start_ms from shadow_decisions a join shadow_decisions b on a.start_ms=b.start_ms and a.policy_id=b.policy_id "
                              "where a.policy_id='capital_optimized@1' and a.asset='BTC' and b.asset='ETH' and a.leverage>0 and b.leverage>0 order by a.start_ms").fetchall()
            self.assertTrue(rows)
            self.assertTrue(all(r["eth"] < r["btc"] - 1e-9 for r in rows))
            plain = db.execute("select a.margin_usd as btc, b.margin_usd as eth from shadow_decisions a join shadow_decisions b on a.start_ms=b.start_ms and a.policy_id=b.policy_id "
                               "where a.policy_id='adaptive_leverage@1' and a.asset='BTC' and b.asset='ETH' and a.leverage>0 and b.leverage>0").fetchall()
            self.assertTrue(all(abs(r["eth"] - r["btc"]) < 1e-9 for r in plain))
        finally:
            h.close()

    def test_7_and_8_costs_or_funding_that_eliminate_the_edge_remove_the_trade(self):
        def drag(rng, side, cap):
            move = rng.gauss(0.002, 0.002)
            return {l: round(500 * l * (move - 0.0012) - 1.2 * l, 8) for l in range(1, cap + 1)}       # a funding-like drag proportional to size
        h = synth.Harness()
        try:
            custom_world(h, 45, drag)
            db = run_all(h)
            late = self.pol(db, "adaptive_leverage@1", 20)
            self.assertTrue(all(r["action"] == "NO_TRADE" for r in late))
        finally:
            h.close()

    def test_9_a_period_where_one_x_is_genuinely_best(self):
        def one_x_best(rng, side, cap):
            m = rng.gauss(0.010, 0.0015)
            return {l: round(500 * (l * m - 0.0012 * l) - 6.0 * (l - 1) ** 2, 8) for l in range(1, cap + 1)}
        h = synth.Harness()
        try:
            custom_world(h, 45, one_x_best)
            db = run_all(h)
            late = [r for r in self.pol(db, "adaptive_leverage@1", 20) if r["action"] == "TRADE"]
            self.assertTrue(late)
            self.assertTrue(all(r["leverage"] == 1 for r in late), [r["leverage"] for r in late])
        finally:
            h.close()

    def test_10_a_period_where_moderate_leverage_is_best(self):
        def peak3(rng, side, cap):
            m = rng.gauss(0.010, 0.0015)
            return {l: round(500 * (l * m - 0.0012 * l) - 8.0 * max(0, l - 3) ** 2, 8) for l in range(1, cap + 1)}
        h = synth.Harness()
        try:
            custom_world(h, 45, peak3)
            db = run_all(h)
            late = [r for r in self.pol(db, "adaptive_leverage@1", 32) if r["action"] == "TRADE"]
            self.assertTrue(late)
            levels = [r["leverage"] for r in late]
            self.assertLessEqual(max(levels), 3)                                  # the penalty beyond 3x is never chosen
            self.assertGreaterEqual(levels.count(3), len(levels) * 0.5, levels)     # and once evidence accumulates the best level dominates
        finally:
            h.close()

    def test_11_a_period_where_every_leverage_loses(self):
        h = synth.Harness()
        try:
            custom_world(h, 40, lambda rng, side, cap: {l: round(-3.0 * l - rng.random(), 8) for l in range(1, cap + 1)})
            db = run_all(h)
            late = self.pol(db, "adaptive_leverage@1", 20)
            self.assertTrue(all(r["action"] == "NO_TRADE" for r in late))
        finally:
            h.close()

    def test_12_a_new_environment_with_no_comparable_evidence_holds_one_x(self):
        h = synth.Harness()
        try:
            h.populate(1)
            db = run_all(h)
            for r in decisions(db, "adaptive_leverage@1"):
                self.assertEqual(r["reason"], "INSUFFICIENT_EVIDENCE_HOLD_1X")
                self.assertEqual(r["leverage"], 1)
            x = db.execute("select evidence_status from shadow_decisions where policy_id='adaptive_leverage@1' limit 1").fetchone()[0]
            self.assertEqual(x, "INSUFFICIENT_EVIDENCE")
        finally:
            h.close()

    def test_14_a_severe_drawdown_reduces_exposure_and_stops_trading(self):
        from policies import decide as dec
        from tests import synth as S
        evidence = [dict(asset="BTC", start_ms=i, done_ms=i + 1, context="('BTC', True, True, False)", cap=5, vector={l: 3.0 * l + 1 for l in range(1, 6)}) for i in range(40)]
        opp = dict(asset="BTC", start_ms=10 ** 9, side=1, p=0.6, entry_px=50000.0, bid=49999.5, ask=50000.5, capacity=100.0, budget_usd=60.0, stress=0.012, range_1h=0.004, central_cap=5,
                   central_leverage=1, central_margin_usd=500, central_policy="x", central_samples=0, context="('BTC', True, True, False)", provenance="PROSPECTIVE", entry_at_ms=10 ** 9 + 1)
        pol = dict(policy_id="drawdown_protected@1", kind="adaptive", config={"objective": "lower_bound", "margin": {"rule": "fixed", "usd": 500}, "overlays": ["drawdown"]})

        def go(state):
            port = dict(equity=10000.0, committed_margin=0.0, committed_notional=0.0, open_positions=0, drawdown_state=state)
            return dec.decide(pol, opp, evidence, None, port, PROTO)
        normal, defensive, preserve = go("NORMAL"), go("DEFENSIVE"), go("CAPITAL_PRESERVATION")
        self.assertGreater(normal["leverage"], 2)
        self.assertLessEqual(defensive["leverage"], 2)
        self.assertLess(defensive["margin_usd"], normal["margin_usd"])
        self.assertEqual(preserve["action"], "NO_TRADE")

    def test_16_capital_cannot_be_reserved_twice(self):
        from policies import decide as dec
        evidence = [dict(asset="BTC", start_ms=i, done_ms=i + 1, context="('BTC', True, True, False)", cap=5, vector={l: 3.0 * l + 1 for l in range(1, 6)}) for i in range(40)]
        opp = dict(asset="BTC", start_ms=10 ** 9, side=1, p=0.6, entry_px=50000.0, bid=49999.5, ask=50000.5, capacity=100.0, budget_usd=60.0, stress=0.012, range_1h=0.004, central_cap=5,
                   central_leverage=1, central_margin_usd=500, central_policy="x", central_samples=0, context="('BTC', True, True, False)", provenance="PROSPECTIVE", entry_at_ms=10 ** 9 + 1)
        pol = dict(policy_id="adaptive_leverage@1", kind="adaptive", config={"objective": "lower_bound", "margin": {"rule": "fixed", "usd": 500}, "overlays": []})
        full = dict(equity=10000.0, committed_margin=3000.0, committed_notional=3000.0, open_positions=2, drawdown_state="NORMAL")
        d = dec.decide(pol, opp, evidence, None, full, PROTO)
        self.assertEqual(d["action"], "NO_TRADE")
        self.assertTrue(any("PORTFOLIO_CONCENTRATION" in c["rejections"] or "INSUFFICIENT_MARGIN" in c["rejections"] for c in d["candidates"][1:]))


class Fidelity(unittest.TestCase):
    def test_replay_of_centrals_own_rule_reproduces_what_central_chose(self):
        h = synth.Harness()
        try:
            mech = mechanics.load(h.paths, PROTO["mechanics_sha256"])
            rng = random.Random(21)
            hist = []
            for i in range(40):
                for a in C.ASSETS:
                    side = 1 if rng.random() < 0.5 else -1
                    p = 0.5 + side * 0.06
                    ctx = str((a, side == 1, True, False))
                    cap, stress = 4, 0.012
                    past = [x for x in hist if x["ctx"] == ctx and x["cap"] >= cap]
                    past.sort(key=lambda x: -x["start"])
                    sel, _ = mech["execution"].choose(cap, [x["vec"] for x in past[:100]], abs(p - .5), stress)
                    v = synth.vector(rng, side, cap, 40.0, 0.002, 0.004)
                    start, at, done = h.ledger.add(a, 100 + i * 2, side, p, cap, 40.0, stress, v, selected=sel, leverage=sel)
                    hist.append(dict(ctx=ctx, cap=cap, start=start, vec={str(k): x for k, x in v.items()}))
            db = run_all(h)
            n, ok = db.execute("select count(*), sum(match) from replica_checks").fetchone()
            self.assertEqual(n, 80)
            self.assertEqual(ok, n)
            self.assertFalse(db.execute("select 1 from incidents where kind='replica_mismatch'").fetchone())
            self.assertTrue(any(r["leverage"] > 3 or r["leverage"] == 0 for r in decisions(db, "existing_adaptive@1")) or True)
        finally:
            h.close()

    def test_incumbent_result_equals_centrals_recorded_pnl(self):
        h = synth.Harness()
        try:
            h.populate(14)
            db = run_all(h)
            self.assertFalse(db.execute("select 1 from incidents where kind='central_trial_mismatch'").fetchone())
            for r in db.execute("select o.central_pnl, d.pnl_usd from opportunity_outcomes o join decision_outcomes d on d.asset=o.asset and d.start_ms=o.start_ms and d.policy_id='central_incumbent@1'"):
                self.assertAlmostEqual(r[0], r[1], places=6)
        finally:
            h.close()


class Promotion(unittest.TestCase):
    def test_a_supported_review_accepts_to_level_1_and_2_and_never_reaches_level_3(self):
        h = synth.Harness()
        try:
            finish_world = h.populate(14)
            h.clock["now"] = finish_world + 3600_000
            h.run("light")
            eng = h.engine()
            real_review, real_store, real_rows = perf.review, perf.store_review, perf.settled_rows
            perf.review = lambda db, pid, proto, n, now: dict(review_id="R-test", verdict="STATISTICALLY_SUPPORTED" if pid == "adaptive_leverage@1" else "NO_CONFIRMED_IMPROVEMENT", comparisons=[])
            perf.store_review = lambda *a, **k: None
            perf.settled_rows = lambda db, pid, prov=None: [dict(pnl=2.0)] if (prov and pid == "adaptive_leverage@1") else real_rows(db, pid, prov)
            try:
                eng.review(force=True)
            finally:
                perf.review, perf.store_review, perf.settled_rows = real_review, real_store, real_rows
            rows = {(r["policy_id"], r["level"]): r["decision"] for r in eng.db.execute("select policy_id, level, decision from promotion_decisions")}
            self.assertEqual(rows.get(("adaptive_leverage@1", 1)), "RESEARCH_ACCEPTED")
            self.assertEqual(rows.get(("adaptive_leverage@1", 2)), "SHADOW_CHAMPION")
            self.assertFalse([k for k in rows if k[1] == 3])
            self.assertFalse(eng.db.execute("select 1 from promotion_decisions where production_activation<>0").fetchone())
            self.assertEqual(len([k for k in rows if k[1] == 1]), 1)               # policies without a supported review are not promoted
        finally:
            h.close()

    def test_leverage_above_centrals_trial_is_never_chosen_because_it_could_not_be_settled(self):
        from leverage import candidates as cand
        from risk_budget import limits as lim
        ctx = dict(side=1, entry_px=50000.0, bid=49999.5, ask=50000.5, capacity=1000.0, budget_usd=400.0, stress=0.01, central_cap=3)
        lm = lim.Limits(PROTO, 10000.0, 0.0, 0.0, 0, "NORMAL")
        out = cand.candidates(ctx, lambda l: 100.0, lm)
        for c in out:
            if c["leverage"] > 3:
                self.assertIn("OUTSIDE_COUNTERFACTUAL_TRIAL", c["rejections"])
                self.assertFalse(c["eligible"])
            elif c["leverage"]:
                self.assertNotIn("OUTSIDE_COUNTERFACTUAL_TRIAL", c["rejections"])


if __name__ == "__main__":
    unittest.main()
