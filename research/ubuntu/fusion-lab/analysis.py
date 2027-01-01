"""Attribution, counterfactuals, persistent mistake memory and the bounded self-improvement lifecycle (heavy task).

Counterfactuals are position-specific simulations through the shared `simulation.simulate` (never a proportional rescale of a recorded PnL, except in the clearly labelled
historical screen). Fusion does not claim exact causal attribution: every contribution is a counterfactual comparison with its evidence class and limits stated.

Self-improvement is bounded: a candidate is a small, clamped change of numeric parameters of the approved policy family. No code, shell command, leverage ceiling or protocol
requirement can be generated or changed. Lifecycle: candidate -> historical screen -> walk-forward -> prospective shadow portfolio -> independent evaluator -> promote or reject ->
monitor -> rollback. The frozen baseline never changes."""
import json
import math
import sqlite3
from contextlib import closing

import central_view as cv
import correction as CR
import database as D
import evaluator as EV
import portfolio as PF
import receiver as RC
from configuration import B, dump

MAX_SIMS_PER_RUN = 40


# ---- simulation helpers ------------------------------------------------------
def _mark_at(market, asset, t):
    r = market.mark_at(asset, t)
    return r[1] if r else None


def cf_position(eng, market, row, leverage, now, kind):
    """Re-simulate a stored position at a different leverage (everything else frozen). Evidence class POSITION_SPECIFIC_SIMULATION, never prospective."""
    spec = json.loads(row["spec"])
    spec["leverage"] = leverage
    spec["opportunity_id"] = f"{spec['opportunity_id']}:{kind}"
    plan = json.loads(row["entry_plan"])
    sp = eng.sim.spec(**spec)
    r = eng.sim.settlement.simulate(sp, market, plan["tranches"], eng.sim.rule(json.loads(row["exit_policy"])), row["horizon_ms"], now, provenance="HISTORICAL_RECONSTRUCTION")
    return r


class _ReplayEntry:
    """Entry only. Central validates the last book observable by the cutoff.
    Never search past a visible thin, stale or invalid book for a better price.
    Exits, funding and liquidation use the original market unchanged.
    """
    def __init__(self, market, entry_market, coin, cutoff):
        self.base, self.entry = market, entry_market
        self.key = coin, cutoff

    def __getattr__(self, name):
        return getattr(self.base, name)

    def quote(self, asset, n):
        return (self.entry if (asset, n) == self.key else self.base).quote(asset, n)

    def execute(self, asset, n, *args, **kwargs):
        return (self.entry if (asset, n) == self.key else self.base).execute(asset, n, *args, **kwargs)


def _entry_view(sim, market, asset, n, private):
    rows = market.books.execute("""SELECT coin,bucket,t,seen,bid,ask,depth FROM books
        WHERE coin=? AND bucket BETWEEN ? AND ? ORDER BY bucket DESC""",
        (asset, (n-90000)//5000, n//5000)).fetchall()
    row = next((r for r in rows if r[3] <= n), None)
    if row is None:
        return market, "ENTRY_NO_OBSERVED_BOOK"
    if row is rows[0]:
        return market, None
    # Same immutable row for Central's quote and depth walk. Never backdate receipt.
    private.execute("CREATE TABLE books(coin,bucket,t,seen,bid,ask,depth)")
    private.execute("INSERT INTO books VALUES(?,?,?,?,?,?,?)", tuple(row))
    private.commit()
    private.execute("PRAGMA query_only=ON")
    return _ReplayEntry(market, sim.market(market.feed, private), asset, n), "ENTRY_ASOF_BOOK"


def cf_no_trade(eng, market, d, now):
    """What a 1x position in the direction of the fused probability would have earned for a NO_TRADE decision (missed or avoided opportunity)."""
    if d["p_fused"] is None or d["p_fused"] == 0.5:
        return None
    side = 1 if d["p_fused"] > 0.5 else -1
    entry = max(d["target_ms"], d["decided_ms"])
    sp = eng.sim.spec(portfolio_id=d["portfolio_id"], policy_id="counterfactual", policy_version="1", opportunity_id=d["decision_id"] + ":NO_TRADE_ALT", asset=d["asset"], side=side, leverage=1,
                      margin_usd=eng.proto["account"]["base_margin_usd"], decision_ms=d["decided_ms"], entry_ms=entry, risk_budget_usd=None, evidence_cutoff_ms=d["decided_ms"], protocol=eng.proto["protocol"], config={"extras": {}})
    rule = eng.sim.rule({"kind": "central"})
    with closing(sqlite3.connect(":memory:")) as private:
        view, note = _entry_view(eng.sim, market, d["asset"], entry, private)
        result = eng.sim.settlement.simulate(sp, view, [dict(t_ms=entry, fraction=1.0)], rule, d["target_ms"] + eng.proto["decision"]["horizon_bars"] * B, now, provenance="HISTORICAL_RECONSTRUCTION")
        if note:
            result.flags.append(note)
        if "ENTRY_QUOTE_UNAVAILABLE" in result.flags and note != "ENTRY_NO_OBSERVED_BOOK":
            result.flags.append("ENTRY_BOOK_FAILED_VALIDATION" if view.quote(d["asset"], entry) is None else "ENTRY_BEFORE_DECISION")
        return result


# ---- attribution -------------------------------------------------------------
def attribute(eng, market, ledger, now, budget_left):
    primary = eng.meta("primary_portfolio_id", "fusion-primary")
    done, sims = 0, 0
    rows = eng.db.execute("""SELECT p.*, x.status AS rstatus, x.net_pnl_usd, x.gross_pnl_usd, x.fees_usd, x.funding_usd, x.slippage_usd, x.entry_px, x.exit_px, x.entry_actual_ms, x.exit_ms, x.exit_reason,
                             x.mfe_usd, x.mae_usd, x.liquidated, x.evidence, x.flags FROM fusion_positions p JOIN fusion_position_results x ON x.position_id=p.position_id
                             WHERE p.portfolio_id IN (?, 'fusion-frozen-baseline') AND x.status IN ('SETTLED','LIQUIDATED')
                             AND NOT EXISTS(SELECT 1 FROM fusion_attributions a WHERE a.position_id=p.position_id) ORDER BY p.entry_ms LIMIT 30""", (primary,)).fetchall()
    for r in rows:
        if sims + 2 > (MAX_SIMS_PER_RUN if budget_left is None else budget_left):
            break
        d = eng.db.execute("SELECT * FROM fusion_decisions WHERE decision_id=?", (r["decision_id"],)).fetchone()
        ins = [dict(x) for x in eng.db.execute("SELECT member,p_original,eligible,rehab_level,weight,exclusion_reason FROM fusion_decision_inputs WHERE decision_id=?", (r["decision_id"],))]
        usage = [dict(x) for x in eng.db.execute("SELECT engine,status,used,fallback,influence FROM fusion_engine_usage WHERE decision_id=?", (r["decision_id"],))]
        y = None
        try:
            yr = ledger.execute("select y from decisions where c=? and i=?", (d["asset"], d["slot"])).fetchone()
            y = yr[0] if yr else None
        except sqlite3.Error:
            pass
        entry_mark = _mark_at(market, r["asset"], r["entry_actual_ms"]) if r["entry_actual_ms"] else None
        entry_cost_bps = round(r["side"] * (r["entry_px"] - entry_mark) / entry_mark * 1e4, 3) if entry_mark and r["entry_px"] else None
        cfs = {}
        if r["leverage"] != 1:
            res = cf_position(eng, market, r, 1, now, "LEVERAGE_1X")
            sims += 1
            cfs["LEVERAGE_1X"] = res
        central_out = cv.central_outcome(ledger, d["asset"], d["target_ms"])
        if central_out and central_out[2] and central_out[2] != r["leverage"]:
            res = cf_position(eng, market, r, int(central_out[2]), now, "CENTRAL_LEVERAGE")
            sims += 1
            cfs["CENTRAL_LEVERAGE"] = res
        for k, res in cfs.items():
            eng.db.execute("INSERT OR IGNORE INTO fusion_counterfactuals VALUES(?,?,?,?,?,?,?)", (d["decision_id"], k, res.leverage, res.net_pnl_usd, res.evidence, now, dump(dict(status=res.status, flags=res.flags, exit_reason=res.exit_reason))))
        if central_out and central_out[1] is not None:
            eng.db.execute("INSERT OR IGNORE INTO fusion_counterfactuals VALUES(?,?,?,?,?,?,?)", (d["decision_id"], "CENTRAL_ACTUAL", central_out[2], central_out[1], "ACTUAL_CENTRAL_EXECUTION", now, dump(dict(status=central_out[0]))))
        mfe, net = r["mfe_usd"], r["net_pnl_usd"]
        body = dict(
            decision=dict(decision_id=d["decision_id"], policy=d["policy_id"], p_fused=d["p_fused"], uncertainty=d["uncertainty"], regime=d["regime"], regime_fallback=d["regime_fallback"], inputs=ins, engines=usage, plan=json.loads(d["body"]).get("plan")),
            prediction=dict(fused_p_up=d["p_fused"], side=r["side"], actual_up=y, correct=(None if y is None else bool((y == 1) == (r["side"] == 1))),
                            price_direction_correct=bool(r["side"] * (r["exit_px"] - r["entry_px"]) > 0)),
            entry=dict(entry_cost_bps=entry_cost_bps, entry_px=r["entry_px"], mark_at_entry=entry_mark, slippage_usd=r["slippage_usd"], plan=json.loads(r["entry_plan"])["kind"]),
            exit=dict(reason=r["exit_reason"], policy=json.loads(r["exit_policy"]), capture_ratio=round(r["gross_pnl_usd"] / mfe, 4) if mfe and mfe > 0 and r["gross_pnl_usd"] is not None else None),
            leverage=dict(chosen=r["leverage"], one_x_net_pnl=cfs["LEVERAGE_1X"].net_pnl_usd if "LEVERAGE_1X" in cfs else net,
                          contribution_usd=round(net - (cfs["LEVERAGE_1X"].net_pnl_usd if "LEVERAGE_1X" in cfs and cfs["LEVERAGE_1X"].net_pnl_usd is not None else net), 6),
                          central_leverage=central_out[2] if central_out else None, central_actual_pnl=central_out[1] if central_out else None, evidence="POSITION_SPECIFIC_SIMULATION (counterfactual)"),
            margin=dict(margin_usd=r["margin_usd"], return_on_margin=round(net / r["margin_usd"], 6)),
            costs=dict(fees_usd=r["fees_usd"], funding_usd=r["funding_usd"], slippage_usd=r["slippage_usd"], gross_usd=r["gross_pnl_usd"], net_usd=net),
            liquidation=dict(liquidated=bool(r["liquidated"]), lower_leverage_survived=(None if "LEVERAGE_1X" not in cfs else not cfs["LEVERAGE_1X"].liquidated)),
            excursion=dict(mfe_usd=mfe, mae_usd=r["mae_usd"]),
            limits="Counterfactual outcomes are position-specific simulations on the observed public path. They show what a different choice would have earned; they do not prove the cause of the original result.")
        eng.db.execute("INSERT OR IGNORE INTO fusion_attributions VALUES(?,?,?)", (r["position_id"], now, dump(body)))
        done += 1
    return done, sims


MISSED_MAX_ATTEMPTS = 6        # a rejection whose 1x replay cannot settle is retried this many times, each attempt visible, then left explicitly unresolved


def missed_opportunities(eng, market, now, sims_left):
    """Replay matured rejections at 1x. Returns (settled_count, diagnostics). A replay that cannot settle (no entry quote, unresolved, an exception) is no longer silent: each attempt is recorded as a
    NO_TRADE_ALT_UNRESOLVED counterfactual (attempt number in the leverage column) with its reason, so a run that settles nothing says why instead of reporting an unexplained zero."""
    primary = eng.meta("primary_portfolio_id", "fusion-primary")
    h = eng.proto["decision"]["horizon_bars"] * B
    diag = dict(eligible=0, immature=0, simulated=0, settled=0, not_settled={}, errors=0, budget_deferred=0, gave_up=0)
    diag["immature"] = eng.db.execute("""SELECT count(*) FROM fusion_decisions d WHERE d.portfolio_id=? AND d.action='NO_TRADE' AND d.p_fused IS NOT NULL AND d.target_ms + ? + 600000 > ?""", (primary, h, now)).fetchone()[0]
    rows = eng.db.execute("""SELECT d.*, (SELECT count(*) FROM fusion_counterfactuals u WHERE u.decision_id=d.decision_id AND u.kind='NO_TRADE_ALT_UNRESOLVED') AS attempts
                             FROM fusion_decisions d WHERE d.portfolio_id=? AND d.action='NO_TRADE' AND d.p_fused IS NOT NULL AND d.target_ms + ? + 600000 <= ?
                             AND NOT EXISTS(SELECT 1 FROM fusion_counterfactuals c WHERE c.decision_id=d.decision_id AND c.kind='NO_TRADE_ALT') ORDER BY d.target_ms""", (primary, h, now)).fetchall()
    todo = []
    for d in rows:
        if d["attempts"] >= MISSED_MAX_ATTEMPTS:
            diag["gave_up"] += 1
        else:
            todo.append(d)
    diag["eligible"] = len(todo)
    limit = max(0, sims_left)
    diag["budget_deferred"] = max(0, len(todo) - limit)

    def unresolved(d, reason, flags=()):
        diag["not_settled"][reason] = diag["not_settled"].get(reason, 0) + 1
        eng.db.execute("INSERT OR IGNORE INTO fusion_counterfactuals VALUES(?,?,?,?,?,?,?)", (d["decision_id"], "NO_TRADE_ALT_UNRESOLVED", d["attempts"] + 1, None, "UNRESOLVED", now,
                       dump(dict(reason=reason, flags=list(flags or ()), attempt=d["attempts"] + 1, no_trade_reason=d["no_trade_reason"]))))
    n = 0
    for d in todo[:limit]:
        diag["simulated"] += 1
        try:
            r = cf_no_trade(eng, market, d, now)
        except Exception as e:
            eng.incident("counterfactual_failed", d["decision_id"], f"{type(e).__name__}: {e}")
            diag["errors"] += 1
            unresolved(d, "SIMULATION_ERROR")
            continue
        if r is None or r.status not in ("SETTLED", "LIQUIDATED"):
            unresolved(d, "NO_RESULT" if r is None else str(r.status), getattr(r, "flags", ()))
            continue
        eng.db.execute("INSERT OR IGNORE INTO fusion_counterfactuals VALUES(?,?,?,?,?,?,?)", (d["decision_id"], "NO_TRADE_ALT", 1, r.net_pnl_usd, r.evidence, now,
                       dump(dict(reason=d["no_trade_reason"], side=1 if d["p_fused"] > 0.5 else -1, flags=r.flags))))
        n += 1
    diag["settled"] = n
    return n, diag


# ---- mistake memory -------------------------------------------------------------
def mistakes(eng, now):
    """Classify losses and missed opportunities. Each (decision, category) is recorded once and never edited; infrastructure faults stay separate from learning evidence."""
    primary = eng.meta("primary_portfolio_id", "fusion-primary")
    added = 0

    def add(did, cat, pattern, loss, detail):
        nonlocal added
        c = eng.db.execute("INSERT OR IGNORE INTO fusion_mistakes(decision_id,portfolio_id,category,pattern,loss_usd,detail,at_ms) VALUES(?,?,?,?,?,?,?)", (did, primary, cat, pattern, loss, dump(detail), now))
        added += c.rowcount
    for r in eng.db.execute("""SELECT d.decision_id,d.asset,d.regime,d.regime_fallback,d.leverage,d.risk_budget_usd,d.side,x.net_pnl_usd,x.liquidated,x.mfe_usd,x.exit_reason,x.status,p.exit_policy,p.entry_plan,a.body AS att
                               FROM fusion_decisions d JOIN fusion_positions p ON p.decision_id=d.decision_id JOIN fusion_position_results x ON x.position_id=p.position_id
                               LEFT JOIN fusion_attributions a ON a.position_id=p.position_id WHERE d.portfolio_id=? ORDER BY d.target_ms""", (primary,)):
        if r["status"] == "UNRESOLVED":
            add(r["decision_id"], "INFRASTRUCTURE", "unresolved_settlement", None, dict(note="settlement evidence missing; excluded from learning"))
            continue
        net = r["net_pnl_usd"]
        if net is None or net >= 0:
            continue
        att = json.loads(r["att"]) if r["att"] else {}
        det = dict(net=net, regime=r["regime"], exit=r["exit_reason"])
        if att.get("prediction", {}).get("price_direction_correct") is False:
            add(r["decision_id"], "DIRECTIONAL", f"asset={r['asset']}|side={r['side']}", net, det)
        if r["regime"] and r["regime"].endswith("_high") or (r["regime"] is None and r["regime_fallback"]):
            add(r["decision_id"], "MARKET_CONDITION", f"regime={r['regime'] or r['regime_fallback']}", net, det)
        if r["liquidated"] or (r["risk_budget_usd"] and net < -1.5 * r["risk_budget_usd"]):
            add(r["decision_id"], "RISK", f"leverage_bucket={(r['leverage'] // 5) * 5}", net, det)
        if r["mfe_usd"] and r["mfe_usd"] >= 2 * abs(net):
            add(r["decision_id"], "EXIT", f"exit={json.loads(r['exit_policy'])['kind']}", net, det)
        bps = (att.get("entry") or {}).get("entry_cost_bps")
        if bps is not None and bps >= 5:
            add(r["decision_id"], "ENTRY", f"entry={json.loads(r['entry_plan'])['kind']}", net, dict(det, entry_cost_bps=bps))
    for r in eng.db.execute("""SELECT d.decision_id,d.no_trade_reason,c.net_pnl_usd FROM fusion_decisions d JOIN fusion_counterfactuals c ON c.decision_id=d.decision_id AND c.kind='NO_TRADE_ALT'
                               WHERE d.portfolio_id=? AND c.net_pnl_usd >= 2.0""", (primary,)):
        add(r["decision_id"], "OPPORTUNITY", f"no_trade={r['no_trade_reason']}", -r["net_pnl_usd"], dict(missed_usd=r["net_pnl_usd"]))
    return added


def patterns(eng, min_n):
    return [dict(r) for r in eng.db.execute("""SELECT category,pattern,count(*) n,sum(loss_usd) loss FROM fusion_mistakes WHERE category!='INFRASTRUCTURE' GROUP BY category,pattern
                                               HAVING count(*)>=? ORDER BY count(*) DESC, abs(coalesce(sum(loss_usd),0)) DESC""", (min_n,))]


# ---- bounded self-improvement ------------------------------------------------------
MUTATIONS = {   # category -> [(parameter, direction)]
    "DIRECTIONAL": [("min_edge", +1), ("shrink_k", +1)],
    "MARKET_CONDITION": [("disagreement_penalty", +1), ("min_edge", +1)],
    "RISK": [("risk_aversion", +1), ("liq_penalty", +1), ("risk_budget_frac", -1)],
    "EXIT": [("stop_sigma", -1)],
    "ENTRY": [("hurdle_usd", +1)],
    "OPPORTUNITY": [("min_edge", -1), ("hurdle_usd", -1)],
}


def clamp(proto, name, value):
    lo, hi = proto["learning"]["bounds"][name]
    return max(lo, min(hi, value))


def propose(eng, base, pattern):
    """One bounded mutation (at most max_step_fraction of the current value, clamped to the protocol bounds) for the pattern's category. Returns None if nothing changes."""
    lr = eng.proto["learning"]
    out = dict(base)
    changes = {}
    for name, direction in MUTATIONS.get(pattern["category"], []):
        v = base[name]
        new = clamp(eng.proto, name, v * (1 + direction * lr["max_step_fraction"]))
        if abs(new - v) > 1e-12:
            out[name] = round(new, 6)
            changes[name] = [v, out[name]]
    return (out, changes) if changes else (None, None)


def replay(eng, params, base, rows):
    """Re-select leverage for stored primary trade decisions under `params` using the stored alternatives. Position PnL at a different leverage is scaled from the realised result:
    an APPROXIMATE, clearly labelled BACKTEST (never confirmable evidence). Returns per-decision (target_ms, actual_pnl, replay_pnl)."""
    out = []
    for r in rows:
        alts = r["alts"]
        M = r["margin"]
        edge = abs(r["p_adjusted"] - 0.5)
        if edge < params["min_edge"]:
            out.append((r["target_ms"], r["pnl"], 0.0))
            continue
        best = None
        for a in alts:
            if a["leverage"] == 0:
                continue
            sigma_usd = a["risk_usd"] / base["stop_sigma"]
            score = a["ev_usd"] - 0.5 * params["risk_aversion"] * sigma_usd ** 2 / M - params["liq_penalty"] * a["p_liquidation"] * M
            stop_risk = sigma_usd * params["stop_sigma"]
            why = a["rejection"] or ""
            infeasible = (why and why != "TRADE_RISK_BUDGET" and not why.startswith(("LOWER_SCORE", "SCORE_BELOW", "NO_TRADE"))) or stop_risk > params["risk_budget_frac"] * 10_000 or a["p_liquidation"] > 0.05
            if infeasible:
                continue
            if best is None or score > best[0]:
                best = (score, a["leverage"])
        if best is None or best[0] < params["hurdle_usd"]:
            out.append((r["target_ms"], r["pnl"], 0.0))
        else:
            out.append((r["target_ms"], r["pnl"], r["pnl"] * best[1] / r["leverage"]))
    return out


def screen_rows(eng):
    primary = eng.meta("primary_portfolio_id", "fusion-primary")
    rows = []
    for r in eng.db.execute("""SELECT d.decision_id,d.target_ms,d.leverage,d.margin_usd,d.body AS dbody,x.net_pnl_usd FROM fusion_decisions d JOIN fusion_positions p ON p.decision_id=d.decision_id
                               JOIN fusion_position_results x ON x.position_id=p.position_id WHERE d.portfolio_id=? AND x.status IN ('SETTLED','LIQUIDATED') ORDER BY d.target_ms""", (primary,)):
        plan = json.loads(r["dbody"]).get("plan") or {}
        thesis = plan.get("thesis") or {}
        if "p_adjusted" not in thesis:
            continue
        alts = [dict(x) for x in eng.db.execute("SELECT leverage,ev_usd,risk_usd,p_liquidation,rejection FROM fusion_alternatives WHERE decision_id=?", (r["decision_id"],))]
        rows.append(dict(target_ms=r["target_ms"], leverage=r["leverage"], margin=r["margin_usd"], pnl=r["net_pnl_usd"], p_adjusted=thesis["p_adjusted"], alts=alts))
    return rows


def historical_and_walk_forward(eng, params, base):
    lr = eng.proto["learning"]
    rows = screen_rows(eng)
    if len(rows) < lr["historical_min_decisions"]:
        return "NOT_REPLAYABLE", dict(reason=f"only {len(rows)} stored trades; {lr['historical_min_decisions']} needed", n=len(rows))
    res = replay(eng, params, base, rows)
    gain = sum(c - a for _, a, c in res)
    folds = lr["walk_forward_folds"]
    size = max(1, len(res) // folds)
    wins = 0
    for k in range(folds):
        part = res[k * size:(k + 1) * size if k < folds - 1 else None]
        if part and sum(c - a for _, a, c in part) >= 0:
            wins += 1
    ok = gain > 0 and wins >= math.ceil(folds * 0.75)
    return ("PASSED" if ok else "FAILED"), dict(n=len(res), gain_usd=round(gain, 4), folds_not_worse=wins, folds=folds, evidence="BACKTEST (approximate: PnL scaled with leverage); never confirmable evidence")


def lifecycle(eng, now):
    lr = eng.proto["learning"]
    primary = eng.meta("primary_portfolio_id", "fusion-primary")
    actions = []
    active = eng.db.execute("SELECT c.*, p.portfolio_id AS pf FROM fusion_candidates c LEFT JOIN fusion_portfolios p ON p.policy_id=c.policy_id WHERE c.status IN ('ACTIVE')").fetchall()
    # 1. generate (bounded number of challengers; one new candidate per run)
    if len(active) < lr["max_challengers"]:
        base = eng.params(eng.db.execute("SELECT policy_id FROM fusion_portfolios WHERE portfolio_id=?", (primary,)).fetchone()[0])
        for pat in patterns(eng, lr["min_recurring_mistakes"]):
            hyp = f"{pat['category']}:{pat['pattern']}"
            if eng.db.execute("SELECT 1 FROM fusion_candidates WHERE hypothesis=?", (hyp,)).fetchone():
                continue
            new, changes = propose(eng, base, pat)
            if new is None:
                continue
            h = dump(new)
            if eng.db.execute("SELECT 1 FROM fusion_policies WHERE params=?", (h,)).fetchone():
                continue
            n = eng.db.execute("SELECT count(*) FROM fusion_candidates").fetchone()[0] + 1
            cid, pid = f"cand-{n:03d}", f"challenger-{n:03d}@1"
            eng.register_policy(pid, new, parent=eng.db.execute("SELECT policy_id FROM fusion_portfolios WHERE portfolio_id=?", (primary,)).fetchone()[0], note=f"bounded response to {hyp}")
            eff = CR.universe(eng, changes, now)
            verdict, info = historical_and_walk_forward(eng, new, base)
            if eff["verdict"] == "INEFFECTIVE":          # a change that alters no recorded decision is never worth a shadow portfolio
                verdict, info = "FAILED", dict(reason="NO_DECISION_EFFECT", effect=eff)
            eng.db.execute("INSERT INTO fusion_candidates VALUES(?,?,?,?,?,?,?,?,?)", (cid, pid, eng.db.execute("SELECT policy_id FROM fusion_portfolios WHERE portfolio_id=?", (primary,)).fetchone()[0], dump(changes), hyp, now, "HISTORICAL_SCREEN", "ACTIVE", None))
            eng.db.execute("INSERT OR IGNORE INTO fusion_candidate_origin VALUES(?,?,?,?)", (cid, "PATTERN", None, now))
            eng.db.execute("INSERT INTO fusion_candidate_events(candidate_id,at_ms,stage,verdict,evidence_class,body) VALUES(?,?,?,?,?,?)", (cid, now, "HISTORICAL_SCREEN", verdict, "BACKTEST", dump(info)))
            eng.db.execute("INSERT INTO fusion_candidate_events(candidate_id,at_ms,stage,verdict,evidence_class,body) VALUES(?,?,?,?,?,?)", (cid, now, "DECISION_PATH_SCREEN", eff["verdict"], "DECISION_PATH", dump(eff)))
            if verdict == "FAILED":
                eng.db.execute("UPDATE fusion_candidates SET status='REJECTED' WHERE candidate_id=?", (cid,))
                eng.db.execute("INSERT INTO fusion_policy_events(policy_id,at_ms,event,detail) VALUES(?,?,?,?)", (pid, now, "REJECTED", "historical screen or walk-forward failed"))
                eng.db.execute("INSERT INTO fusion_candidate_events(candidate_id,at_ms,stage,verdict,evidence_class,body) VALUES(?,?,?,?,?,?)", (cid, now, "PROMOTION_OR_REJECTION", "REJECTED", "WALK_FORWARD", dump(dict(reason="HISTORICAL_OR_WALK_FORWARD_FAILED", memory="the hypothesis and its result are kept; the same parameters are never retried"))))
                actions.append((cid, "REJECTED_HISTORICAL"))
            else:
                eng.db.execute("INSERT INTO fusion_candidate_events(candidate_id,at_ms,stage,verdict,evidence_class,body) VALUES(?,?,?,?,?,?)", (cid, now, "WALK_FORWARD", verdict, "WALK_FORWARD", dump(info)))
                pf = "fusion-challenger-" + cid.split("-")[1]
                eng.add_portfolio(pf, "CHALLENGER", pid, f"prospective shadow of {cid}")
                eng.db.execute("INSERT INTO fusion_candidate_events(candidate_id,at_ms,stage,verdict,evidence_class,body) VALUES(?,?,?,?,?,?)", (cid, now, "PROSPECTIVE_SHADOW", "STARTED", "PROSPECTIVE_SHADOW", dump(dict(portfolio=pf))))
                actions.append((cid, "SHADOW_STARTED"))
            break
    # 1b. accepted correction proposals become bounded challengers in this same lifecycle
    start_proposals(eng, now, actions)
    # 2. review running challengers with the INDEPENDENT evaluator's stored comparison (never Fusion's own judgement)
    reports = EV.latest_reports(eng.paths.evaluator_db)
    for c in eng.db.execute("SELECT * FROM fusion_candidates WHERE status='ACTIVE'").fetchall():
        pf = "fusion-challenger-" + c["candidate_id"].split("-")[1]
        if not eng.db.execute("SELECT 1 FROM fusion_portfolios WHERE portfolio_id=?", (pf,)).fetchone():
            continue
        rep = reports.get(("MATCHED_SINCE_START", pf, primary))
        if not rep:
            continue
        body, concl = rep["body"], rep["conclusion"]
        if concl == "VALIDATED_IMPROVEMENT" and body["matched"] >= lr["promotion_min_matched"] and body["prospective_weeks"] >= lr["promotion_min_weeks"]:
            origin = eng.db.execute("SELECT origin FROM fusion_candidate_origin WHERE candidate_id=?", (c["candidate_id"],)).fetchone()
            if origin and origin[0] == "PROPOSAL" and not (eng.meta("correction_promotion_authorised") or RC.authorised(eng, c["candidate_id"], now)):
                # Correction-derived challengers stay in the isolated shadow environment until promotion is separately authorised.
                eng.db.execute("INSERT INTO fusion_reviews(at_ms,subject,versus,window,conclusion,body) VALUES(?,?,?,?,?,?)", (now, pf, primary, "MATCHED_SINCE_START", "PROMOTION_ELIGIBLE_NOT_ENABLED", dump(body)))
                eng.db.execute("UPDATE fusion_candidates SET status='PROMOTION_ELIGIBLE',stage='AWAITING_AUTHORIZATION' WHERE candidate_id=?", (c["candidate_id"],))
                eng.db.execute("INSERT INTO fusion_candidate_events(candidate_id,at_ms,stage,verdict,evidence_class,body) VALUES(?,?,?,?,?,?)", (c["candidate_id"], now, "PROMOTION_OR_REJECTION", "PROMOTION_ELIGIBLE", "INDEPENDENTLY_VALIDATED", dump(dict(body, note="promotion of correction-derived challengers is not authorised in this release"))))
                actions.append((c["candidate_id"], "PROMOTION_ELIGIBLE"))
                continue
            eng.db.execute("INSERT INTO fusion_reviews(at_ms,subject,versus,window,conclusion,body) VALUES(?,?,?,?,?,?)", (now, pf, primary, "MATCHED_SINCE_START", "PROMOTED", dump(body)))
            eng.set_meta("previous_primary_portfolio_id", primary)
            eng.set_meta("primary_portfolio_id", pf)
            eng.set_meta("promotion_ms", now)
            eng.db.execute("INSERT INTO fusion_policy_events(policy_id,at_ms,event,detail) VALUES(?,?,?,?)", (c["policy_id"], now, "PROMOTED", pf))
            eng.db.execute("UPDATE fusion_candidates SET status='PROMOTED',stage='MONITORING' WHERE candidate_id=?", (c["candidate_id"],))
            eng.db.execute("INSERT INTO fusion_candidate_events(candidate_id,at_ms,stage,verdict,evidence_class,body) VALUES(?,?,?,?,?,?)", (c["candidate_id"], now, "PROMOTION_OR_REJECTION", "PROMOTED", "INDEPENDENTLY_VALIDATED", dump(body)))
            RC.mark_used(eng, c["candidate_id"], now)
            actions.append((c["candidate_id"], "PROMOTED"))
        elif concl in ("FUSION_UNDERPERFORMING", "COMPARABLE") and body["matched"] >= lr["shadow_min_matched"] and body["matched"] >= eng.proto["evaluation"]["min_matched_for_conclusion"]:
            eng.db.execute("INSERT INTO fusion_reviews(at_ms,subject,versus,window,conclusion,body) VALUES(?,?,?,?,?,?)", (now, pf, primary, "MATCHED_SINCE_START", "REJECTED", dump(body)))
            eng.db.execute("INSERT INTO fusion_policy_events(policy_id,at_ms,event,detail) VALUES(?,?,?,?)", (c["policy_id"], now, "REJECTED", concl))
            eng.db.execute("UPDATE fusion_candidates SET status='REJECTED',stage='PROMOTION_OR_REJECTION' WHERE candidate_id=?", (c["candidate_id"],))
            eng.db.execute("INSERT INTO fusion_candidate_events(candidate_id,at_ms,stage,verdict,evidence_class,body) VALUES(?,?,?,?,?,?)", (c["candidate_id"], now, "PROMOTION_OR_REJECTION", "REJECTED", "INDEPENDENTLY_VALIDATED", dump(body)))
            actions.append((c["candidate_id"], "REJECTED"))
    # 3. monitor and roll back a promoted primary that is now worse than its predecessor
    prev = eng.meta("previous_primary_portfolio_id")
    if prev and primary != prev:
        rep = reports.get(("MATCHED_SINCE_START", primary, prev))
        if rep and rep["conclusion"] == "FUSION_UNDERPERFORMING" and rep["body"]["matched"] >= lr["rollback_min_matched"]:
            eng.db.execute("INSERT INTO fusion_reviews(at_ms,subject,versus,window,conclusion,body) VALUES(?,?,?,?,?,?)", (now, primary, prev, "MATCHED_SINCE_START", "ROLLED_BACK", dump(rep["body"])))
            eng.set_meta("primary_portfolio_id", prev)
            eng.set_meta("previous_primary_portfolio_id", None)
            pol = eng.db.execute("SELECT policy_id FROM fusion_portfolios WHERE portfolio_id=?", (primary,)).fetchone()[0]
            eng.db.execute("INSERT INTO fusion_policy_events(policy_id,at_ms,event,detail) VALUES(?,?,?,?)", (pol, now, "ROLLED_BACK", f"worse than {prev} over {rep['body']['matched']} matched decisions"))
            eng.db.execute("UPDATE fusion_candidates SET status='ROLLED_BACK',stage='MONITORING' WHERE policy_id=?", (pol,))
            cand = eng.db.execute("SELECT candidate_id FROM fusion_candidates WHERE policy_id=?", (pol,)).fetchone()
            if cand:
                eng.db.execute("INSERT INTO fusion_candidate_events(candidate_id,at_ms,stage,verdict,evidence_class,body) VALUES(?,?,?,?,?,?)", (cand[0], now, "MONITORING", "ROLLED_BACK", "INDEPENDENTLY_VALIDATED", dump(rep["body"])))
            actions.append((primary, "ROLLED_BACK"))
    CR.sync_proposals(eng, now, reports)
    return actions


def start_proposals(eng, now, actions):
    """One accepted proposal per run becomes a challenger candidate. Exactly the proposed numeric change, nothing else; screened like any other candidate."""
    lr = eng.proto["learning"]
    active = eng.db.execute("SELECT count(*) FROM fusion_candidates WHERE status='ACTIVE'").fetchone()[0]
    if active >= lr["max_challengers"]:
        return
    for prop_id, canon in CR.accepted_unstarted(eng):
        parent, base = CR.current_params(eng)
        changes = canon["changes"]
        if any(CR.current_value(base, k) is None or abs(CR.current_value(base, k) - a) > 1e-9 for k, (a, b) in changes.items()):
            CR.event(eng.db, now, prop_id, "INCOMPATIBLE", "the parent policy changed between acceptance and the start of the experiment")
            continue
        new = dict(base)
        for k, (a, b) in changes.items():
            new[k] = round(b, 6)
        if eng.db.execute("SELECT 1 FROM fusion_policies WHERE params=?", (dump(new),)).fetchone():
            CR.event(eng.db, now, prop_id, "DUPLICATE", "an identical policy already exists")
            continue
        n = eng.db.execute("SELECT count(*) FROM fusion_candidates").fetchone()[0] + 1
        cid, pid = f"cand-{n:03d}", f"challenger-{n:03d}@1"
        hyp = f"PROPOSAL:{prop_id}"
        eng.register_policy(pid, new, parent=parent, note=f"bounded experiment from correction proposal {prop_id}")
        CR.event(eng.db, now, prop_id, "BACKTESTING", None, dict(candidate_id=cid, change=changes))
        verdict, info = historical_and_walk_forward(eng, new, base)
        eng.db.execute("INSERT INTO fusion_candidates VALUES(?,?,?,?,?,?,?,?,?)", (cid, pid, parent, dump(changes), hyp, now, "HISTORICAL_SCREEN", "ACTIVE", None))
        eng.db.execute("INSERT OR IGNORE INTO fusion_candidate_origin VALUES(?,?,?,?)", (cid, "PROPOSAL", prop_id, now))
        eng.db.execute("INSERT INTO fusion_candidate_events(candidate_id,at_ms,stage,verdict,evidence_class,body) VALUES(?,?,?,?,?,?)", (cid, now, "HISTORICAL_SCREEN", verdict, "BACKTEST", dump(info)))
        if verdict == "FAILED":
            eng.db.execute("UPDATE fusion_candidates SET status='REJECTED' WHERE candidate_id=?", (cid,))
            eng.db.execute("INSERT INTO fusion_policy_events(policy_id,at_ms,event,detail) VALUES(?,?,?,?)", (pid, now, "REJECTED", "historical screen or walk-forward failed"))
            eng.db.execute("INSERT INTO fusion_candidate_events(candidate_id,at_ms,stage,verdict,evidence_class,body) VALUES(?,?,?,?,?,?)", (cid, now, "PROMOTION_OR_REJECTION", "REJECTED", "WALK_FORWARD", dump(dict(reason="HISTORICAL_OR_WALK_FORWARD_FAILED"))))
            actions.append((cid, "REJECTED_HISTORICAL"))
        else:
            eng.db.execute("INSERT INTO fusion_candidate_events(candidate_id,at_ms,stage,verdict,evidence_class,body) VALUES(?,?,?,?,?,?)", (cid, now, "WALK_FORWARD", verdict, "WALK_FORWARD", dump(info)))
            pf = "fusion-challenger-" + cid.split("-")[1]
            eng.add_portfolio(pf, "CHALLENGER", pid, f"prospective shadow of {cid}")
            eng.db.execute("INSERT INTO fusion_candidate_events(candidate_id,at_ms,stage,verdict,evidence_class,body) VALUES(?,?,?,?,?,?)", (cid, now, "PROSPECTIVE_SHADOW", "STARTED", "PROSPECTIVE_SHADOW", dump(dict(portfolio=pf))))
            actions.append((cid, "SHADOW_STARTED"))
        break


def run(eng, now):
    if eng.sim is None:
        eng.incident("simulation_unavailable", "analysis", eng.sim_error or "unknown")
        return dict(status="UNAVAILABLE")
    out = {}
    with closing(cv.ro(eng.paths.central_ledger)) as ledger, eng.sim.feeds(eng.paths.feed_db, eng.paths.books_db) as (feed, books):
        market = eng.sim.market(feed, books)
        with D.tx(eng.db):
            n, sims = attribute(eng, market, ledger, now, MAX_SIMS_PER_RUN - MAX_SIMS_PER_RUN // 4)
            out["attributed"] = n
            # abstentions are never starved by attribution: at least a quarter of the budget is reserved for them
            out["missed_checked"], out["missed_diagnostics"] = missed_opportunities(eng, market, now, MAX_SIMS_PER_RUN - sims)
            out["mistakes_added"] = mistakes(eng, now)
            out["mistakes_v2_added"] = CR.mistakes_v2(eng, now)
            out["proposals"] = CR.consume(eng, now)
            if eng.meta("brain_challenger_bridge_enabled", False):      # skills and abstention findings -> the same receiver the inbox uses: off by default
                import brain_bridge as BB
                out["brain_bridge"] = BB.run(eng, now)
            out["requests"] = RC.consume(eng, now)
            out["safety_rollbacks"] = RC.apply_rollbacks(eng, now)
            out["lifecycle"] = lifecycle(eng, now)
            if eng.meta("brain_learning_enabled", False):       # the Central Brain's reflection / accountability / skills loop: off by default, shadow-only, append-only
                import brain_learning as BL
                out["brain"] = BL.run(eng.db, eng.meta("primary_portfolio_id", "fusion-primary"), now, base_margin_usd=eng.proto["account"]["base_margin_usd"],
                                      resolver=lambda d: cv.resolve_directional(ledger, d, now))
    return out
