"""Learning examples and the isolated, event-sourced virtual portfolios ($10,000 each, no replenishment, margin reserved, never double spent).

A portfolio never trades: it books the already settled outcome of the scenario its policy would have chosen, in chronological order, with capital accounting. Every decision is made
with only the examples whose outcomes were fully determined before the decision time, and every decision (including NO_TRADE) is recorded immutably.
Head-of-line rule: opportunities are processed in decision order; one whose outcomes are still being settled holds back later ones (the backlog is reported, not hidden)."""
import json

import database as D
import learn as LN
import scenarios as SC
from configuration import B, canonical, digest

REF_DEFAULT = 10_000.0


def register_policy(eng, policy_id, params, parent=None, reason=None, expected=None, validation=None, promo=None, rollback=None):
    h = digest(dict(id=policy_id, params=params), 40)
    if not eng.db.execute("SELECT 1 FROM leverage_policy_versions WHERE policy_id=?", (policy_id,)).fetchone():
        eng.db.execute("INSERT INTO leverage_policy_versions VALUES(?,?,?,?,?,?,?,?,?,?)", (policy_id, canonical(params), h, parent, eng.now, reason, expected, validation, promo, rollback))
    return policy_id


def add_portfolio(eng, pid, kind, policy_id, spec, note=None):
    if not eng.db.execute("SELECT 1 FROM leverage_portfolios WHERE portfolio_id=?", (pid,)).fetchone():
        eng.db.execute("INSERT INTO leverage_portfolios VALUES(?,?,?,?,?,?,?)", (pid, kind, policy_id, canonical(spec), eng.now, eng.proto["account"]["initial_equity_usd"], note))


def ensure(eng):
    pr, pf = eng.proto["policies"], eng.proto["portfolios"]
    base = pf["fixed_margin_usd"]
    with D.tx(eng.db):
        for name, params in pr.items():
            register_policy(eng, name, params, reason="initial protocol policy")
        register_policy(eng, "frozen_champion@1", pr["joint@1"], parent="joint@1", reason="the original joint policy, frozen forever as the benchmark for autonomous improvement")
        register_policy(eng, "adaptive_champion@1", pr["joint@1"], parent="joint@1", reason="starts identical to the frozen champion; replaced only through the validated challenger lifecycle")
        for lev in pf["fixed"]:
            pol = register_policy(eng, f"fixed_{lev}x@1", dict(kind="fixed", leverage=lev, margin_usd=base), reason="fixed benchmark")
            add_portfolio(eng, f"lev-fixed-{lev}x", "FIXED", pol, dict(type="fixed", cell=f"G:{lev}:{int(base)}"), f"fixed {lev}x at ${base:g} margin")
        c = pf["conservative"]
        add_portfolio(eng, "lev-conservative", "CONSERVATIVE", register_policy(eng, "conservative@1", dict(kind="fixed", **c), reason="conservative benchmark"),
                      dict(type="fixed", cell=f"G:{c['leverage']}:{int(c['margin_usd'])}"), "1x at the smallest regular margin")
        add_portfolio(eng, "lev-no-trade", "NO_TRADE", register_policy(eng, "no_trade@1", dict(kind="no_trade"), reason="never trades"), dict(type="no_trade"), "benchmark that never trades")
        add_portfolio(eng, "lev-dynamic-leverage", "DYNAMIC_LEVERAGE", "leverage@1", dict(type="policy", policy_id="leverage@1"), "learns leverage at a fixed margin")
        add_portfolio(eng, "lev-dynamic-margin", "DYNAMIC_MARGIN", "margin@1", dict(type="policy", policy_id="margin@1"), "learns margin at a fixed leverage")
        add_portfolio(eng, "lev-joint", "JOINT", "joint@1", dict(type="policy", policy_id="joint@1"), "learns leverage and margin together")
        add_portfolio(eng, "lev-equal-risk", "EQUAL_RISK", "equal_risk@1", dict(type="policy", policy_id="equal_risk@1"), "equal-risk sizing")
        add_portfolio(eng, "lev-frozen-champion", "FROZEN_CHAMPION", "frozen_champion@1", dict(type="policy", policy_id="frozen_champion@1"), "original joint policy, never changed")
        add_portfolio(eng, "lev-adaptive-champion", "ADAPTIVE_CHAMPION", "adaptive_champion@1", dict(type="policy", policy_id="adaptive_champion@1"), "joint policy that may be replaced by a validated challenger")
        if eng.meta("adaptive_policy") is None:
            eng.set_meta("adaptive_policy", "adaptive_champion@1")
        for name, hyp in (("margin_grid", "Margin size interacts with leverage: the dollar margin grid is explored at every leverage"), ("fixed_notional", "Fixed exposure: does the same notional at different leverage/margin splits behave differently?"),
                          ("equal_risk", "Equal risk to a volatility stop: does risk-equalised sizing improve risk-adjusted return?"), ("directional", "Secondary: the opposite direction at a fixed margin, kept separate from the original-direction analysis")):
            db_exp = eng.db.execute("SELECT 1 FROM leverage_experiments WHERE experiment_id=?", (name,)).fetchone()
            if not db_exp:
                eng.db.execute("INSERT INTO leverage_experiments VALUES(?,?,?,?,?)", (name, "EXPLORATION", hyp, canonical(eng.proto["grid"]), eng.now))


def policy_params(eng, policy_id):
    return json.loads(eng.db.execute("SELECT params FROM leverage_policy_versions WHERE policy_id=?", (policy_id,)).fetchone()[0])


def build_examples(eng, now):
    """One learning example per opportunity once every feasible original-direction scenario has left the settlement queue. Append-only; known_ms = the horizon (when the outcome was fully determined)."""
    db, ref = eng.db, eng.proto["account"]["reference_equity_usd"]
    n = 0
    for o in db.execute("""SELECT o.opportunity_id,o.horizon_ms FROM leverage_opportunities o WHERE NOT EXISTS(SELECT 1 FROM leverage_learning_examples e WHERE e.opportunity_id=o.opportunity_id)
                           AND NOT EXISTS(SELECT 1 FROM leverage_settlement_queue q JOIN leverage_scenario_specs s ON s.scenario_id=q.scenario_id WHERE s.opportunity_id=o.opportunity_id AND q.state='PENDING')
                           AND EXISTS(SELECT 1 FROM leverage_scenario_specs s WHERE s.opportunity_id=o.opportunity_id) ORDER BY o.decided_ms""").fetchall():
        cells = {}
        for s in db.execute("""SELECT s.scenario_id,s.leverage,s.margin_usd,s.notional_usd,s.families,s.risk_budget_usd,s.relation,r.evidence,r.net_pnl_usd,r.liquidated FROM leverage_scenario_specs s
                               JOIN leverage_scenario_results r ON r.scenario_id=s.scenario_id WHERE s.opportunity_id=? AND s.relation='ORIGINAL' AND s.feasible=1""", (o["opportunity_id"],)):
            if s["evidence"] not in ("CONFIRMED_SIMULATION", "POSITION_SPECIFIC_ESTIMATE") or s["net_pnl_usd"] is None:
                continue
            sc = dict(relation=s["relation"], leverage=s["leverage"], margin_usd=s["margin_usd"], notional_usd=s["notional_usd"], families=json.loads(s["families"]), risk_budget_usd=s["risk_budget_usd"])
            for k in SC.cell_key(sc):
                cells[k] = [round(s["net_pnl_usd"] / ref, 8), 1 if s["liquidated"] else 0, s["scenario_id"]]
        c = db.execute("SELECT vol_bucket,regime_bucket FROM leverage_context WHERE opportunity_id=?", (o["opportunity_id"],)).fetchone()
        a = db.execute("SELECT asset FROM leverage_opportunities WHERE opportunity_id=?", (o["opportunity_id"],)).fetchone()
        side = db.execute("SELECT side FROM leverage_scenario_specs WHERE opportunity_id=? AND relation='ORIGINAL' LIMIT 1", (o["opportunity_id"],)).fetchone()
        key = dict(asset=a["asset"], side=side["side"] if side else 0, vol=c["vol_bucket"], regime=c["regime_bucket"])
        with D.tx(db):
            db.execute("INSERT OR IGNORE INTO leverage_learning_examples VALUES(?,?,?,?,?)", (o["opportunity_id"], o["horizon_ms"], canonical(key), canonical(cells), 1))
        n += 1
    reconsider(eng, now)
    return n


USABLE_EVIDENCE = ("CONFIRMED_SIMULATION", "POSITION_SPECIFIC_ESTIMATE")


def reconsider(eng, now):
    """An example is finalised once, so an example that was empty (or short of cells) when its settlement queue drained is never rewritten. If a scenario of that opportunity later receives a usable result
    (a late or depth-based settlement), the outcome is APPENDED as a supplement under the time it was settled, for a cell the example does not already hold. One row per scenario: reprocessing is
    idempotent, and an outcome reaching us through two settlement paths contributes once (the second finds its cell already held). Nothing is inferred from an unresolved scenario."""
    db, ref = eng.db, eng.proto["account"]["reference_equity_usd"]
    added = 0
    for o in db.execute("SELECT e.opportunity_id,e.cells base FROM leverage_learning_examples e").fetchall():
        held = set(json.loads(o["base"]))
        for r in db.execute("SELECT scenario_id,known_ms,cells FROM leverage_learning_supplements WHERE opportunity_id=?", (o["opportunity_id"],)):
            held |= set(json.loads(r["cells"]))
        have = {r[0] for r in db.execute("SELECT scenario_id FROM leverage_learning_supplements WHERE opportunity_id=?", (o["opportunity_id"],))}
        for s in db.execute("""SELECT s.scenario_id,s.leverage,s.margin_usd,s.notional_usd,s.families,s.risk_budget_usd,s.relation,r.evidence,r.net_pnl_usd,r.liquidated,r.settled_ms
                               FROM leverage_scenario_specs s JOIN leverage_scenario_results r ON r.scenario_id=s.scenario_id
                               WHERE s.opportunity_id=? AND s.relation='ORIGINAL' AND s.feasible=1 ORDER BY r.settled_ms,s.scenario_id""", (o["opportunity_id"],)):
            if s["scenario_id"] in have or s["evidence"] not in USABLE_EVIDENCE or s["net_pnl_usd"] is None:
                continue
            sc = dict(relation=s["relation"], leverage=s["leverage"], margin_usd=s["margin_usd"], notional_usd=s["notional_usd"], families=json.loads(s["families"]), risk_budget_usd=s["risk_budget_usd"])
            new = {k: [round(s["net_pnl_usd"] / ref, 8), 1 if s["liquidated"] else 0, s["scenario_id"]] for k in SC.cell_key(sc) if k not in held}
            if not new:
                continue
            with D.tx(db):
                db.execute("INSERT OR IGNORE INTO leverage_learning_supplements VALUES(?,?,?,?,?,?)", (s["scenario_id"], o["opportunity_id"], s["settled_ms"], canonical(new), s["evidence"], now))
            held |= set(new)
            added += 1
    return added


def learning_events(db):
    """What the learner may be fed, in availability order: each finalised example that holds at least one usable cell, then each supplement at its own availability time. Never an empty example."""
    ev = []
    for r in db.execute("SELECT * FROM leverage_learning_examples"):
        cells = json.loads(r["cells"])
        if cells:
            ev.append(dict(known=r["known_ms"], oid=r["opportunity_id"], key=json.loads(r["context_key"]), cells=cells, kind="EXAMPLE"))
    keys = {r["opportunity_id"]: json.loads(r["context_key"]) for r in db.execute("SELECT opportunity_id,context_key FROM leverage_learning_examples")}
    for r in db.execute("SELECT * FROM leverage_learning_supplements"):
        ev.append(dict(known=r["known_ms"], oid=r["opportunity_id"], key=keys[r["opportunity_id"]], cells=json.loads(r["cells"]), kind="RECOVERED"))
    ev.sort(key=lambda e: (e["known"], e["oid"]))
    return ev


def effective_cells(db, oid):
    """The usable outcomes of one opportunity: its finalised example plus anything recovered since."""
    r = db.execute("SELECT cells FROM leverage_learning_examples WHERE opportunity_id=?", (oid,)).fetchone()
    out = json.loads(r[0]) if r else {}
    for s in db.execute("SELECT cells FROM leverage_learning_supplements WHERE opportunity_id=? ORDER BY known_ms,scenario_id", (oid,)):
        for k, v in json.loads(s[0]).items():
            out.setdefault(k, v)
    return out


def census(db):
    """Each opportunity is in exactly one category, and every figure counts opportunities, never scenarios. 'empty' is a finalised example with nothing usable even after recovery."""
    c = dict(registered=0, settlement_pending=0, no_scenarios=0, examples_recorded=0, usable=0, empty=0, recovered=0, recovered_supplements=0)
    c["registered"] = db.execute("SELECT count(*) FROM leverage_opportunities").fetchone()[0]
    c["examples_recorded"] = db.execute("SELECT count(*) FROM leverage_learning_examples").fetchone()[0]
    c["recovered_supplements"] = db.execute("SELECT count(*) FROM leverage_learning_supplements").fetchone()[0]
    for r in db.execute("SELECT e.opportunity_id,e.cells FROM leverage_learning_examples e"):
        base = json.loads(r["cells"])
        eff = effective_cells(db, r["opportunity_id"])
        if eff:
            c["usable"] += 1
            if not base:
                c["recovered"] += 1
        else:
            c["empty"] += 1
    c["settlement_pending"] = db.execute("""SELECT count(*) FROM leverage_opportunities o WHERE NOT EXISTS(SELECT 1 FROM leverage_learning_examples e WHERE e.opportunity_id=o.opportunity_id)
                                            AND EXISTS(SELECT 1 FROM leverage_scenario_specs s WHERE s.opportunity_id=o.opportunity_id)""").fetchone()[0]
    c["no_scenarios"] = c["registered"] - c["examples_recorded"] - c["settlement_pending"]
    return c


def opp_cells(db, oid):
    out = {}
    for s in db.execute("SELECT scenario_id,leverage,margin_usd,notional_usd,families,risk_budget_usd,relation,feasible FROM leverage_scenario_specs WHERE opportunity_id=? AND relation='ORIGINAL' AND feasible=1", (oid,)):
        sc = dict(relation=s["relation"], leverage=s["leverage"], margin_usd=s["margin_usd"], notional_usd=s["notional_usd"], families=json.loads(s["families"]), risk_budget_usd=s["risk_budget_usd"])
        for k in SC.cell_key(sc):
            out[k] = dict(scenario_id=s["scenario_id"], leverage=s["leverage"], margin_usd=s["margin_usd"], notional_usd=s["notional_usd"])
    return out


class PState:
    """In-memory capital state of one portfolio, rebuilt from its immutable position rows."""

    def __init__(self, initial):
        self.initial = initial
        self.pos = []                      # (opened_ms, closed_ms, margin, pnl)

    def realized(self, t):
        return sum(p[3] for p in self.pos if p[1] <= t)

    def reserved(self, t):
        return sum(p[2] for p in self.pos if p[0] <= t < p[1])

    def cash(self, t):
        return self.initial + self.realized(t) - self.reserved(t)


def run(eng, now, max_new=2000):
    """Advance every portfolio over the contiguous prefix of opportunities whose outcomes are all known."""
    db, proto = eng.db, eng.proto
    ref = proto["account"]["reference_equity_usd"]
    ensure(eng)
    adaptive = eng.meta("adaptive_policy", "adaptive_champion@1")
    ports = [dict(p) for p in db.execute("SELECT * FROM leverage_portfolios ORDER BY started_ms, portfolio_id")]
    pols = {}
    for p in ports:
        spec = json.loads(p["spec"])
        if spec["type"] == "policy":
            pid = adaptive if p["kind"] == "ADAPTIVE_CHAMPION" else spec["policy_id"]
            p["_policy"] = policy_params(eng, pid)
            p["_policy_id"] = pid
            pols.setdefault(p["_policy"]["halflife_days"], None)
    t_ref = eng.meta("epoch_ms", 0)
    learners = {hl: LN.Learner(hl, t_ref) for hl in pols}
    ex = learning_events(db)
    opps = [dict(r) for r in db.execute("SELECT o.opportunity_id,o.asset,o.decided_ms,o.target_ms,o.horizon_ms,o.provenance,o.registered_ms FROM leverage_opportunities o "
                                         "JOIN leverage_learning_examples e ON e.opportunity_id=o.opportunity_id ORDER BY o.decided_ms,o.opportunity_id")]
    # head-of-line: a not-yet-ready opportunity earlier than a ready one holds the ready one back
    pending_first = db.execute("SELECT MIN(decided_ms) FROM leverage_opportunities o WHERE NOT EXISTS(SELECT 1 FROM leverage_learning_examples e WHERE e.opportunity_id=o.opportunity_id)").fetchone()[0]
    if pending_first is not None:
        opps = [o for o in opps if o["decided_ms"] < pending_first]
    state = {p["portfolio_id"]: PState(p["initial_equity_usd"]) for p in ports}
    done = {(r["portfolio_id"], r["opportunity_id"]): dict(r) for r in db.execute("SELECT * FROM leverage_positions")}
    ei, made = 0, 0
    for o in opps:
        while ei < len(ex) and ex[ei]["known"] <= o["decided_ms"]:
            e = ex[ei]
            ei += 1
            keys = LN.ctx_keys(e["key"]["asset"], e["key"]["side"], e["key"]["vol"], e["key"]["regime"])
            cells = {k: (v[0], v[1]) for k, v in e["cells"].items()}
            for hl, L in learners.items():
                L.add(keys, e["known"], cells, e["oid"])
        view = None
        for p in ports:
            if o["decided_ms"] < p["started_ms"] and p["kind"] == "CHALLENGER" and False:
                continue
            if p["kind"] == "CHALLENGER" and o["decided_ms"] < p["started_ms"]:
                continue
            row = done.get((p["portfolio_id"], o["opportunity_id"]))
            st = state[p["portfolio_id"]]
            if row:
                if row["action"] == "TRADE":
                    st.pos.append((row["opened_ms"], row["closed_ms"], row["margin_usd"], row["net_pnl_usd"]))
                continue
            if made >= max_new:
                continue
            if view is None:
                c = db.execute("SELECT vol_bucket,regime_bucket FROM leverage_context WHERE opportunity_id=?", (o["opportunity_id"],)).fetchone()
                side = db.execute("SELECT side FROM leverage_scenario_specs WHERE opportunity_id=? AND relation='ORIGINAL' LIMIT 1", (o["opportunity_id"],)).fetchone()
                view = dict(asset=o["asset"], side=side["side"] if side else 0, vol=c["vol_bucket"], regime=c["regime_bucket"], cells=opp_cells(db, o["opportunity_id"]))
            made += _decide(eng, p, st, o, view, learners, ref, now)
    return dict(decisions=made, opportunities_ready=len(opps), examples=len({e["oid"] for e in ex}))


def _decide(eng, p, st, o, view, learners, ref, now):
    db = eng.db
    spec = json.loads(p["spec"])
    t = o["decided_ms"]
    action, reason, scen, cell, pred = "NO_TRADE", None, None, None, None
    if spec["type"] == "no_trade":
        reason = "benchmark that never trades"
    elif spec["type"] == "fixed":
        sc = view["cells"].get(spec["cell"])
        if sc is None:
            action, reason = "NOT_ELIGIBLE", "the fixed alternative was infeasible for this opportunity (venue leverage maximum or sizing)"
        else:
            action, scen, cell = "TRADE", sc, spec["cell"]
    else:
        pol = p["_policy"]
        ch = LN.decide(learners[pol["halflife_days"]], pol, view, ref)
        pred = ch
        if ch["action"] == "TRADE":
            action, scen, cell = "TRADE", dict(scenario_id=ch["scenario_id"], leverage=ch["leverage"], margin_usd=ch["margin_usd"]), ch["cell"]
        else:
            reason = ch["reason"]
    pnl = opened = closed = status = None
    lev = marg = None
    sid = None
    if action == "TRADE":
        r = db.execute("SELECT status,evidence,net_pnl_usd,exit_ms,entry_ms,liquidated FROM leverage_scenario_results WHERE scenario_id=?", (scen["scenario_id"],)).fetchone()
        sid, lev, marg = scen["scenario_id"], scen["leverage"], scen["margin_usd"]
        if r is None or r["evidence"] not in ("CONFIRMED_SIMULATION", "POSITION_SPECIFIC_ESTIMATE") or r["net_pnl_usd"] is None:
            action, reason = "NOT_ELIGIBLE", "the chosen alternative has no usable settled outcome (" + (r["evidence"] if r else "missing") + ")"
        else:
            realized = st.realized(t)
            if st.initial + realized <= 0:
                action, reason = "INSOLVENT", "equity exhausted; capital is never replenished"
            elif marg > st.cash(t) + 1e-9:
                action, reason = "CAPITAL_UNAVAILABLE", f"margin {marg:g} exceeds available cash {st.cash(t):.2f}"
            else:
                opened, closed, pnl, status = t, (r["exit_ms"] or r["entry_ms"] or o["target_ms"]), r["net_pnl_usd"], r["status"]
                closed = max(closed, opened)
    with D.tx(db):
        db.execute("INSERT OR IGNORE INTO leverage_positions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (p["portfolio_id"], o["opportunity_id"], sid if action in ("TRADE",) else None, action, lev if action == "TRADE" else None, marg if action == "TRADE" else None, opened, closed, pnl, status, reason, t,
                    canonical(dict(cell=cell, prediction=pred))))
        if pred is not None:
            db.execute("INSERT OR IGNORE INTO leverage_model_predictions(opportunity_id,policy_id,made_ms,leverage,margin_usd,predicted_utility,predicted_p_liq,uncertainty,n_effective,level,detail) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (o["opportunity_id"], p["_policy_id"] + "|" + p["portfolio_id"], t, pred.get("leverage"), pred.get("margin_usd"), pred.get("predicted_utility", pred.get("best_utility")), pred.get("predicted_pliq"),
                        pred.get("uncertainty"), pred.get("n_eff"), pred.get("level"), canonical(pred)))
        if action == "TRADE" and pnl is not None:
            db.execute("INSERT OR IGNORE INTO leverage_ledger(portfolio_id,opportunity_id,at_ms,kind,amount_usd,detail) VALUES(?,?,?,'RESERVE_MARGIN',?,NULL)", (p["portfolio_id"], o["opportunity_id"], opened, marg))
            db.execute("INSERT OR IGNORE INTO leverage_ledger(portfolio_id,opportunity_id,at_ms,kind,amount_usd,detail) VALUES(?,?,?,'RELEASE_MARGIN',?,NULL)", (p["portfolio_id"], o["opportunity_id"], closed, marg))
            db.execute("INSERT OR IGNORE INTO leverage_ledger(portfolio_id,opportunity_id,at_ms,kind,amount_usd,detail) VALUES(?,?,?,'BOOK_PNL',?,NULL)", (p["portfolio_id"], o["opportunity_id"], closed, pnl))
    if action == "TRADE" and pnl is not None:
        st.pos.append((opened, closed, marg, pnl))
        eq = st.initial + st.realized(closed)
        db.execute("INSERT OR IGNORE INTO leverage_equity_history VALUES(?,?,?,?,?)", (p["portfolio_id"], closed, eq, st.cash(closed), st.reserved(closed)))
    return 1


def reconcile(eng, portfolio_id):
    """Independent re-derivation: equity = initial + booked PnL; every reserve has exactly one release of the same margin; positions and ledger agree; no negative cash."""
    db = eng.db
    p = db.execute("SELECT initial_equity_usd FROM leverage_portfolios WHERE portfolio_id=?", (portfolio_id,)).fetchone()
    initial = p["initial_equity_usd"]
    problems = []
    res = {r["opportunity_id"]: r["amount_usd"] for r in db.execute("SELECT opportunity_id,amount_usd FROM leverage_ledger WHERE portfolio_id=? AND kind='RESERVE_MARGIN'", (portfolio_id,))}
    rel = {r["opportunity_id"]: r["amount_usd"] for r in db.execute("SELECT opportunity_id,amount_usd FROM leverage_ledger WHERE portfolio_id=? AND kind='RELEASE_MARGIN'", (portfolio_id,))}
    if res.keys() != rel.keys() or any(abs(res[k] - rel[k]) > 1e-6 for k in res):
        problems.append("reserved and released margin differ")
    booked = sum(r[0] for r in db.execute("SELECT amount_usd FROM leverage_ledger WHERE portfolio_id=? AND kind='BOOK_PNL'", (portfolio_id,)))
    rows = sum(r[0] or 0.0 for r in db.execute("SELECT net_pnl_usd FROM leverage_positions WHERE portfolio_id=? AND action='TRADE'", (portfolio_id,)))
    if abs(booked - rows) > 1e-6:
        problems.append(f"ledger PnL {booked:.6f} differs from position PnL {rows:.6f}")
    # cash never negative at any event time
    ev = sorted([(r["opened_ms"], 0, r["margin_usd"], 0.0) for r in db.execute("SELECT opened_ms,margin_usd FROM leverage_positions WHERE portfolio_id=? AND action='TRADE'", (portfolio_id,))] +
                [(r["closed_ms"], 1, -r["margin_usd"], r["net_pnl_usd"]) for r in db.execute("SELECT closed_ms,margin_usd,net_pnl_usd FROM leverage_positions WHERE portfolio_id=? AND action='TRADE'", (portfolio_id,))])
    cash, low = initial, initial
    for t, kind, dm, pnl in ev:
        cash += (-dm if kind == 0 else (-dm) + pnl)       # open: cash -= margin ; close: cash += margin + pnl
        low = min(low, cash)
    if low < -1e-6:
        problems.append(f"cash went negative ({low:.2f})")
    return dict(ok=not problems, problems=problems, equity=initial + booked, realized=booked, lowest_cash=low)
