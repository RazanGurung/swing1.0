"""Evaluation coverage and failure detection. A process that exited successfully is NOT healthy: health is judged on what it evaluated.

Coverage is measured against ELIGIBLE MATURED decisions only (outcomes that cannot exist yet are pending, not failures). Healthy periods with insufficient evidence are distinguished from
genuine operational failures, and each failure carries a precise diagnosis."""
import json
from collections import Counter

import sources as S
from configuration import B, FINAL, canonical, digest

STATUS_ORDER = ("REGISTERED", "AWAITING_OUTCOME", "AWAITING_EXECUTION_EVIDENCE", "READY_FOR_EVALUATION", "UNDER_EVALUATION", "EVALUATED", "PARTIALLY_EVALUATED", "UNRESOLVED", "EXCLUDED_WITH_REASON")


def per_engine(eng, now):
    rows = []
    groups = eng.db.execute("SELECT DISTINCT source_engine,portfolio_id FROM decision_reviews ORDER BY source_engine,portfolio_id").fetchall()
    for g in groups:
        eg, pf = g["source_engine"], g["portfolio_id"]
        q = lambda sql, *a: eng.db.execute(sql, (eg, pf) + a).fetchone()[0]
        base = "FROM decision_reviews r JOIN review_status s ON s.review_id=r.review_id WHERE r.source_engine=? AND r.portfolio_id=?"
        total = q("SELECT count(*) " + base)
        accepted = q("SELECT count(*) " + base + " AND r.action='TRADE'")
        matured = q("SELECT count(*) " + base + " AND s.matured_ms<=?", now)
        by = {st: q("SELECT count(*) " + base + " AND s.status=?", st) for st in STATUS_ORDER}
        ev_acc = q("SELECT count(*) " + base + " AND r.action='TRADE' AND s.status IN ('EVALUATED','PARTIALLY_EVALUATED')")
        ev_rej = q("SELECT count(*) " + base + " AND r.action='NO_TRADE' AND s.status='EVALUATED'")
        backlog = q("SELECT count(*) " + base + " AND s.matured_ms<=? AND s.status NOT IN ('EVALUATED','UNRESOLVED','EXCLUDED_WITH_REASON','PARTIALLY_EVALUATED')", now)
        oldest = eng.db.execute("SELECT min(r.target_ms) " + base.replace("WHERE", "WHERE s.matured_ms<=? AND s.status NOT IN ('EVALUATED','UNRESOLVED','EXCLUDED_WITH_REASON') AND"), (now, eg, pf)).fetchone()[0]
        last = eng.db.execute("SELECT max(e.evaluated_ms) FROM decision_evaluations e JOIN decision_reviews r ON r.review_id=e.review_id WHERE r.source_engine=? AND r.portfolio_id=?", (eg, pf)).fetchone()[0]
        reasons = Counter()
        for st, reason in eng.db.execute("SELECT s.status,s.reason " + base + " AND s.status NOT IN ('EVALUATED','REGISTERED','AWAITING_OUTCOME')", (eg, pf)):
            reasons[(st, (reason or "").split(":")[0][:60])] += 1
        missing = eng.db.execute("SELECT count(*) FROM outcome_links l JOIN decision_reviews r ON r.review_id=l.review_id WHERE r.source_engine=? AND r.portfolio_id=? AND l.status IN ('MISSING','UNRESOLVED','PENDING')", (eg, pf)).fetchone()[0]
        documented = by["EVALUATED"] + by["PARTIALLY_EVALUATED"] + by["UNRESOLVED"] + by["EXCLUDED_WITH_REASON"]
        rows.append(dict(engine=eg, portfolio=pf, eligible_total=total, accepted=accepted, rejected=total - accepted, matured=matured, pending_not_matured=total - matured,
                         evaluated_accepted=ev_acc, evaluated_rejected=ev_rej, unresolved=by["UNRESOLVED"], excluded=by["EXCLUDED_WITH_REASON"], partially=by["PARTIALLY_EVALUATED"],
                         awaiting_evidence=by["AWAITING_EXECUTION_EVIDENCE"], backlog=backlog, oldest_unevaluated_target_ms=oldest, last_evaluation_ms=last, missing_or_failed_alternatives=missing,
                         documented_rate=None if not matured else round(min(1.0, documented / matured), 4),
                         evaluated_rate=None if not matured else round((by["EVALUATED"] + by["PARTIALLY_EVALUATED"]) / matured, 4), by_status=by,
                         reasons=[dict(status=k[0], reason=k[1], n=v) for k, v in reasons.most_common(6)]))
    return rows


def _diagnose_zero(eng, now, cov):
    """Why evaluation produced nothing although eligible matured decisions exist."""
    d = []
    lat = S.leverage_latest_ms(eng.paths.leverage_db)
    reasons = Counter()
    for r in eng.db.execute("SELECT reason FROM review_status WHERE status='AWAITING_EXECUTION_EVIDENCE'"):
        reasons[(r[0] or "").split(":")[0]] += 1
    top = reasons.most_common(1)[0][0] if reasons else None
    if top == "LEVERAGE_OPPORTUNITY_NOT_REGISTERED":
        if lat is None:
            d.append(dict(code="LEVERAGE_ENGINE_NOT_PUBLISHING", detail="the leverage engine database is missing or has no opportunity at all; its observer has not run, so no alternative can be found"))
        elif now - lat > eng.proto["coverage"]["stale_source_ms"]:
            d.append(dict(code="STALE_SOURCE_SNAPSHOT", detail=f"the leverage engine last registered an opportunity {(now - lat) // 3_600_000} h ago"))
        else:
            d.append(dict(code="BROKEN_OPPORTUNITY_JOIN", detail="the leverage engine registers opportunities, but none for the (asset, slot) of these decisions: check slot numbering and its source selection"))
    elif top == "SCENARIO_NOT_YET_SETTLED":
        d.append(dict(code="SETTLEMENT_STALLED", detail="scenarios exist but are not being settled: the leverage engine's settlement lane is not progressing"))
    elif top in ("LEVERAGE_SOURCE_UNAVAILABLE",):
        d.append(dict(code="SOURCE_UNAVAILABLE", detail="the leverage database cannot be read"))
    elif top in ("NO_COMPARABLE_SCENARIO_REGISTERED", "NO_DIRECTION_FOR_COMPARISON"):
        d.append(dict(code="MISSING_COMPARABLE_SCENARIO", detail="the predeclared alternative is not in the registered scenario set (check the protocol's margin grid)"))
    elif top in ("POSITION_NOT_RECORDED", "SETTLEMENT_PENDING", "CENTRAL_ORDER_NOT_CLOSED"):
        d.append(dict(code="EXECUTION_EVIDENCE_PENDING", detail=top))
    return d, dict(reasons)


def waiting_blockers(eng, now):
    """What the reviews awaiting execution evidence are blocked on, independent of how many attempts were made. likely_permanent counts reviews whose evidence is a record the source never registered although
    the source kept publishing well after the decision: waiting will not produce it (it is still retried at a capped interval, and finalised at the give-up time)."""
    from evaluate import blocker_of
    by, combos, top, permanent = Counter(), set(), 0, 0
    lev, fus = S.leverage_latest_ms(eng.paths.leverage_db), S.fusion_latest_ms(eng.paths.fusion_db)
    for r in eng.db.execute("SELECT r.asset,r.target_ms,r.source_engine,s.reason,s.attempts FROM review_status s JOIN decision_reviews r ON r.review_id=s.review_id WHERE s.status='AWAITING_EXECUTION_EVIDENCE'"):
        klass = blocker_of(r["reason"])
        by[klass] += 1
        combos.add((r["asset"], r["target_ms"]))
        top = max(top, r["attempts"] or 0)
        latest = fus if (r["reason"] or "").startswith(("POSITION_NOT_RECORDED",)) else lev
        if klass == "MISSING_SOURCE_RECORD" and latest is not None and latest > r["target_ms"] + 2 * B:
            permanent += 1
    return dict(total=sum(by.values()), by_blocker=dict(by), asset_target_combinations=len(combos), max_attempts=top, likely_permanent=permanent)


def fusion_replay_backlog(eng, now):
    """Fusion's own abstention replay: matured NO_TRADE decisions of its primary portfolio that have no recorded counterfactual, and what its last analysis run reported."""
    n = 0
    try:
        with S.read_only(eng.paths.fusion_db) as db:
            attempts = [row[0] for row in db.execute("""SELECT (SELECT count(*) FROM fusion_counterfactuals u WHERE u.decision_id=d.decision_id AND u.kind='NO_TRADE_ALT_UNRESOLVED') FROM fusion_decisions d WHERE d.portfolio_id='fusion-primary' AND d.action='NO_TRADE' AND d.p_fused IS NOT NULL AND d.target_ms + ? <= ?
                              AND NOT EXISTS(SELECT 1 FROM fusion_counterfactuals c WHERE c.decision_id=d.decision_id AND c.kind='NO_TRADE_ALT')""", (2 * B + 600000, now))]
    except Exception:
        return None
    task = S.fusion_task(eng.paths.fusion_db, "analysis")
    return dict(pending=attempts.count(0), retrying=sum(0<x<6 for x in attempts), exhausted=sum(x>=6 for x in attempts), last_analysis=task)


def health(eng, now, cov):
    p = eng.proto["coverage"]
    findings = []
    matured = sum(c["matured"] for c in cov)
    backlog = sum(c["backlog"] for c in cov)
    evaluated = sum(c["evaluated_accepted"] + c["evaluated_rejected"] for c in cov)
    total = sum(c["eligible_total"] for c in cov)
    last_runs = [dict(r) for r in eng.db.execute("SELECT status,eligible_matured,evaluated_now FROM de_runs WHERE mode='evaluate' AND status='COMPLETED' ORDER BY run_id DESC LIMIT ?", (p["zero_throughput_runs"],))]
    zero = len(last_runs) >= p["zero_throughput_runs"] and all((r["eligible_matured"] or 0) > 0 and (r["evaluated_now"] or 0) == 0 for r in last_runs)
    if zero:
        diag, reasons = _diagnose_zero(eng, now, cov)
        findings.append(dict(code="PERSISTENT_ZERO_EVALUATION", severity="DEGRADED", detail=f"{p['zero_throughput_runs']} consecutive completed runs evaluated nothing although {last_runs[0]['eligible_matured']} eligible matured decisions exist",
                             diagnosis=diag or [dict(code="UNDIAGNOSED", detail="see the status reasons")], reasons=reasons))
    if backlog and any(c["oldest_unevaluated_target_ms"] and now - (c["oldest_unevaluated_target_ms"] + 2 * B) > p["backlog_degraded_ms"] for c in cov):
        findings.append(dict(code="STALE_BACKLOG", severity="DEGRADED", detail="the oldest matured decision has waited more than the permitted time without an outcome or an explicit reason"))
    allstat = eng.db.execute("SELECT count(*) FROM review_status").fetchone()[0]
    if allstat != total:
        findings.append(dict(code="INCONSISTENT_TOTALS", severity="DEGRADED", detail=f"{total} reviews but {allstat} status rows"))
    bad_ts = eng.db.execute("SELECT count(*) FROM decision_reviews WHERE (source_engine='FUSION' AND target_ms != (slot+2)*?) OR (source_registered_ms IS NOT NULL AND decided_ms IS NOT NULL AND source_registered_ms < decided_ms - 1000)", (B,)).fetchone()[0]
    if bad_ts:
        findings.append(dict(code="INCORRECT_TIMESTAMP_ALIGNMENT", severity="DEGRADED", detail=f"{bad_ts} decisions have a target or registration time inconsistent with their slot or decision time"))
    unres = sum(c["unresolved"] for c in cov)
    if matured >= 5 and unres / matured >= 0.5:
        findings.append(dict(code="PERMANENT_UNRESOLVED_QUEUE", severity="DEGRADED", detail=f"{unres} of {matured} matured decisions are unresolved", diagnosis=_diagnose_zero(eng, now, cov)[0]))
    fl = S.fusion_latest_ms(eng.paths.fusion_db)
    if fl is not None and now - fl > p["stale_source_ms"] and eng.meta("fusion_seen_decisions", "0") != "0":
        findings.append(dict(code="STALE_SOURCE_SNAPSHOT", severity="WATCH", detail=f"Fusion registered its last decision {(now - fl) // 3_600_000} h ago"))
    fr = fusion_replay_backlog(eng, now)
    if fr and (fr["retrying"] or fr["exhausted"]):
        findings.append(dict(code="FUSION_ABSTENTION_REPLAY_UNRESOLVED", severity="DEGRADED" if fr["exhausted"] else "WATCH",
                             detail=f"Fusion attempted replays without a settled outcome. Awaiting retry {fr['retrying']}, retry limit reached {fr['exhausted']}."))
    if fr and fr["pending"] > 0:
        t = fr["last_analysis"] or {}
        ran = t.get("last_status") == "COMPLETED"
        findings.append(dict(code="FUSION_ABSTENTION_REPLAY_STALLED" if ran else "FUSION_ABSTENTION_REPLAY_PENDING", severity="DEGRADED" if ran else "WATCH",
                             detail=f"{fr['pending']} matured Fusion rejections have no counterfactual in Fusion's own analysis" + (f"; its last analysis completed ({(t.get('detail') or '')[:120]})" if ran else ""),
                             diagnosis=[dict(code="SEE_DECISION_EVALUATION", detail="this engine evaluates those rejections from the leverage engine's scenarios regardless")]))
    wb = waiting_blockers(eng, now)
    if wb["likely_permanent"]:
        findings.append(dict(code="EVIDENCE_LIKELY_PERMANENTLY_UNAVAILABLE", severity="WATCH", waiting=wb,
                             detail=f"{wb['likely_permanent']} of {wb['total']} reviews wait for a source record that was never registered although the source has published since; retries are capped and they are finalised as unresolved at the give-up time, never counted as evidence"))
    last_run = eng.db.execute("SELECT status FROM de_runs ORDER BY run_id DESC LIMIT 1").fetchone()
    if last_run and last_run["status"] == "FAILED":
        findings.append(dict(code="LAST_RUN_FAILED", severity="FAILED", detail="the most recent run of this engine failed; see incidents"))
    inc = eng.db.execute("SELECT count(*) FROM de_incidents WHERE klass='INTEGRITY'").fetchone()[0]
    if inc:
        findings.append(dict(code="INTEGRITY_INCIDENT", severity="FAILED", detail=f"{inc} integrity incident(s): a registered decision no longer matches its source"))
    try:
        import lineage
        findings.extend(lineage.findings(eng, now))
    except Exception as e:                                    # a lineage fault must never hide the coverage health
        findings.append(dict(code="LINEAGE_UNAVAILABLE", severity="WATCH", detail=f"{type(e).__name__}: {e}"[:200]))
    sev = [f["severity"] for f in findings]
    if "FAILED" in sev:
        state = "FAILED"
    elif "DEGRADED" in sev:
        state = "DEGRADED"
    elif matured == 0:
        state = "INSUFFICIENT_EVIDENCE_HEALTHY"
    elif findings:
        state = "WATCH"
    else:
        state = "HEALTHY"
    return dict(state=state, findings=findings, eligible_matured=matured, evaluated=evaluated, backlog=backlog, total_reviews=total,
                explanation={"INSUFFICIENT_EVIDENCE_HEALTHY": "no decision has matured yet: nothing can be evaluated and nothing is wrong", "HEALTHY": "all matured decisions have an outcome or an explicit reason",
                             "WATCH": "no failure, but a condition to watch", "DEGRADED": "the engine runs but is not evaluating what it should", "FAILED": "a run failed or an integrity incident exists"}[state])


def record(eng, now, cov):
    for c in cov:
        dg = digest(c)
        last = eng.db.execute("SELECT body_digest FROM evaluation_coverage WHERE engine=? ORDER BY at_ms DESC LIMIT 1", (c["engine"] + ":" + c["portfolio"],)).fetchone()
        if not last or last[0] != dg:
            eng.db.execute("INSERT OR IGNORE INTO evaluation_coverage VALUES(?,?,?,?)", (now, c["engine"] + ":" + c["portfolio"], dg, canonical(c)))
