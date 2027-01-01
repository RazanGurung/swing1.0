"""Test scaffolding. Databases are created with the REAL schemas of Fusion and of the leverage engine (loaded under unique module names, so their identical module names never clash with
this engine's), then filled with controlled synthetic decisions. Nothing here touches a real home directory."""
import importlib.util
import json
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
UBUNTU = LAB.parent
sys.path.insert(0, str(LAB))
import engine as E  # noqa: E402
from configuration import B, canonical  # noqa: E402

H = 3_600_000
SLOT = 400
GRACE = 600_000


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


FD = _load("fusion_database_schema", UBUNTU / "fusion-lab" / "database.py")
LD = _load("leverage_database_schema", UBUNTU / "leverage-lab" / "database.py")


def target(slot):
    return (slot + 2) * B


def decided(slot, minutes=15):
    return B * (slot + 1) + minutes * 60_000


def matured(slot):
    return target(slot) + 2 * B + GRACE


PRIMARY_PARAMS = dict(min_edge=0.02, shrink_k=1.0, disagreement_penalty=1.0, risk_aversion=0.9, liq_penalty=1.0, hurdle_usd=0.5, risk_budget_frac=0.01, stop_sigma=2.0, portfolio_risk_frac=0.03)


def stages_for(reason=None, p_adj=0.52, ev_unit=-0.0004, cost=0.0016, funding_known=True, conflict=False, uncertainty=0.3, veto=False, market_ok=True, reach_ev=True):
    """A 22-stage record shaped like Fusion's. Only the stages the pipeline would have reached carry data."""
    names = ("DECISION_IDENTITY", "CAUSALITY_AND_ELIGIBILITY", "CENTRAL_CONTEXT", "MODEL_FORECASTS", "REHABILITATION_ELIGIBILITY", "REGIME_CONTEXT", "CORRELATION_ADJUSTMENT", "WEIGHTING", "FORECAST_FUSION",
             "DISAGREEMENT_AND_UNCERTAINTY", "KNOWLEDGE_CHECK", "MARKET_EVIDENCE", "EXPECTED_VALUE", "NO_TRADE_ASSESSMENT", "RISK_ENGINE_CONTEXT", "CAPITAL_AND_DRAWDOWN", "PORTFOLIO_EXPOSURE",
             "LEVERAGE_ALTERNATIVES", "LEVERAGE_SELECTION", "ENTRY_PLAN", "EXIT_POLICY_AND_THESIS", "FINAL_RECORD")
    rows = []
    for i, n in enumerate(names):
        st = dict(n=i + 1, stage=n, status="OK", summary=n)
        if n == "DISAGREEMENT_AND_UNCERTAINTY":
            st["data"] = dict(weighted_sd=0.05, family_gap=0.2 if conflict else 0.01, family_conflict=conflict, fallbacks=[])
        if n == "KNOWLEDGE_CHECK":
            st["status"] = "VETO" if veto else "OK"
            st["data"] = dict(tests=["rule-x"] if veto else [])
        if n == "MARKET_EVIDENCE":
            st["status"] = "OK" if market_ok else "UNRESOLVED"
        if n == "EXPECTED_VALUE":
            if reach_ev and market_ok and not veto:
                st["data"] = dict(p_adjusted=p_adj, edge_win=2 * abs(p_adj - 0.5), sigma_8h=0.02, cost=cost, spread=0.0003, funding_known=funding_known, ev_unit=ev_unit)
            else:
                st["status"] = "NOT_REACHED"
        if n == "FINAL_RECORD":
            st["data"] = dict(hash="h")
        rows.append(st)
    return rows


class World:
    """A synthetic Ubuntu home: Fusion, leverage engine and Central databases with the real schemas."""

    def __init__(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="de-test-"))
        self.home = self.tmp / "home"
        self.root = self.home / "decision-evaluation"
        for d in ("fusion-lab/state", "leverage-lab/state", "central-lab/state"):
            (self.home / d).mkdir(parents=True, exist_ok=True)
        self.fusion = self.home / "fusion-lab/state/fusion.db"
        self.leverage = self.home / "leverage-lab/state/leverage.db"
        self.central = self.home / "central-lab/state/ledger.db"
        f = FD.open_db(self.fusion)
        FD.migrate(f, 1)
        for pid, kind, pol in (("fusion-primary", "PRIMARY", "primary@1"), ("fusion-frozen-baseline", "FROZEN", "frozen_baseline@1"), ("fusion-ablation-fixed1x", "ABLATION", "fixed_1x@1")):
            f.execute("INSERT OR IGNORE INTO fusion_policies VALUES(?,?,?,?,?,?)", (pol, canonical(PRIMARY_PARAMS), pol + "-h", None, 1, None))
            f.execute("INSERT INTO fusion_portfolios VALUES(?,?,?,?,?,?)", (pid, kind, pol, 1, 10000.0, None))
        self.f = f
        l = LD.open_db(self.leverage)
        LD.migrate(l, 1)
        self.l = l
        c = sqlite3.connect(str(self.central))
        c.execute("create table decisions(c text,i integer,at integer,body text,y integer,scored integer)")
        c.execute("create table orders(model text,coin text,start integer,status text,pnl real,entry text)")
        c.commit()
        self.c = c
        self._n = 0

    def cleanup(self):
        for db in (self.f, self.l, self.c):
            try:
                db.close()
            except Exception:
                pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---- Fusion ----------------------------------------------------------------------------------------------------------------------
    def fusion_decision(self, asset, slot, action="NO_TRADE", reason="EDGE_DOES_NOT_COVER_COSTS", p=0.52, portfolio="fusion-primary", provenance="PROSPECTIVE_SHADOW", leverage=None, margin=None,
                        uncertainty=0.3, regime="trend_normal", stages=None, side=None, p_none=False, policy=None, **stage_kw):
        did = f"D-{portfolio}-{asset}-{slot}"
        policy = policy or {"fusion-primary": "primary@1", "fusion-frozen-baseline": "frozen_baseline@1"}.get(portfolio, "fixed_1x@1")
        if action == "TRADE":
            leverage = leverage or 3
            margin = margin or 500.0
            side = side or (1 if p > 0.5 else -1)
            reason = None
        else:
            leverage, margin = 0, None
        p_fused = None if p_none else p
        st = stages if stages is not None else stages_for(reason, p_adj=stage_kw.pop("p_adj", p), uncertainty=uncertainty, **stage_kw)
        self.f.execute("""INSERT INTO fusion_decisions(decision_id,portfolio_id,policy_id,asset,slot,target_ms,decided_ms,registered_ms,provenance,action,side,leverage,margin_usd,risk_budget_usd,p_fused,
                          uncertainty,ev_usd,score_usd,regime,regime_fallback,central_p,central_decision,central_leverage,no_trade_reason,stages,body)
                          VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (did, portfolio, policy, asset, slot, target(slot), decided(slot), decided(slot) + 60_000, provenance, action, side, leverage, margin, 100.0 if action == "TRADE" else None,
                        p_fused, uncertainty, None, None, regime, None, None, None, None, reason, canonical(st), canonical(dict(plan=dict(entry={}, exit={})))))
        return did

    def fusion_position(self, did, net, status="SETTLED", mae=-5.0, mfe=10.0, liquidated=0, funding=-0.2, evidence="PROSPECTIVE_SIMULATION", attribution=None):
        d = self.f.execute("SELECT * FROM fusion_decisions WHERE decision_id=?", (did,)).fetchone()
        pid = "POS-" + did
        self.f.execute("INSERT INTO fusion_positions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (pid, did, d["portfolio_id"], d["asset"], d["side"], d["leverage"], d["margin_usd"], d["risk_budget_usd"], d["target_ms"],
                                                                                                    d["target_ms"] + 2 * B, "central", "{}", "{}", "{}", d["target_ms"]))
        if status is not None:
            self.f.execute("INSERT INTO fusion_position_results VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (pid, status, net, net, 0.3, funding, 0.1, 100.0, 101.0, d["target_ms"], d["target_ms"] + B, "central", mfe, mae,
                                                                                                                  liquidated, evidence, "[]", d["target_ms"] + B, "{}"))
        if attribution:
            self.f.execute("INSERT INTO fusion_attributions VALUES(?,?,?)", (pid, d["target_ms"] + B, canonical(attribution)))
        return pid

    # ---- leverage engine ---------------------------------------------------------------------------------------------------------------
    def leverage_opportunity(self, asset, slot, side=1, nets=None, provenance="PROSPECTIVE_SHADOW", evidence="CONFIRMED_SIMULATION", settle=True, opposite_nets=None, margins=(500.0,)):
        """nets: {leverage: net_pnl} for the ORIGINAL side at margin 500 (None = registered but not yet settled). opposite_nets: {leverage: net} for the opposite side at margin 250."""
        oid = f"O-{asset}{slot:08d}".ljust(26, "0")[:26]
        self.l.execute("""INSERT INTO leverage_opportunities VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (oid, asset, slot, target(slot), decided(slot), decided(slot) + 120_000, provenance, side, "NO_TRADE", 0, None,
                                                                                                          "{}", "leverage-protocol-v1", "{}", "{}", 2 * B))
        nets = nets if nets is not None else {1: 2.0, 3: 6.0}
        k = 0
        for relation, sd, margin, table in (("ORIGINAL", side, 500.0, nets), ("OPPOSITE", -side, 250.0, opposite_nets or {})):
            for lev, net in table.items():
                sid = f"S-{oid}-{relation[:3]}{lev}"
                k += 1
                self.l.execute("INSERT INTO leverage_scenario_specs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (sid, oid, sd, relation, lev, margin, margin * lev, '["GRID"]', "A", None, 1, None, decided(slot), "{}"))
                if net is None or not settle:
                    self.l.execute("INSERT INTO leverage_settlement_queue(scenario_id,due_ms,state) VALUES(?,?,?)", (sid, matured(slot), "PENDING"))
                else:
                    ev = evidence if not isinstance(net, tuple) else net[1]
                    n = net if not isinstance(net, tuple) else net[0]
                    self.l.execute("INSERT INTO leverage_scenario_results VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (sid, "SETTLED", ev, n, n, 0.3, 0.0, 0.1, 100.0, 101.0, target(slot), target(slot) + B,
                                                                                                                      "central", abs(n) + 1, -abs(min(n, 0)) - 1, 0, "[]", matured(slot), 1, None))
        return oid

    # ---- Central ---------------------------------------------------------------------------------------------------------------------
    def central_decision(self, asset, slot, decision="weak consensus", p=0.51, y=1, order=None):
        self.c.execute("insert into decisions values(?,?,?,?,?,?)", (asset, slot, decided(slot), json.dumps(dict(p=p, decision=decision)), y, 1))
        if order:
            self.c.execute("insert into orders values('Central',?,?,?,?,?)", (asset, target(slot), order.get("status", "closed"), order.get("pnl"), json.dumps(dict(leverage=order.get("leverage", 2), margin=order.get("margin", 500)))))
        self.c.commit()


class Base(unittest.TestCase):
    def setUp(self):
        self.w = World()

    def tearDown(self):
        self.w.cleanup()

    def engine(self, now):
        return E.Engine(self.w.root, self.w.home, clock=lambda: now)

    def tick(self, now, mode="evaluate"):
        e = self.engine(now)
        out = e.tick(mode)
        e.db.close()
        return out

    def eng_after(self, slot, extra=0):
        return self.engine(matured(slot) + extra)

    def eval_of(self, eng, did, portfolio="fusion-primary", engine="FUSION"):
        rid = __import__("registry").review_id(engine, portfolio, did)
        e = eng.db.execute("SELECT * FROM decision_evaluations WHERE review_id=? ORDER BY rev DESC LIMIT 1", (rid,)).fetchone()
        s = eng.db.execute("SELECT * FROM review_status WHERE review_id=?", (rid,)).fetchone()
        return e, s
