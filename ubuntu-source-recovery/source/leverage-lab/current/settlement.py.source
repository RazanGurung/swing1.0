"""Incremental, checkpointed settlement of registered scenarios through the shared position-specific simulator.

A scenario is settled once its horizon (plus a short grace) has passed, by `simulation.settlement.simulate` with Central's own fees, slippage, funding and liquidation applied to THAT
position's size and path. There is no proportional PnL scaling and no private simulator. Unresolved outcomes are retried until `unresolved_after_ms`; then they are recorded as
UNRESOLVED or MISSING_MARKET_DATA, never as zero. Each result is committed in its own small transaction, so an interruption loses at most the scenario in flight and a rerun never
settles anything twice (the result table is append-only with a primary key)."""
import json
import time

import database as D
from configuration import EVIDENCE, canonical

DOWNGRADE_FLAGS = {"PATH_COVERAGE_GAP", "AMBIGUOUS_STOP_TARGET_ORDER", "MULTI_TRANCHE_LIQUIDATION_BOUNDED"}
MISSING_FLAGS = {"ENTRY_QUOTE_UNAVAILABLE", "PATH_COVERAGE_GAP"}


def classify(r, margin):
    """Map a SimResult to (status, evidence, net, flags). Pure, so it is unit-tested directly."""
    flags = sorted(set(r.flags or []))
    if r.status in ("SETTLED", "LIQUIDATED"):
        if r.evidence in ("CONSERVATIVE_BOUNDED_ESTIMATE", "INCOMPLETE_EVIDENCE"):
            ev = "PARTIAL_EVIDENCE"
        elif r.approximate or DOWNGRADE_FLAGS & set(flags):
            ev = "POSITION_SPECIFIC_ESTIMATE"
        else:
            ev = "CONFIRMED_SIMULATION"
        net = r.net_pnl_usd
        if net is not None and net < -margin:
            net = -margin                          # isolated margin: the simulator sizes quantity from the fill price; a position never loses more than its reserved margin
            flags.append("CLIPPED_TO_RESERVED_MARGIN")
        return r.status, ev, net, flags
    if r.status == "NOT_FILLED":
        if "ENTRY_QUOTE_UNAVAILABLE" in flags:
            return "NOT_FILLED", "MISSING_MARKET_DATA", None, flags
        return "NOT_FILLED", "CONFIRMED_SIMULATION", 0.0, flags       # a real market outcome: the order could not be filled at that size
    return r.status, "UNRESOLVED", None, flags


def _spec_row(row):
    return json.loads(row["spec"])


def settle_due(eng, now, max_n=None, max_seconds=None):
    """Settle due scenarios, oldest first, within a scenario and time budget. Returns counts and backlog."""
    sim, db, proto = eng.sim, eng.db, eng.proto
    sp = proto["simulation"]
    max_n = max_n or sp["max_scenarios_per_run"]
    max_seconds = max_seconds or sp["max_seconds_per_run"]
    t0 = time.monotonic()
    done = retry = gave_up = 0
    rows = db.execute("""SELECT q.scenario_id,q.attempts,s.spec,s.margin_usd,o.opportunity_id,o.asset,o.entry_plan,o.exit_policy,o.horizon_ms,o.provenance
                         FROM leverage_settlement_queue q JOIN leverage_scenario_specs s ON s.scenario_id=q.scenario_id JOIN leverage_opportunities o ON o.opportunity_id=s.opportunity_id
                         WHERE q.state='PENDING' AND q.due_ms<=? ORDER BY q.attempts, q.due_ms, o.opportunity_id, q.scenario_id LIMIT ?""", (now, max_n)).fetchall()
    if not rows:
        return dict(settled=0, retried=0, gave_up=0, backlog=_backlog(db, now))
    with sim.feeds(eng.paths.feed_db, eng.paths.books_db) as (feed, books):
        from supplemental_marks import supplement
        added = supplement(feed, eng.paths.home, now)
        market = sim.market(feed, books, cached=True)
        for row in rows:
            if time.monotonic() - t0 > max_seconds:
                break
            try:
                spec = sim.spec(**_spec_row(row))
                plan = json.loads(row["entry_plan"])
                result = sim.settlement.simulate(spec, market, plan["tranches"], sim.rule(json.loads(row["exit_policy"])), row["horizon_ms"], now, provenance=("PROSPECTIVE" if row["provenance"] == "PROSPECTIVE_SHADOW" else "HISTORICAL_RECONSTRUCTION"))
                recovery_detail = None
                if result.status == "UNRESOLVED":
                    from recovery import recover
                    pair = recover(sim, eng.paths.home, row, spec, market, plan, result, now)
                    if pair:
                        result,recovery_detail = pair
            except Exception as e:                           # infrastructure fault: an incident, never a settlement; retried next run
                with D.tx(db):
                    D.incident(db, now, "settlement_failed", row["scenario_id"], f"{type(e).__name__}: {e}")
                    db.execute("UPDATE leverage_settlement_queue SET attempts=attempts+1,last_attempt_ms=? WHERE scenario_id=?", (now, row["scenario_id"]))
                retry += 1
                continue
            status, ev, net, flags = classify(result, row["margin_usd"])
            if recovery_detail:
                # An alternative entry or a post-exit receipt is diagnostic, never new prospective evidence.
                ev = "PARTIAL_EVIDENCE"
                flags = sorted(set(flags + [recovery_detail["method"]]))
            final = status in ("SETTLED", "LIQUIDATED", "NOT_FILLED") and ev != "MISSING_MARKET_DATA"
            if not final and status in ("UNRESOLVED", "OPEN", "NOT_FILLED"):
                if now - row["horizon_ms"] < sp["unresolved_after_ms"]:
                    with D.tx(db):
                        db.execute("UPDATE leverage_settlement_queue SET attempts=attempts+1,last_attempt_ms=? WHERE scenario_id=?", (now, row["scenario_id"]))
                    retry += 1
                    continue
                ev = "MISSING_MARKET_DATA" if (MISSING_FLAGS & set(flags) or ev == "MISSING_MARKET_DATA") else "UNRESOLVED"
                status = "UNRESOLVED" if status in ("OPEN",) else status
            with D.tx(db):
                db.execute("INSERT OR IGNORE INTO leverage_scenario_results VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (row["scenario_id"], status, ev, net, result.gross_pnl_usd, result.fees_usd, result.funding_usd, result.slippage_usd, result.entry_px, result.exit_px,
                            result.entry_ms, result.exit_ms, result.exit_reason, result.mfe_usd, result.mae_usd, 1 if result.liquidated else 0, canonical(sorted(set(flags))), now, 1,
                            canonical(dict(software=result.software, bounds=result.bounds, **({"recovery":recovery_detail} if recovery_detail else {})))))
                if result.liquidated:
                    db.execute("INSERT OR IGNORE INTO leverage_liquidations VALUES(?,?,?,?,?)", (row["scenario_id"], result.exit_ms, result.exit_px, net, canonical(dict(flags=flags))))
                if result.funding_usd is not None:
                    db.execute("INSERT OR IGNORE INTO leverage_funding_events VALUES(?,?,?)", (row["scenario_id"], result.funding_usd, None))
                db.execute("UPDATE leverage_settlement_queue SET state=?,attempts=attempts+1,last_attempt_ms=?,reason=? WHERE scenario_id=?",
                           ("DONE" if final else "GAVE_UP", now, recovery_detail["method"] if recovery_detail else (None if final else ev), row["scenario_id"]))
            done += 1
            gave_up += 0 if final else 1
    return dict(supplemental_snapshot_marks=added, settled=done, retried=retry, gave_up=gave_up, backlog=_backlog(db, now))


def _backlog(db, now):
    r = db.execute("SELECT COUNT(*) n, MIN(due_ms) oldest FROM leverage_settlement_queue WHERE state='PENDING' AND due_ms<=?", (now,)).fetchone()
    p = db.execute("SELECT COUNT(*) FROM leverage_settlement_queue WHERE state='PENDING' AND due_ms>?", (now,)).fetchone()[0]
    return dict(due=r["n"], oldest_due_ms=r["oldest"], not_yet_due=p, lag_ms=(now - r["oldest"]) if r["oldest"] else 0)
