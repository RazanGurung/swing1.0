"""Fusion's isolated paper portfolios: an immutable, event-sourced ledger on top of the canonical `simulation.portfolio.Account`, and the position manager.

Margin is reserved once (never twice), returned on settlement (never counted as profit) and only realised net PnL changes equity. The ledger is reconstructable from its events;
`reconcile` proves it. A position is settled exactly once (UNIQUE ledger events + append-only result rows). Positions are simulated and settled by the shared
`simulation.simulate` with Central's own fees, slippage, funding and liquidation; Fusion adds nothing to those mechanics and never rewrites a position's original thesis or exit policy."""
import json

from configuration import MAX_LEVERAGE, check_leverage, dump


class LedgerError(Exception):
    pass


def replay(sim, db, portfolio_id, initial):
    """Rebuild the Account from the ledger events alone."""
    acct = sim.portfolio.Account(initial)
    for r in db.execute("SELECT position_id,at_ms,kind,amount_usd FROM fusion_ledger_events WHERE portfolio_id=? ORDER BY event_id", (portfolio_id,)):
        if r["kind"] == "RESERVE_MARGIN":
            acct.reserve(r["position_id"], r["amount_usd"])
        elif r["kind"] == "BOOK_PNL":
            acct.release(r["position_id"], r["amount_usd"], r["at_ms"])
        elif r["kind"] == "RELEASE_MARGIN":
            pass                                       # informational twin of BOOK_PNL; reconciled below, never applied twice
    return acct


def reconcile(sim, db, portfolio_id, initial):
    """Independent re-derivation of the ledger: every reserve has at most one release for the same margin, equity equals initial + realised, no duplicate settlement."""
    acct = replay(sim, db, portfolio_id, initial)
    problems = []
    res = {r["position_id"]: r["amount_usd"] for r in db.execute("SELECT position_id,amount_usd FROM fusion_ledger_events WHERE portfolio_id=? AND kind='RESERVE_MARGIN'", (portfolio_id,))}
    for r in db.execute("SELECT position_id,amount_usd FROM fusion_ledger_events WHERE portfolio_id=? AND kind='RELEASE_MARGIN'", (portfolio_id,)):
        if abs(res.get(r["position_id"], -1) - r["amount_usd"]) > 1e-6:
            problems.append(f"released margin differs from reserved margin for {r['position_id']}")
    realized = sum(r[0] for r in db.execute("SELECT amount_usd FROM fusion_ledger_events WHERE portfolio_id=? AND kind='BOOK_PNL'", (portfolio_id,)))
    if abs(acct.equity() - (initial + realized)) > 1e-6:
        problems.append("equity differs from initial capital plus realised PnL")
    pnl_rows = sum(r[0] or 0.0 for r in db.execute("SELECT x.net_pnl_usd FROM fusion_position_results x JOIN fusion_positions p ON p.position_id=x.position_id WHERE p.portfolio_id=? AND x.status IN ('SETTLED','LIQUIDATED')", (portfolio_id,)))
    if abs(pnl_rows - realized) > 1e-4:
        problems.append(f"position results ({pnl_rows:.6f}) differ from booked PnL ({realized:.6f})")
    return dict(ok=not problems, problems=problems, equity=acct.equity(), cash=acct.cash, reserved=sum(acct.reserved.values()), realized=acct.realized)


def open_position(sim, db, rec, portfolio, now, proto):
    """Create the immutable position from a TRADE decision and reserve its margin. Returns the position row id or None if capital is insufficient."""
    if rec["action"] != "TRADE":
        raise LedgerError("only a TRADE decision opens a position")
    lev = check_leverage(rec["leverage"], allow_zero=False)
    if lev > MAX_LEVERAGE:
        raise LedgerError("leverage ceiling")
    pid = "P-" + rec["decision_id"][2:]
    plan = rec["plan"]
    acct = replay(sim, db, rec["portfolio_id"], portfolio["initial"])
    if rec["margin_usd"] > acct.cash + 1e-9:
        return None
    horizon = rec["target_ms"] + proto["decision"]["horizon_bars"] * proto["bar_ms"]
    spec = dict(portfolio_id=rec["portfolio_id"], policy_id=rec["policy_id"].split("@")[0], policy_version=rec["policy_id"].split("@")[-1], opportunity_id=rec["decision_id"], asset=rec["asset"],
                side=rec["side"], leverage=lev, margin_usd=rec["margin_usd"], decision_ms=rec["decided_ms"], entry_ms=plan["entry"]["tranches"][0]["t_ms"], risk_budget_usd=rec["risk_budget_usd"],
                evidence_cutoff_ms=rec["decided_ms"], protocol=proto["protocol"], config={"extras": {}})
    db.execute("INSERT INTO fusion_positions(position_id,decision_id,portfolio_id,asset,side,leverage,margin_usd,risk_budget_usd,entry_ms,horizon_ms,exit_policy,entry_plan,thesis,spec,opened_ms) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (pid, rec["decision_id"], rec["portfolio_id"], rec["asset"], rec["side"], lev, rec["margin_usd"], rec["risk_budget_usd"], spec["entry_ms"], horizon, dump(plan["exit"]), dump(plan["entry"]), dump(plan["thesis"]), dump(spec), now))
    db.execute("INSERT INTO fusion_ledger_events(portfolio_id,position_id,at_ms,kind,amount_usd,detail) VALUES(?,?,?,'RESERVE_MARGIN',?,?)", (rec["portfolio_id"], pid, now, rec["margin_usd"], dump(dict(decision=rec["decision_id"]))))
    return pid


def open_positions(db, portfolio_id):
    return db.execute("SELECT * FROM fusion_positions p WHERE portfolio_id=? AND NOT EXISTS(SELECT 1 FROM fusion_position_results x WHERE x.position_id=p.position_id) ORDER BY entry_ms", (portfolio_id,)).fetchall()


def simulate_position(sim, row, market, now, provenance="PROSPECTIVE"):
    spec = sim.spec(**json.loads(row["spec"]))
    plan = json.loads(row["entry_plan"])
    rule = sim.rule(json.loads(row["exit_policy"]))
    return sim.settlement.simulate(spec, market, plan["tranches"], rule, row["horizon_ms"], now, provenance=provenance)


def settle(sim, db, row, result, now):
    """Write the one-and-only result and the ledger events for a position. Idempotent: a second call is rejected by the UNIQUE/append-only constraints."""
    r = result
    pid = row["position_id"]
    status = {"SETTLED": "SETTLED", "LIQUIDATED": "LIQUIDATED", "NOT_FILLED": "NOT_FILLED", "UNRESOLVED": "UNRESOLVED"}[r.status]
    net = r.net_pnl_usd if status in ("SETTLED", "LIQUIDATED") else (0.0 if status == "NOT_FILLED" else None)
    flags = list(r.flags)
    if net is not None and net < -row["margin_usd"]:
        net = -row["margin_usd"]                         # isolated margin: a position can never lose more than the margin reserved for it (the shared simulator sizes margin from the fill price)
        flags.append("CLIPPED_TO_RESERVED_MARGIN")
    db.execute("INSERT INTO fusion_position_results VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (pid, status, net, r.gross_pnl_usd, r.fees_usd, r.funding_usd, r.slippage_usd, r.entry_px, r.exit_px, r.entry_ms, r.exit_ms, r.exit_reason, r.mfe_usd, r.mae_usd,
                1 if r.liquidated else 0, r.evidence, dump(sorted(set(flags))), now, dump(r.to_dict())))
    if status in ("SETTLED", "LIQUIDATED", "NOT_FILLED"):
        at = r.exit_ms or now
        db.execute("INSERT INTO fusion_ledger_events(portfolio_id,position_id,at_ms,kind,amount_usd,detail) VALUES(?,?,?,'RELEASE_MARGIN',?,?)", (row["portfolio_id"], pid, at, row["margin_usd"], dump(dict(status=status))))
        db.execute("INSERT INTO fusion_ledger_events(portfolio_id,position_id,at_ms,kind,amount_usd,detail) VALUES(?,?,?,'BOOK_PNL',?,?)", (row["portfolio_id"], pid, at, net, dump(dict(status=status, fees=r.fees_usd, funding=r.funding_usd))))
    return status


def equity_point(sim, db, portfolio_id, initial, now, unrealized=None):
    acct = replay(sim, db, portfolio_id, initial)
    db.execute("INSERT OR IGNORE INTO fusion_equity VALUES(?,?,?,?,?,?,?)", (portfolio_id, now, acct.equity(), acct.cash, sum(acct.reserved.values()), acct.realized, unrealized))
    return acct


def portfolio_state(sim, db, portfolio_id, initial, base_margin):
    acct = replay(sim, db, portfolio_id, initial)
    peak = max([initial] + [r[0] for r in db.execute("SELECT equity_usd FROM fusion_equity WHERE portfolio_id=?", (portfolio_id,))] + [acct.equity()])
    opens = []
    for r in open_positions(db, portfolio_id):
        opens.append(dict(asset=r["asset"], side=r["side"], risk_usd=r["risk_budget_usd"] or 0.0, notional=r["margin_usd"] * r["leverage"]))
    # reserved-but-unresolved positions (UNRESOLVED results keep their margin reserved and count as exposure)
    for r in db.execute("SELECT p.asset,p.side,p.risk_budget_usd,p.margin_usd,p.leverage FROM fusion_positions p JOIN fusion_position_results x ON x.position_id=p.position_id WHERE p.portfolio_id=? AND x.status='UNRESOLVED'", (portfolio_id,)):
        opens.append(dict(asset=r["asset"], side=r["side"], risk_usd=r["risk_budget_usd"] or 0.0, notional=r["margin_usd"] * r["leverage"]))
    return dict(equity=acct.equity(), peak=peak, cash=acct.cash, base_margin=base_margin, open=opens)


def manage(sim, db, portfolio_id, now, market, grace_ms):
    """One position-manager tick for a portfolio: re-simulate each open position from its frozen specification; settle those whose outcome is final; keep the others open."""
    settled, still_open, unresolved, unreal, live = [], [], [], 0.0, []
    have_unreal = True
    for row in open_positions(db, portfolio_id):
        if now < row["opened_ms"]:
            continue
        try:
            r = simulate_position(sim, row, market, now)
        except Exception as e:                                   # an infrastructure fault is an incident, never a settlement
            unresolved.append((row["position_id"], f"{type(e).__name__}: {e}"))
            continue
        if r.status == "OPEN":
            still_open.append(row["position_id"])
            live.append(dict(position_id=row["position_id"], entry_px=r.entry_px, qty=r.qty, unrealized_gross_usd=r.unrealized_gross_usd, flags=r.flags, mfe_usd=r.mfe_usd, mae_usd=r.mae_usd, entry_ms=r.entry_ms, at_ms=now))
            if r.unrealized_gross_usd is None:
                if "ENTRY_PENDING" not in r.flags:          # a position that has not entered has no exposure; any other gap in the path means the figure is unknown
                    have_unreal = False
            else:
                unreal += r.unrealized_gross_usd
            continue
        if r.status == "UNRESOLVED":
            if now > row["horizon_ms"] + grace_ms:
                settle(sim, db, row, r, now)
                unresolved.append((row["position_id"], "UNRESOLVED_AFTER_GRACE"))
            else:
                still_open.append(row["position_id"])
            continue
        settled.append((row["position_id"], settle(sim, db, row, r, now)))
    return dict(settled=settled, open=still_open, unresolved=unresolved, unrealized=unreal if have_unreal else None, live=live)
