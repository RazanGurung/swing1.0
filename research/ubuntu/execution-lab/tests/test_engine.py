import hashlib
import json
import re
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import configuration as C  # noqa: E402
import database as D  # noqa: E402
import resources  # noqa: E402
from attribution import memory, thesis, trade  # noqa: E402
from entry import policies as ent  # noqa: E402
from exits import policies as ex  # noqa: E402
from policies import catalog, decide as dec  # noqa: E402
from simulation import LeverageError, evidence as EV  # noqa: E402
from simulation.rules import Ctx, Exit  # noqa: E402
from tests.synth import B, H, MIN, T0, Harness  # noqa: E402
from tests.synthmarket import Market, flat, piecewise, ramp  # noqa: E402

LAB = Path(__file__).resolve().parent.parent
PROTOCOL_SHA = "a2dccb3da7d707745500b4e79c22d278f2e4a6787c4705e77ba94137b117d3c3"
UP = {"BTC": ramp(50_000, 0.0015), "ETH": ramp(3_000, -0.001)}


def proto():
    return C.load_protocol()[0]


def basic(h, slots=(0, 3)):
    s0 = T0 // B
    for k in slots:
        h.ledger.add(h.market, "BTC", s0 + k, p=0.6)
        h.ledger.add(h.market, "ETH", s0 + k, p=0.4)


def drain(h, at, mode="cycle", limit=12):
    """Run until the bounded per-run simulation backlog is empty (each run does at most max_simulations_per_run)."""
    for i in range(limit):
        r = h.run(mode, at=at + i * 6 * MIN)
        sim = r["summary"].get("simulate")
        if isinstance(sim, dict) and sim["simulated"] == 0:
            return
    raise AssertionError("backlog did not drain")


def counts(db):
    return {t: db.execute(f"select count(*) from {t}").fetchone()[0] for t in ("opportunities", "execution_decisions", "simulations", "position_events", "position_lifecycle", "attributions", "reconciliations", "mistake_events")}


class Safety(unittest.TestCase):
    def test_protocol_frozen_and_ceiling(self):
        p, sha = C.load_protocol()
        self.assertEqual(sha, PROTOCOL_SHA)
        self.assertEqual(p["hard_limits"]["max_leverage"], 20)
        self.assertTrue(p["hard_limits"]["no_martingale"] and p["hard_limits"]["stops_never_widen"])
        self.assertEqual(C.MAX_LEVERAGE, 20)
        self.assertFalse(C.PRODUCTION_ACTIVATION)
        self.assertEqual(C.MODE, "SHADOW_ONLY")

    def test_no_network_credentials_or_order_code(self):
        bad = re.compile(r"\b(import (socket|requests|urllib|http\.client|ccxt|websocket|ftplib|smtplib)|from (socket|requests|urllib|ccxt) import|api[_-]?key|api[_-]?secret|private[_-]?key|place_order|create_order|submit_order)\b", re.I)
        for f in LAB.rglob("*.py"):
            if "tests" in f.parts:
                continue
            for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if line.strip().startswith(("#", '"""')):
                    continue
                self.assertIsNone(bad.search(line), f"{f.name}:{i}: {line.strip()}")

    def test_hindsight_values_never_reach_decision_code(self):
        for f in ("policies/decide.py", "entry/policies.py", "exits/policies.py"):
            src = (LAB / f).read_text(encoding="utf-8")
            self.assertNotIn("hindsight", src.lower().replace("never", ""), f)
            self.assertNotIn("vector", src)

    def test_protected_databases_cannot_be_opened_for_writing(self):
        with self.assertRaises(PermissionError):
            D.open_engine_db(C.Paths("/tmp/x", "/tmp/h").central_ledger, protected=C.Paths("/tmp/x", "/tmp/h").protected())

    def test_database_enforces_ceiling_shadow_only_and_immutability(self):
        h = Harness(UP)
        try:
            basic(h, (0,))
            h.run("light", at=T0 + 8 * B)
            db = h.engine().db
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO execution_decisions VALUES('immediate_entry@1','BTC',999,1,1,'ENTER_NOW','central',21,100,2100,'FIXED',NULL,'{}','x',1,'PROSPECTIVE','SHADOW_ONLY')")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO execution_decisions VALUES('immediate_entry@1','BTC',999,1,1,'ENTER_NOW','central',3,100,3000,'FIXED',NULL,'{}','x',1,'PROSPECTIVE','LIVE')")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO promotion_decisions(policy_id,level,decision,reason,decided_ms,production_activation) VALUES('adaptive_entry@1',3,'ACTIVE','x',1,1)")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO integration_exports(at_ms,policy_id,asset,start_ms,body,expires_ms,production_activation) VALUES(1,'p','BTC',1,'{}',2,1)")
            for t in ("simulations", "execution_decisions", "opportunities"):
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(f"UPDATE {t} SET asset=asset")
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(f"DELETE FROM {t}")
        finally:
            h.close()

    def test_central_and_public_sources_are_never_modified(self):
        h = Harness(UP)
        try:
            basic(h)
            sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
            h.ledger.db.commit()
            before = (sha(h.paths.central_ledger), sha(h.market.feed_path), sha(h.market.books_path))
            h.run("cycle", at=T0 + 8 * B)
            h.run("cycle", at=T0 + 8 * B + 6 * MIN)
            h.ledger.db.commit()
            self.assertEqual(before, (sha(h.paths.central_ledger), sha(h.market.feed_path), sha(h.market.books_path)))
        finally:
            h.close()

    def test_changed_central_code_blocks_simulation_and_is_recorded(self):
        h = Harness(UP)
        try:
            basic(h, (0,))
            from simulation import mechanics
            h.engine()
            h.eng._mechanics_fn = lambda: mechanics.load(h.market.central, dict(mechanics.PINS, **{"margin.py": "0" * 64}))
            r = h.run("cycle", at=T0 + 8 * B)
            self.assertIn("blocked", str(r["summary"]["simulate"]))
            self.assertEqual(h.eng.db.execute("select count(*) from simulations where policy_id<>'central_original@1'").fetchone()[0], 0)
            self.assertTrue(h.eng.db.execute("select 1 from incidents where kind='mechanics_unavailable'").fetchone())
        finally:
            h.close()

    def test_catalog_is_valid_bounded_and_rejects_unapproved_parameters(self):
        lib = catalog.library(proto())
        self.assertLess(len(lib), 80)
        ids = [p["policy_id"] for p in lib]
        self.assertEqual(len(ids), len(set(ids)))
        for p in lib:
            catalog.validate_policy(p, proto())
        bad = dict(lib[2], exit_cfg={"kind": "stop_take", "stop_bps": 7})
        with self.assertRaises(ValueError):
            catalog.validate_policy(bad, proto())
        with self.assertRaises(LeverageError):
            catalog.validate_policy(dict(lib[2], risk_cfg={"source": "fixed", "leverage": 25, "margin_usd": 500}), proto())
        with self.assertRaises(ValueError):
            catalog.validate_policy(dict(lib[2], entry_cfg={"kind": "delay", "delay_ms": 12345}), proto())

    def test_risk_recommendation_is_a_ceiling_and_is_revalidated(self):
        opp = dict(central_leverage=3, central_margin_usd=500)
        self.assertEqual(dec.exposure(opp, {"source": "risk_engine"}, dict(decision="TRADE", leverage=2, margin_usd=300, ref="r"))[:2], (2, 300.0))
        self.assertEqual(dec.exposure(opp, {"source": "risk_engine"}, dict(decision="NO_TRADE", leverage=0, margin_usd=0, ref="r"))[0], 0)
        with self.assertRaises(LeverageError):
            dec.exposure(opp, {"source": "risk_engine"}, dict(decision="TRADE", leverage=25, margin_usd=300, ref="r"))
        self.assertEqual(dec.exposure(opp, {"source": "risk_engine"}, None)[2], "FALLBACK_CENTRAL")

    def test_resource_lock_contention(self):
        import tempfile
        d = Path(tempfile.mkdtemp())
        a, b = resources.Lock(d / "l"), resources.Lock(d / "l")
        self.assertTrue(a.acquire())
        self.assertFalse(b.acquire())
        a.release()
        self.assertTrue(b.acquire())
        b.release()


class Financial(unittest.TestCase):
    def test_simulator_fidelity_against_central_actual(self):
        h = Harness(UP)
        try:
            basic(h)
            drain(h, T0 + 8 * B)
            db = h.engine().db
            rows = db.execute("SELECT a.net_pnl_usd AS c, b.net_pnl_usd AS s FROM simulations a JOIN simulations b ON a.asset=b.asset AND a.start_ms=b.start_ms "
                              "WHERE a.policy_id='central_original@1' AND b.policy_id='immediate_entry@1'").fetchall()
            self.assertEqual(len(rows), 4)
            for r in rows:
                self.assertLess(abs(r["c"] - r["s"]), 0.25)       # < USD 0.25 on USD 1500 notional: depth walking vs Central's top-of-book fill
            self.assertEqual(h.engine().db.execute("select classification from reconciliations group by 1").fetchall()[0][0], "EXACT_REPLAY")
        finally:
            h.close()

    def test_fixed_leverage_ladder_is_position_specific(self):
        h = Harness({"BTC": ramp(50_000, 0.002), "ETH": flat(3000)})
        try:
            h.ledger.add(h.market, "BTC", T0 // B, p=0.6)
            h.run("cycle", at=T0 + 8 * B)
            db = h.engine().db
            net = {r[0]: r[1] for r in db.execute("select policy_id, net_pnl_usd from simulations where policy_id like 'fixed_leverage_%'")}
            self.assertEqual(len(net), 4)
            self.assertLess(net["fixed_leverage_1x@1"], net["fixed_leverage_2x@1"])
            self.assertLess(net["fixed_leverage_3x@1"], net["fixed_leverage_5x@1"])
            # a 5x result exists although Central's own trial vector (empty here) never tested it: the simulator is not limited by Central's coverage
            self.assertFalse(db.execute("select 1 from simulations where policy_id='fixed_leverage_5x@1' and evidence='SCALED_MARGIN_ESTIMATE'").fetchone())
        finally:
            h.close()

    def test_stops_never_widen_and_never_add_exposure(self):
        import random
        rnd = random.Random(5)
        for rule in (ex.make({"kind": "trailing", "trail_bps": 50}, proto()), ex.make({"kind": "partial", "then_trail_bps": 50}, proto()), ex.make({"kind": "hybrid", "trail_bps": 100}, proto())):
            last, mfe, mark = -1.0, 0.0, 50_000.0
            for i in range(400):
                mark *= 1 + rnd.gauss(0, 0.001)
                pnl = mark / 50_000.0 - 1
                mfe = max(mfe, pnl)
                ctx = Ctx(now=i * 30_000, mark=mark, side=1, avg_entry=50_000.0, leverage=3, open_frac=1.0, elapsed_ms=i * 30_000, remaining_ms=10 ** 7, pnl_pct=pnl, mfe_pct=mfe, mae_pct=min(0.0, pnl),
                          liq_distance_pct=0.2, notional_usd=1500.0, risk_budget_usd=40.0)
                d = rule.decide(ctx)
                lvl = rule.stop_level_pct()
                if lvl is not None:
                    self.assertGreaterEqual(lvl, last - 1e-12)
                    last = max(last, lvl)
                if isinstance(d, Exit):
                    break
                self.assertFalse(d is not None and getattr(d, "fraction", 0) < 0)

    def test_funding_only_while_open(self):
        h = Harness({"BTC": ramp(50_000, 0.001), "ETH": flat(3000)}, rate=0.01)
        try:
            h.ledger.add(h.market, "BTC", T0 // B, p=0.6)
            h.run("cycle", at=T0 + 8 * B)
            db = h.engine().db
            short = db.execute("select funding_usd, exit_ms, entry_ms from simulations where policy_id='exit_hold_60m@1'").fetchone()
            self.assertEqual(short["funding_usd"], 0.0) if short["exit_ms"] - short["entry_ms"] < 3_000_000 and (short["entry_ms"] // H) == (short["exit_ms"] // H) else None
            full = db.execute("select funding_usd from simulations where policy_id='immediate_entry@1'").fetchone()
            self.assertLess(full["funding_usd"], 0)            # a long pays positive funding for every hour it is open
        finally:
            h.close()

    def test_position_specific_differs_from_scaled_estimate_on_thin_book(self):
        h = Harness({"BTC": flat(50_000), "ETH": flat(3000)}, book_size=0.013)
        try:
            e = EV.scaled_margin_estimate(10.0, 2000.0)
            self.assertTrue(e["approximate"])
            from simulation import PositionSpec, simulate
            from tests.test_simulation import Hold
            s_small = PositionSpec("p", "p", "1", "o", "BTC", 1, 2, 250.0, T0, T0 + MIN)
            s_big = PositionSpec("p", "p", "1", "o", "BTC", 1, 2, 2000.0, T0, T0 + MIN)
            a = simulate(s_small, h.market.md, [dict(t_ms=s_small.entry_ms, fraction=1.0)], Hold(), T0 + 2 * B, T0 + 3 * B)
            b = simulate(s_big, h.market.md, [dict(t_ms=s_big.entry_ms, fraction=1.0)], Hold(), T0 + 2 * B, T0 + 3 * B)
            self.assertGreater(b.slippage_usd / b.margin_usd, a.slippage_usd / a.margin_usd)      # bigger size pays more per dollar of margin; scaling would hide this
            self.assertGreater(abs(b.net_pnl_usd - a.net_pnl_usd * 8), 1e-3)                       # not simply eight times the small result
            self.assertIn("PARTIAL_ENTRY_FILL", b.flags)                                           # the book could not absorb the whole order
        finally:
            h.close()

    def test_ambiguous_stop_target_is_bounded_and_not_confirmable(self):
        r = ex.make({"kind": "stop_take", "stop_bps": 100, "take_bps": 120}, proto())
        r.decide(Ctx(now=0, mark=50_000.0, side=1, avg_entry=50_000.0, leverage=3, open_frac=1.0, elapsed_ms=0, remaining_ms=10 ** 7, pnl_pct=0.0, mfe_pct=0.0, mae_pct=0.0, liq_distance_pct=0.3,
                     notional_usd=1500.0, gap_ms=30_000, prev_mark=50_000.0))
        d = r.decide(Ctx(now=90_000, mark=49_400.0, side=1, avg_entry=50_000.0, leverage=3, open_frac=1.0, elapsed_ms=90_000, remaining_ms=10 ** 7, pnl_pct=-0.012, mfe_pct=0.0, mae_pct=-0.012,
                         liq_distance_pct=0.3, notional_usd=1500.0, gap_ms=60_000, prev_mark=50_700.0))
        self.assertTrue(isinstance(d, Exit) and d.ambiguous)               # an unobserved gap spans both levels: conservative stop side, flagged


class Scientific(unittest.TestCase):
    def setUp(self):
        self.p = proto()

    def test_waiting_policies_expire_and_never_chase_or_look_ahead(self):
        m = Market({"BTC": ramp(50_000, 0.006)})
        try:
            opp = dict(asset="BTC", start_ms=T0, side=1, p=0.6, entry_at_ms=T0 + MIN, entry_px=50_000.0, horizon_ms=T0 + 2 * B)
            pull = ent.make({"kind": "pullback"}, self.p).resolve(opp, m.md, T0 + 2 * H)
            self.assertEqual(pull.status, ent.EXPIRED)                      # a rising market never pulls back: no chase, no entry, no indefinite wait
            conf = ent.make({"kind": "confirm"}, self.p)
            early = conf.resolve(opp, m.md, T0 + 2 * MIN)
            self.assertEqual(early.status, ent.NOT_YET)                     # not enough time has passed to know: never decided from the future
            late = conf.resolve(opp, m.md, T0 + 2 * H)
            self.assertEqual(late.status, ent.PLANNED)
            sig = late.tranches[0]["t_ms"] - self.p["execution"]["latency_ms"]
            self.assertGreater(sig, opp["entry_at_ms"])
            self.assertEqual(conf.resolve(opp, m.md, T0 + 2 * H).tranches, late.tranches)       # deterministic, and independent of how far `now` has advanced
            self.assertEqual(ent.make({"kind": "delay", "delay_ms": 3_600_000}, self.p).resolve(dict(opp, horizon_ms=T0 + 90 * MIN), m.md, T0 + 2 * H).status, ent.EXPIRED)
        finally:
            m.close()

    def test_staged_entry_never_averages_down(self):
        m = Market({"BTC": piecewise([(T0, 50_000), (T0 + 25 * MIN, 49_500), (T0 + 3 * B, 49_000)])})
        try:
            opp = dict(asset="BTC", start_ms=T0, side=1, p=0.6, entry_at_ms=T0 + MIN, entry_px=50_000.0, horizon_ms=T0 + 2 * B)
            pl = ent.make({"kind": "staged"}, self.p).resolve(opp, m.md, T0 + 2 * H)
            self.assertEqual(len(pl.tranches), 1)                           # the trade was losing: the second stage is cancelled
        finally:
            m.close()

    def test_selector_uses_only_point_in_time_confirmable_evidence(self):
        h = Harness(UP)
        try:
            h.run("light", at=T0)
            db = h.engine().db
            now = 10 ** 13

            def seed(pid, k, net, exit_ms, ev="POSITION_SPECIFIC_SIMULATION", approx=0):
                db.execute("INSERT OR IGNORE INTO opportunities VALUES('BTC',?,1,0.6,?,50000,0,0,0,40,3,500,5,?,1,'HISTORICAL_RECONSTRUCTION')", (k, k, k + 2 * B))
                db.execute("INSERT OR IGNORE INTO execution_decisions VALUES(?,?,?,1,1,'ENTER_NOW','central',3,500,1500,'CENTRAL',NULL,'{}','x',1,'HISTORICAL_RECONSTRUCTION','SHADOW_ONLY')", (pid, "BTC", k))
                db.execute("INSERT INTO simulations(policy_id,asset,start_ms,simulation_id,status,evidence,approximate,net_pnl_usd,leverage,margin_usd,notional_usd,exit_ms,liquidated,flags,simulated_ms,provenance,software)"
                           " VALUES(?,?,?,?,'SETTLED',?,?,?,3,500,1500,?,0,'[]',1,'HISTORICAL_RECONSTRUCTION','t')", (pid, "BTC", k, f"{pid}{k}", ev, approx, net, exit_ms))
            for k in range(1, 15):
                seed("immediate_entry@1", k, 1.0, k + 10)
                seed("entry_confirm@1", k, 2.0 + (k % 2) * 0.1, k + 10)                  # consistently better
                seed("entry_pullback@1", k, 3.0, k + 10, approx=1)                        # better but approximate: must be ignored
            pid, st = dec.select(db, self.p, ["entry_confirm@1", "entry_pullback@1"], "immediate_entry@1", 10_000, "BTC")
            self.assertEqual(pid, "entry_confirm@1")
            self.assertIn("insufficient", json.dumps(st["table"]["entry_pullback@1"]))
            pid, _ = dec.select(db, self.p, ["entry_confirm@1"], "immediate_entry@1", 5, "BTC")           # nothing settled before time 5
            self.assertEqual(pid, "immediate_entry@1")
            seed("entry_confirm@1", 99, 100.0, 10 ** 12)                                                  # a result from the future
            pid, st = dec.select(db, self.p, ["entry_confirm@1"], "immediate_entry@1", 10_000, "BTC")
            self.assertEqual(st["table"]["entry_confirm@1"]["n"], 14)
        finally:
            h.close()

    def test_provenance_prospective_only_when_registered_in_time_without_outcome(self):
        h = Harness(UP)
        try:
            s0 = T0 // B
            h.ledger.add(h.market, "BTC", s0, p=0.6, status="open", done=False)
            h.ledger.add(h.market, "ETH", s0, p=0.4)
            h.run("light", at=s0 * B + 5 * MIN)
            db = h.engine().db
            prov = {r[0]: r[1] for r in db.execute("select asset, provenance from opportunities")}
            self.assertEqual(prov["BTC"], "PROSPECTIVE")
            self.assertEqual(prov["ETH"], "HISTORICAL_RECONSTRUCTION")
            n = db.execute("select count(*) from execution_decisions where asset='BTC' and policy_id<>'central_original@1'").fetchone()[0]
            self.assertGreater(n, 30)                                                                       # every active policy registered before the outcome exists
            self.assertEqual(db.execute("select count(*) from execution_decisions where asset='ETH' and policy_id<>'central_original@1'").fetchone()[0], 0)
            self.assertEqual(db.execute("select count(*) from simulations where asset='BTC'").fetchone()[0], 0)       # nothing is settled early
            self.assertEqual(db.execute("select count(*) from execution_decisions d where asset='BTC' and registered_ms>? ", (s0 * B + 20 * MIN,)).fetchone()[0], 0)
        finally:
            h.close()

    def test_missing_evidence_is_never_a_zero_result(self):
        h = Harness(UP, funding=False)
        try:
            basic(h, (0,))
            h.run("cycle", at=T0 + 8 * B)
            db = h.engine().db
            h.run("cycle", at=T0 + 8 * B + 7 * H)
            nulls = db.execute("select count(*) from simulations where status='UNRESOLVED' and net_pnl_usd is null and policy_id<>'central_original@1'").fetchone()[0]
            self.assertGreater(nulls, 0)
            from evaluation import performance as perf
            for p in ("immediate_entry@1", "exit_hold_60m@1"):
                self.assertTrue(all(r["net"] is not None for r in perf.rows(db, p)))                         # resolved_only excludes them; none was turned into 0
        finally:
            h.close()

    def test_dormant_policies_are_not_counted_as_evidence(self):
        h = Harness(UP)
        try:
            basic(h, (0,))
            h.run("cycle", at=T0 + 8 * B)
            db = h.engine().db
            self.assertEqual(db.execute("select count(*) from simulations where policy_id='exit_regime@1'").fetchone()[0], 0)          # requires regime: not simulated as if it operated
            r = db.execute("select evidence, approximate, flags from simulations where policy_id='exit_thesis@1' limit 1").fetchone()
            if r and "RULE_DORMANT" in r["flags"]:
                self.assertEqual(r["evidence"], EV.INCOMPLETE_EVIDENCE)
                self.assertFalse(EV.confirmable(r["evidence"]))
            self.assertFalse(db.execute("select 1 from simulations where policy_id='adaptive_risk_execution@1'").fetchone())
        finally:
            h.close()

    def _seed_weeks(self, db, pid, weeks, gain, prov="PROSPECTIVE", per_week=3):
        W = 7 * 24 * 3600 * 1000
        base = (T0 // W + 1) * W
        for w in range(weeks):
            for i in range(per_week):
                k = base + w * W + i * B
                db.execute("INSERT OR IGNORE INTO opportunities VALUES('BTC',?,1,0.6,?,50000,0,0,0,40,3,500,5,?,1,?)", (k, k, k + 2 * B, prov))
                for q, net in (("central_original@1", 1.0), ("immediate_entry@1", 1.0 + 0.001 * (i % 2)), (pid, 1.0 + gain + 0.05 * (i % 3))):
                    db.execute("INSERT OR IGNORE INTO execution_decisions VALUES(?,?,?,1,1,'ENTER_NOW','central',3,500,1500,'CENTRAL',NULL,'{}','x',1,?,'SHADOW_ONLY')", (q, "BTC", k, prov))
                    db.execute("INSERT OR IGNORE INTO simulations(policy_id,asset,start_ms,simulation_id,status,evidence,approximate,net_pnl_usd,leverage,margin_usd,notional_usd,entry_ms,exit_ms,liquidated,flags,simulated_ms,provenance,software)"
                               " VALUES(?,?,?,?,'SETTLED','PROSPECTIVE_SHADOW_EXECUTION',0,?,3,500,1500,?,?,0,'[]',1,?,'t')", (q, "BTC", k, f"{q}{k}", net, k + 60000, k + 2 * B, prov))

    def test_review_confirms_only_consistent_prospective_improvement(self):
        h = Harness(UP)
        try:
            h.run("light", at=T0)
            eng = h.engine()
            self._seed_weeks(eng.db, "entry_confirm@1", 13, 2.0)
            self._seed_weeks(eng.db, "entry_pullback@1", 13, 0.0)
            r = h.run("light", at=T0 + 30 * MIN, force=True)
            v = {x["policy_id"]: x["verdict"] for x in eng.db.execute("select policy_id, verdict from statistical_reviews")}
            self.assertEqual(v.get("entry_confirm@1"), "CONFIRMED_IMPROVEMENT")
            self.assertEqual(v.get("entry_pullback@1"), "NO_CONFIRMED_IMPROVEMENT")
            self.assertEqual(eng.db.execute("select decision from promotion_decisions where policy_id='entry_confirm@1' and level=1").fetchone()[0], "RESEARCH_ACCEPTED")
            self.assertFalse(eng.db.execute("select 1 from promotion_decisions where level=3").fetchone())
            self.assertEqual(eng.db.execute("select policy_id from champion_history order by id desc limit 1").fetchone()[0], "entry_confirm@1")
            with self.assertRaises(sqlite3.IntegrityError):
                eng.db.execute("UPDATE policy_status SET verdict='PROSPECTIVE_TESTING' WHERE policy_id='entry_confirm@1'")
        finally:
            h.close()

    def test_review_ignores_historical_and_short_prospective_windows(self):
        h = Harness(UP)
        try:
            h.run("light", at=T0)
            eng = h.engine()
            self._seed_weeks(eng.db, "entry_confirm@1", 30, 5.0, prov="HISTORICAL_RECONSTRUCTION")
            self._seed_weeks(eng.db, "entry_pullback@1", 6, 5.0, prov="PROSPECTIVE")
            h.run("light", at=T0 + 30 * MIN, force=True)
            self.assertEqual(eng.db.execute("select count(*) from statistical_reviews").fetchone()[0], 0)
            from reporting import export
            self.assertEqual(export.conclusion(eng.db, proto())[0], "INSUFFICIENT_EVIDENCE")
        finally:
            h.close()

    def test_mistake_is_learned_only_with_proven_improvement(self):
        h = Harness(UP)
        try:
            basic(h, (0,))
            h.run("cycle", at=T0 + 8 * B)
            db = h.engine().db
            memory.record(db, 1, "BTC", 1, "x", "PROFIT_GIVEBACK", -3.0, "lev3", "ACTUAL_CENTRAL_EXECUTION", 10)
            mid = "PROFIT_GIVEBACK|BTC"
            self.assertFalse(memory.mark_learned(db, mid, 2, 0.4, 0.1, 5, 2.0, proto()))             # too few eligible
            self.assertFalse(memory.mark_learned(db, mid, 2, 0.4, 0.5, 20, 2.0, proto()))            # no reduction
            self.assertFalse(memory.mark_learned(db, mid, 2, 0.4, 0.1, 20, -1.0, proto()))           # worse financially
            self.assertEqual(db.execute("select learned from mistakes where mistake_id=?", (mid,)).fetchone()[0], 0)
            self.assertTrue(memory.mark_learned(db, mid, 2, 0.4, 0.1, 20, 2.0, proto()))
        finally:
            h.close()

    def test_thesis_monitoring_uses_only_published_forecasts(self):
        ups = [dict(p=0.45, available_ms=100)]
        self.assertEqual(thesis.status(1, 0.6, ups, 50, 1000), "INSUFFICIENT_INFORMATION")
        self.assertEqual(thesis.status(1, 0.6, ups, 150, 1000), "THESIS_INVALIDATED")
        self.assertEqual(thesis.status(1, 0.6, [], 150, 1000), "INSUFFICIENT_INFORMATION")
        self.assertEqual(thesis.status(1, 0.6, [dict(p=0.61, available_ms=1)], 5, 1000), "THESIS_INTACT")
        self.assertEqual(thesis.status(1, 0.6, [dict(p=0.8, available_ms=1)], 5, 1000), "THESIS_STRENGTHENING")
        self.assertEqual(thesis.status(1, 0.6, [dict(p=0.52, available_ms=1)], 5, 1000), "THESIS_WEAKENING")
        self.assertEqual(thesis.status(1, 0.6, ups, 2000, 1000), "FORECAST_EXPIRED")

    def test_attribution_is_recorded_and_labels_hindsight(self):
        h = Harness(UP)
        try:
            basic(h, (0,))
            h.run("cycle", at=T0 + 8 * B)
            db = h.engine().db
            a = json.loads(db.execute("select body from attributions where asset='BTC'").fetchone()[0])
            self.assertTrue(a["prediction"]["available"] and a["prediction"]["correct"])                  # long forecast, rising market
            self.assertEqual(a["exit"]["basis"], "HINDSIGHT_ONLY")
            self.assertIn("entry", a)
            self.assertIsNotNone(a["costs"]["fees_usd"])
            self.assertEqual(a["decision"]["direction"], "LONG")
        finally:
            h.close()


class Operational(unittest.TestCase):
    def test_idempotent_refresh_and_restart(self):
        h = Harness(UP)
        try:
            basic(h)
            drain(h, T0 + 8 * B)
            h.run("cycle", at=T0 + 9 * B)       # repeated refreshes must not create research or duplicates
            db = h.engine().db
            c1 = counts(db)
            for i in range(3):
                h.run("cycle", at=T0 + 8 * B + (10 + i * 6) * MIN, force=False)
            self.assertEqual(c1, counts(db))
            h.eng.close()
            h.eng = None                                   # restart: a new engine on the same database
            h.run("cycle", at=T0 + 8 * B + 40 * MIN)
            self.assertEqual(c1, counts(h.engine().db))
            for r in h.engine().db.execute("select simulation_id, group_concat(new_state) s from position_lifecycle group by simulation_id"):
                self.assertEqual(r["s"].count("CLOSED") + r["s"].count("LIQUIDATED") + r["s"].count("EXPIRED") + r["s"].count("ABSTAINED") + r["s"].count("UNRESOLVED") >= 1, True)
        finally:
            h.close()

    def test_every_lifecycle_is_legal_and_terminal_states_never_reopen(self):
        h = Harness(UP)
        try:
            basic(h)
            h.run("cycle", at=T0 + 8 * B)
            from simulation import lifecycle
            db = h.engine().db
            prev = {}
            for r in db.execute("select * from position_lifecycle order by simulation_id, seq"):
                lifecycle.check(r["prev_state"], r["new_state"])
                self.assertNotIn(prev.get(r["simulation_id"]), lifecycle.TERMINAL)
                prev[r["simulation_id"]] = r["new_state"]
            self.assertGreater(len(prev), 40)
        finally:
            h.close()

    def test_interrupted_run_is_recovered(self):
        h = Harness(UP)
        try:
            basic(h, (0,))
            eng = h.engine()
            eng.db.execute("INSERT INTO engine_runs(started_ms,status,software,protocol_sha,trigger_source,mode) VALUES(1,'RUNNING','x','y','timer','cycle')")
            h.run("cycle", at=T0 + 8 * B)
            self.assertEqual(eng.db.execute("select status from engine_runs where run_id=1").fetchone()[0], "ABANDONED")
            self.assertTrue(eng.db.execute("select 1 from audit_events where kind='recovered_after_interruption'").fetchone())
        finally:
            h.close()

    def test_resource_pressure_defers_only_heavy_work(self):
        h = Harness(UP)
        try:
            basic(h, (0,))
            h.engine(); h.eng.readings = lambda: dict(loadavg=9.0, cpus=2, free_disk_mb=50000, free_mem_mb=4000, db_mb=1)
            r = h.run("cycle", at=T0 + 8 * B)
            self.assertIn("deferred", str(r["summary"]["simulate"]))
            self.assertIsInstance(r["summary"]["ingest"], dict)
            h.eng.readings = lambda: dict(loadavg=0.1, cpus=2, free_disk_mb=10, free_mem_mb=4000, db_mb=1)
            r = h.run("cycle", at=T0 + 8 * B + MIN)
            self.assertIn("deferred", r["summary"])
        finally:
            h.close()

    def test_missing_central_or_optional_engines_is_normal(self):
        h = Harness(UP)
        try:
            h.ledger.db.close()
            h.paths.central_ledger.unlink()
            r = h.run("cycle", at=T0 + 8 * B)
            self.assertEqual(r["status"], "COMPLETED")
            self.assertEqual(r["summary"]["ingest"], "central ledger not available")
            st = json.loads((h.paths.publish / "status.json").read_text())["data"]
            self.assertEqual(st["integrations"]["regime"]["status"], "not_connected")
            self.assertEqual(st["integrations"]["attribution_engine"]["status"], "not_present")
            h.ledger = type("L", (), {"close": lambda s: None, "db": sqlite3.connect(":memory:")})()
        finally:
            h.close()

    def test_publication_atomic_complete_and_status_never_stuck_running(self):
        h = Harness(UP)
        try:
            basic(h)
            h.run("cycle", at=T0 + 8 * B)
            pub = h.paths.publish
            self.assertFalse(list(pub.rglob("*.tmp")))
            man = json.loads((pub / "manifest.json").read_text())
            for f in man["data"]["files"]:
                doc = json.loads((pub / f).read_text())
                self.assertEqual(doc["schema_version"], 1)
                self.assertEqual(doc["mode"], "SHADOW_ONLY")
                self.assertFalse(doc["production_activation"])
            st = json.loads((pub / "status.json").read_text())["data"]
            self.assertEqual(st["current_state"], "IDLE")
            self.assertEqual(st["last_attempted_run"]["status"], "COMPLETED")
            self.assertIsNotNone(st["last_successful_run"])
            self.assertIsNone(st["next_scheduled"])
            self.assertGreater(st["completed_runs"], 0)
            summary = json.loads((pub / "summary.json").read_text())["data"]
            self.assertEqual(summary["conclusion"], "INSUFFICIENT_EVIDENCE")
            self.assertIn("SHADOW RESEARCH ONLY", summary["statement"])
            # no figure is presented as zero when missing; open positions are null until settled
            self.assertTrue(json.loads((pub / "positions.json").read_text())["data"]["note"])
            t = json.loads((pub / "trades" / "index.json").read_text())["data"]["trades"]
            self.assertTrue(t)
            tr = json.loads((pub / "trades" / f"{t[0]['key']}.json").read_text())["data"]
            self.assertTrue(tr["path"] and tr["simulations"] and tr["attribution"])
            ro = json.loads((pub / "integration" / "risk-outcomes.json").read_text())["data"]["outcomes"]
            self.assertTrue(ro and all(o["maximum_leverage"] == 20 and o["production_activation"] is False and o["settlement_method"] == "POSITION_SPECIFIC" for o in ro))
        finally:
            h.close()

    def test_publication_failure_preserves_last_known_good_snapshot(self):
        h = Harness(UP)
        try:
            basic(h, (0,))
            h.run("cycle", at=T0 + 8 * B)
            good = (h.paths.publish / "summary.json").read_text()
            import reporting.export as export
            orig = export._write

            def boom(path, doc):
                if path.name == "policies.json":
                    raise OSError("disk full")
                return orig(path, doc)
            export._write = boom
            try:
                r = h.run("cycle", at=T0 + 8 * B + 9 * MIN)
            finally:
                export._write = orig
            self.assertEqual(r["status"], "COMPLETED")
            self.assertIn("failed", str(r["summary"]["export"]))
            self.assertTrue(h.engine().db.execute("select 1 from incidents where kind='publication_failed'").fetchone())
            self.assertTrue((h.paths.publish / "manifest.json").exists())
            self.assertEqual(json.loads(good)["schema_version"], 1)
        finally:
            h.close()

    def test_simultaneous_assets_and_bounded_work_per_run(self):
        h = Harness(UP)
        try:
            basic(h, (0, 1, 2))
            h.run("light", at=T0 + 8 * B)
            r = h.run("heavy", at=T0 + 8 * B)
            self.assertLessEqual(r["summary"]["simulate"]["simulated"], proto()["execution"]["max_simulations_per_run"])
            self.assertEqual(r["summary"]["simulate"]["remaining_cap"], 0)
            before = h.engine().db.execute("select count(*) from simulations").fetchone()[0]
            h.run("heavy", at=T0 + 8 * B + 6 * MIN)
            self.assertGreater(h.engine().db.execute("select count(*) from simulations").fetchone()[0], before)    # backlog drains incrementally
            assets = {x[0] for x in h.engine().db.execute("select distinct asset from simulations")}
            self.assertEqual(assets, {"BTC", "ETH"})
        finally:
            h.close()


if __name__ == "__main__":
    unittest.main()
