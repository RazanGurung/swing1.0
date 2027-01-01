"""Atomic, versioned snapshots for the read-only dashboard API. Every file is rendered from this engine's own database (the heavy analyses store their results there), so one publication
is always internally consistent: all files share `snapshot_id` and `generated_at`, and `manifest.json` is written last.

Also writes the isolated RESEARCH INBOX: one versioned JSON per correction proposal for the existing, authorised challenger lifecycle. Nothing here writes into another engine."""
import json
import math
import os
from collections import Counter, defaultdict

import coverage as COV
import sources as S
import thresholds as TH
from configuration import BANNER, MODE, SCHEMA, SOFTWARE_VERSION, B, canonical, digest

FRESH_MS = 6 * 3_600_000
NOTE = "Descriptive evaluation of recorded decisions and their settled alternatives. A single outcome establishes neither skill nor luck; only the independent assessments say so."
MAX_ITEMS = 300
MAX_DETAIL = 120


def iso(ms):
    import datetime as dt
    return None if ms is None else dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _j(raw, default=None):
    try:
        return json.loads(raw) if raw else default
    except (TypeError, ValueError):
        return default


def _write(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(doc, allow_nan=False, separators=(",", ":")), encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def _clean(o):
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


LATEST = """JOIN (SELECT review_id, max(rev) m FROM decision_evaluations GROUP BY review_id) x ON x.review_id=e.review_id AND x.m=e.rev"""


def decisions(eng, limit=MAX_ITEMS):
    rows = eng.db.execute(f"""SELECT r.review_id,r.source_engine,r.portfolio_id,r.policy_id,r.asset,r.slot,r.target_ms,r.action,r.side,r.leverage,r.margin_usd,r.first_reason,r.provenance,r.regime,
                              s.status,s.reason,e.financial_outcome,e.alt_outcome,e.quality,e.learning_disposition,e.realized_net_usd,e.alt_net_usd,e.evidence_provenance,e.rev
                              FROM decision_reviews r JOIN review_status s ON s.review_id=r.review_id LEFT JOIN decision_evaluations e ON e.review_id=r.review_id
                              AND e.rev=(SELECT max(rev) FROM decision_evaluations WHERE review_id=r.review_id) ORDER BY r.target_ms DESC, r.asset LIMIT ?""", (limit,)).fetchall()
    return [dict(r) for r in rows]


def matrix(eng):
    out = defaultdict(int)
    for r in eng.db.execute(f"SELECT e.financial_outcome f,e.quality q,count(*) n FROM decision_evaluations e {LATEST} GROUP BY 1,2"):
        out[f"{r['f']}|{r['q']}"] = r["n"]
    return dict(out)


def revision_counts(eng):
    """Raw revisions against what they say: a revision that repeats an earlier content (ignoring its time and number) is redundant. Evidence is counted per decision, never per revision."""
    import evaluate as EVAL
    from configuration import digest
    seen, raw = {}, 0
    for r in eng.db.execute(f"SELECT review_id,{','.join(EVAL._EV_COLS)} FROM decision_evaluations"):
        raw += 1
        seen.setdefault(r["review_id"], set()).add(digest([r[c] for c in EVAL._EV_COLS]))
    distinct = sum(len(v) for v in seen.values())
    return dict(raw_records=raw, unique_decisions=len(seen), distinct_contents=distinct, redundant_revisions=raw - distinct,
                note="evaluation revisions are counted per decision; a repeat of an earlier content is redundant and carries no additional evidence")


def summary(eng, now, cov, hl):
    q = lambda sql, *a: eng.db.execute(sql, a).fetchone()[0]
    fin = {r["f"]: r["n"] for r in eng.db.execute(f"SELECT e.financial_outcome f,count(*) n FROM decision_evaluations e {LATEST} GROUP BY 1")}
    return dict(software=SOFTWARE_VERSION, protocol=eng.proto["protocol"], max_leverage=20, total_decisions=q("SELECT count(*) FROM decision_reviews"), accepted=q("SELECT count(*) FROM decision_reviews WHERE action='TRADE'"),
                rejected=q("SELECT count(*) FROM decision_reviews WHERE action='NO_TRADE'"), profitable_trades=fin.get("PROFIT", 0), losing_trades=fin.get("LOSS", 0), break_even=fin.get("BREAK_EVEN", 0),
                avoided_losses=fin.get("AVOIDED_LOSS", 0), missed_profits=fin.get("MISSED_PROFIT", 0), unresolved=q("SELECT count(*) FROM review_status WHERE status='UNRESOLVED'"),
                excluded=q("SELECT count(*) FROM review_status WHERE status='EXCLUDED_WITH_REASON'"), pending_not_matured=q("SELECT count(*) FROM review_status WHERE matured_ms>?", now),
                awaiting_evidence=q("SELECT count(*) FROM review_status WHERE status='AWAITING_EXECUTION_EVIDENCE'"), health=hl["state"], health_explanation=hl["explanation"],
                coverage=[dict(engine=c["engine"], portfolio=c["portfolio"], matured=c["matured"], evaluated_rate=c["evaluated_rate"], documented_rate=c["documented_rate"], backlog=c["backlog"]) for c in cov],
                outcome_matrix=matrix(eng), matrix_axes=dict(financial=["PROFIT", "LOSS", "BREAK_EVEN", "MISSED_PROFIT", "AVOIDED_LOSS", "UNRESOLVED"],
                                                            quality=["SUPPORTED_BY_AVAILABLE_EVIDENCE", "QUESTIONABLE", "PROCESS_VIOLATION", "RECURRING_WEAKNESS", "INSUFFICIENT_EVIDENCE"]),
                latest_review_ms=q("SELECT max(evaluated_ms) FROM decision_evaluations"), evaluation_records=revision_counts(eng), explanation="Two independent dimensions: what happened financially, and whether the decision was supported by the evidence available when it was made.")


def abstentions(eng, now):
    ab = [dict(r) for r in eng.db.execute(f"""SELECT r.review_id,r.source_engine,r.portfolio_id,r.asset,r.slot,r.target_ms,r.regime,r.first_reason,r.provenance,e.financial_outcome,e.alt_outcome,e.alt_net_usd,e.hindsight_net_usd,
                                               e.quality,e.evidence_provenance,(SELECT condition FROM abstention_conditions c WHERE c.review_id=r.review_id AND c.role='FIRST_STOP') first_stop,
                                               (SELECT count(*) FROM abstention_conditions c WHERE c.review_id=r.review_id AND c.blocking=1) n_blocking
                                        FROM decision_reviews r JOIN decision_evaluations e ON e.review_id=r.review_id {LATEST} WHERE r.action='NO_TRADE' AND r.portfolio_id IN ('fusion-primary','central')""")]
    total = eng.db.execute("SELECT count(*) FROM decision_reviews WHERE action='NO_TRADE' AND portfolio_id IN ('fusion-primary','central')").fetchone()[0]
    allr = eng.db.execute("SELECT count(*) FROM decision_reviews WHERE portfolio_id IN ('fusion-primary','central')").fetchone()[0]
    ev = [a for a in ab if a["alt_net_usd"] is not None]
    reason = Counter(a["first_stop"] or "UNKNOWN" for a in ab)
    all_reason = Counter((r[0] or "UNKNOWN") for r in eng.db.execute("SELECT first_reason FROM decision_reviews WHERE action='NO_TRADE' AND portfolio_id IN ('fusion-primary','central')"))
    combos = Counter(tuple(sorted(c[0] for c in eng.db.execute("SELECT condition FROM abstention_conditions WHERE review_id=? AND blocking=1", (a["review_id"],)))) for a in ab)
    n_multi = sum(1 for a in ab if a["n_blocking"] >= 2)
    by_asset, by_regime = defaultdict(lambda: dict(n=0, avoided_usd=0.0, missed_usd=0.0, missed=0, avoided=0)), defaultdict(lambda: dict(n=0, avoided_usd=0.0, missed_usd=0.0, missed=0, avoided=0))
    for a in ev:
        for d, k in ((by_asset, a["asset"]), (by_regime, a["regime"] or "unknown")):
            d[k]["n"] += 1
            if a["alt_net_usd"] > 0 and a["financial_outcome"] == "MISSED_PROFIT":
                d[k]["missed"] += 1
                d[k]["missed_usd"] += a["alt_net_usd"]
            if a["alt_net_usd"] < 0 and a["financial_outcome"] == "AVOIDED_LOSS":
                d[k]["avoided"] += 1
                d[k]["avoided_usd"] += -a["alt_net_usd"]
    miss = [a for a in ev if a["financial_outcome"] == "MISSED_PROFIT"]
    av = [a for a in ev if a["financial_outcome"] == "AVOIDED_LOSS"]
    cap_short = [a for a in ab if a["first_stop"] == "INSUFFICIENT_CAPITAL" and a["alt_net_usd"] and a["alt_net_usd"] > 0]
    cons = _j(eng.meta("conservatism", "[]"), [])
    th = TH.latest(eng)
    return dict(abstention_rate=None if not allr else round(total / allr, 4), abstentions=total, evaluated=len(ev), pct_would_have_profited=None if not ev else round(len(miss) / len(ev), 4),
                pct_would_have_lost=None if not ev else round(len(av) / len(ev), 4), avoided_losses_usd=round(sum(-a["alt_net_usd"] for a in av), 4), missed_profits_usd=round(sum(a["alt_net_usd"] for a in miss), 4),
                net_value_of_abstention_usd=round(sum(-a["alt_net_usd"] for a in av) - sum(a["alt_net_usd"] for a in miss), 4), capital_preserved_usd=round(sum(-a["alt_net_usd"] for a in av), 4),
                capital_idle_unnecessarily_usd=round(sum(a["alt_net_usd"] for a in miss), 4), missed_due_to_capital=len(cap_short),
                hindsight_optimal=dict(total_usd=round(sum(a["hindsight_net_usd"] for a in ab if a["hindsight_net_usd"] is not None and a["hindsight_net_usd"] > 0), 4), note="HINDSIGHT ONLY: the best settled scenario of each opportunity; not an achievable policy and not the estimate of missed profit"),
                primary_estimate=dict(alternative=eng.proto["alternatives"]["primary"], note="every figure above uses the predeclared original-direction 1x alternative"),
                rejection_reasons=[dict(reason=k, n=v) for k, v in all_reason.most_common()], first_stop_of_evaluated=[dict(reason=k, n=v) for k, v in reason.most_common()],
                overlapping_blocking=dict(multiple=n_multi, evaluated=len(ab), combinations=[dict(conditions=list(k), n=v) for k, v in combos.most_common(8)],
                                          note="when several conditions would independently block the trade, relaxing the first-stop alone changes nothing"),
                by_asset={k: dict(v, avoided_usd=round(v["avoided_usd"], 4), missed_usd=round(v["missed_usd"], 4)) for k, v in by_asset.items()},
                by_regime={k: dict(v, avoided_usd=round(v["avoided_usd"], 4), missed_usd=round(v["missed_usd"], 4)) for k, v in by_regime.items()},
                conservatism=cons, threshold_sensitivity=[dict(candidate=t["candidate"], participation=t["participation"], net_vs_incumbent_usd=t["net_vs_incumbent_usd"], conclusion=t["assessment"]["conclusion"], no_effect=t["no_effect"], research_only=t["research_only"])
                                                         for t in th], cost_accuracy=cost_accuracy(eng),
                links=dict(leverage_scenarios="/api/research/leverage/opportunity/<opportunity id>", trade_replay="/api/research/leverage/trade-replay/<opportunity id>"),
                incomplete_evidence=dict(unavailable=len(ab) - len(ev), note="rejections whose alternative is pending, unresolved or unregistered are not in these totals"))


def cost_accuracy(eng):
    """Estimated cost (the pipeline's) against realised fees, slippage and funding of executed Fusion trades, per unit notional."""
    rows = eng.db.execute("""SELECT r.source_decision_id FROM decision_reviews r JOIN decision_evaluations e ON e.review_id=r.review_id WHERE r.action='TRADE' AND r.portfolio_id='fusion-primary' AND r.source_engine='FUSION' GROUP BY r.review_id""").fetchall()
    if not rows:
        return dict(n=0, note="no executed Fusion trade has been evaluated yet")
    try:
        st = S.fusion_stage_data(eng.paths.fusion_db, [r[0] for r in rows])
        diffs = []
        for (did,) in rows:
            res = S.fusion_result(eng.paths.fusion_db, did)
            ev = (st.get(did) or {}).get("ev") or {}
            c = (ev.get("data") or {}).get("cost")
            if res.get("has_result") and c is not None and res.get("leverage") and res.get("margin_usd"):
                notional = res["leverage"] * res["margin_usd"]
                realised = -((res.get("fees_usd") or 0) + (res.get("slippage_usd") or 0) + min(res.get("funding_usd") or 0, 0)) / notional if (res.get("fees_usd") is not None) else None
                if realised is not None:
                    diffs.append(c - abs(realised))
        if not diffs:
            return dict(n=0, note="no executed trade with both an estimate and a realised cost")
        return dict(n=len(diffs), mean_estimated_minus_realised_per_notional=round(sum(diffs) / len(diffs), 6), note="positive: the estimate was larger than the realised cost. A recurring positive bias would mean costs are overestimated.")
    except S.Unavailable:
        return dict(n=0, note="Fusion database unavailable")


def patterns_doc(eng):
    items = []
    for p in eng.db.execute("SELECT * FROM patterns ORDER BY kind,state,independent_count DESC,key"):
        d = dict(p)
        d["body"] = _j(d["body"], {})
        d["events"] = [dict(e) for e in eng.db.execute("SELECT at_ms,state,occurrence_count,independent_count,impact_usd,conclusion,note FROM pattern_events WHERE pattern_id=? ORDER BY event_id DESC LIMIT 8", (p["pattern_id"],))]
        items.append(d)
    by = Counter((i["kind"], i["state"]) for i in items)
    return dict(items=items[:MAX_ITEMS], counts=[dict(kind=k[0], state=k[1], n=v) for k, v in by.items()],
                states=["OBSERVATION", "RECURRING", "CANDIDATE_EXPLANATION", "VALIDATED", "RETAINED", "RETIRED"],
                note="An observation is a single review. A pattern needs at least the protocol's number of independent opportunities. A validated finding needs the independent assessment; success is never reinforced automatically.")


def questions_doc(eng):
    qs = []
    for q in eng.db.execute("SELECT * FROM research_questions ORDER BY created_ms DESC LIMIT ?", (MAX_ITEMS,)):
        d = dict(q)
        d["body"] = _j(d["body"], {})
        d["proposals"] = [dict(p, changes=_j(p["changes"], {}), body=None) for p in eng.db.execute("SELECT proposal_id,target_engine,family,changes,within_bounds,status,experiment_id FROM correction_proposals WHERE question_id=?", (q["question_id"],))]
        qs.append(d)
    return dict(items=qs, counts=[dict(status=r["status"], n=r["n"]) for r in eng.db.execute("SELECT status,count(*) n FROM research_questions GROUP BY 1")],
                inbox=dict(folder="research-inbox", note="proposals wait here for the existing authorised challenger lifecycle; nothing was submitted to any other engine"))


def lineage_doc(eng):
    import lineage
    items = []
    for r in eng.db.execute("SELECT proposal_id,question_id,target_engine,family,changes,within_bounds,created_ms FROM correction_proposals ORDER BY created_ms DESC LIMIT ?", (MAX_ITEMS,)):
        led = lineage.ledger(eng, r["proposal_id"])
        st = lineage.current_state(eng.db, r["proposal_id"])
        items.append(dict(proposal_id=r["proposal_id"], question_id=r["question_id"], target_engine=r["target_engine"], family=r["family"], changes=_j(r["changes"], {}), within_bounds=bool(r["within_bounds"]),
                          created_ms=r["created_ms"], state=st, standing=lineage.standing(st) if st else None, states=led["states"], links=led["links"],
                          explicit_links=sum(1 for l in led["links"] if l["basis"] == "EXPLICIT"), inferred_links=sum(1 for l in led["links"] if l["basis"] == "INFERRED_ASSOCIATION"),
                          chain=lineage.chain(eng, r["proposal_id"])))
    rcs = [dict(question_id=r["question_id"], at_ms=r["at_ms"], analysis=_j(r["body"], {})) for r in eng.db.execute("SELECT question_id,at_ms,body FROM root_cause_analyses ORDER BY analysis_id DESC LIMIT 30")]
    counts = {r[0]: r[1] for r in eng.db.execute("SELECT classification,count(*) FROM (SELECT subject_id,classification FROM improvement_classifications WHERE class_id IN (SELECT max(class_id) FROM improvement_classifications GROUP BY subject_id)) GROUP BY classification")}
    return dict(items=items, chain_stages=lineage.CHAIN_STAGES, states=lineage.STATES, transitions={k: sorted(v) for k, v in lineage.TRANSITIONS.items()}, standing_counts=counts, root_causes=rcs,
                verified_autonomous_corrections=lineage.verified_autonomous_corrections(eng), policy=lineage.POLICY,
                note="A link is EXPLICIT when both engines store the same identifier. INFERRED_ASSOCIATION is a plausibility match, is shown for transparency and is never counted as a verified autonomous correction.")


def evolution_doc(eng):
    stages = ["OBSERVATION", "DECISION_REVIEW", "RECURRING_PATTERN", "RESEARCH_QUESTION", "IMPROVEMENT_HYPOTHESIS", "CANDIDATE_POLICY", "HISTORICAL_SCREENING", "WALK_FORWARD_VALIDATION",
              "PROSPECTIVE_SHADOW_TEST", "INDEPENDENT_REVIEW", "RETAIN_OR_REJECT", "MONITOR_OR_ROLLBACK"]
    q = lambda sql: eng.db.execute(sql).fetchone()[0]
    counts = {"OBSERVATION": q("SELECT count(*) FROM decision_reviews"), "DECISION_REVIEW": q("SELECT count(DISTINCT review_id) FROM decision_evaluations"),
              "RECURRING_PATTERN": q("SELECT count(*) FROM patterns WHERE state!='OBSERVATION'"), "RESEARCH_QUESTION": q("SELECT count(*) FROM research_questions"),
              "IMPROVEMENT_HYPOTHESIS": q("SELECT count(*) FROM correction_proposals"), "CANDIDATE_POLICY": q("SELECT count(*) FROM improvement_events WHERE subject_kind IN ('CANDIDATE','CHALLENGER') AND event='PROPOSED'")}
    ev = [dict(r) for r in eng.db.execute("SELECT at_ms,engine,subject_kind,subject_id,event,provenance,detail FROM improvement_events ORDER BY at_ms DESC, event_id DESC LIMIT 150")]
    return dict(stages=[dict(stage=s, count=counts.get(s)) for s in stages], timeline=ev, provenance=[dict(provenance=r["provenance"], n=r["n"]) for r in eng.db.execute("SELECT provenance,count(*) n FROM improvement_events GROUP BY 1")],
                note="Counts for the validation stages (screening, walk-forward, shadow, review) are read from the existing engines' own lifecycle events in the timeline; this engine does not duplicate them.")


def detail_docs(eng, now):
    out = {}
    for r in eng.db.execute("SELECT * FROM decision_reviews ORDER BY first_seen_ms DESC, review_id LIMIT ?", (MAX_DETAIL,)).fetchall():
        rid = r["review_id"]
        evs = [dict(e, root_causes=_j(e["root_causes"], []), supporting=_j(e["supporting"], {}), limitations=_j(e["limitations"], [])) for e in eng.db.execute("SELECT * FROM decision_evaluations WHERE review_id=? ORDER BY rev", (rid,))]
        st = eng.db.execute("SELECT status,reason,attempts,matured_ms FROM review_status WHERE review_id=?", (rid,)).fetchone()
        opp = eng.db.execute("SELECT opportunity_id FROM outcome_links WHERE review_id=? AND opportunity_id IS NOT NULL LIMIT 1", (rid,)).fetchone()
        out[rid] = dict(decision=dict(r, times=_j(r["times"], {}), refs=_j(r["refs"], {})), status=dict(st) if st else None,
                        conditions=[dict(c, detail=_j(c["detail"], {})) for c in eng.db.execute("SELECT condition,role,blocking,detail FROM abstention_conditions WHERE review_id=?", (rid,))],
                        evaluations=evs, links=[dict(l) for l in eng.db.execute("SELECT rev,alt_name,opportunity_id,scenario_id,evidence_class,net_pnl_usd,status,reason FROM outcome_links WHERE review_id=? ORDER BY rev,alt_name", (rid,))],
                        patterns=[dict(p) for p in eng.db.execute("SELECT p.pattern_id,p.kind,p.key,p.state FROM pattern_members m JOIN patterns p ON p.pattern_id=m.pattern_id WHERE m.review_id=?", (rid,))],
                        questions=[q[0] for q in eng.db.execute("SELECT DISTINCT q.question_id FROM research_questions q JOIN pattern_members m ON m.pattern_id=q.pattern_id WHERE m.review_id=?", (rid,))],
                        existing_replays=dict(leverage_opportunity=opp[0] if opp else None, fusion_decision=r["source_decision_id"] if r["source_engine"] == "FUSION" else None))
    return out


def health_doc(eng, now, cov, hl):
    runs = [dict(r) for r in eng.db.execute("SELECT started_ms,finished_ms,status,mode,trigger_source,software,eligible_matured,evaluated_now,summary FROM de_runs ORDER BY run_id DESC LIMIT 30")]
    inc = [dict(r) for r in eng.db.execute("SELECT at_ms,kind,ref,detail,klass FROM de_incidents ORDER BY incident_id DESC LIMIT 40")]
    tasks = {r["task"]: dict(r) for r in eng.db.execute("SELECT * FROM de_tasks")}
    sources = {r["source"]: dict(r) for r in eng.db.execute("SELECT * FROM de_source_health")}
    return dict(health=hl, coverage=cov, runs=runs, incidents=inc, tasks=tasks, sources=sources, software=SOFTWARE_VERSION, protocol_sha=eng.proto["_sha256"][:16],
                database_bytes=(eng.paths.db.stat().st_size if eng.paths.db.exists() else None))


def legacy_inbox(eng, now, out):
    """Inbox version 1, as the deployed release published it. Recovered from the Ubuntu release 493692d-lineage-inbox1 (reference copy in the recovery branch) and kept for consumers that have not
    migrated to version 2. Used only while the operator marker configuration/keep-inbox-v1 exists. The lineage publication is a separate file and is not affected."""
    n = 0
    for p in eng.db.execute("SELECT cp.*,q.body qbody FROM correction_proposals cp JOIN research_questions q ON q.question_id=cp.question_id WHERE cp.status IN ('PROPOSED','RESEARCH_ONLY') ORDER BY cp.created_ms"):
        doc = dict(inbox_version=1, proposal_id=p["proposal_id"], created_ms=p["created_ms"], target_engine=p["target_engine"], family=p["family"], changes=_j(p["changes"], {}), within_authorised_bounds=bool(p["within_bounds"]),
                   status="RESEARCH_ONLY_OUTSIDE_BOUNDS" if p["status"] == "RESEARCH_ONLY" else "PROPOSED", question=_j(p["qbody"], {}), authority="none: a proposal only; promotion belongs to the target engine's own validated lifecycle",
                   max_leverage=20)
        _write(out / "research-inbox" / f"{p['proposal_id']}.json", doc)
        n += 1
    return n


def inbox(eng, now, out):
    if (eng.paths.root / "configuration" / "keep-inbox-v1").exists():   # compatibility marker: publish version 1 only, exactly as the deployed release does, until every consumer has migrated
        return legacy_inbox(eng, now, out)
    n = 0
    for p in eng.db.execute("SELECT cp.*,q.body qbody FROM correction_proposals cp JOIN research_questions q ON q.question_id=cp.question_id WHERE cp.status IN ('PROPOSED','RESEARCH_ONLY') ORDER BY cp.created_ms"):
        qb = _j(p["qbody"], {})
        pat = qb.get("recurring_pattern") or {}
        key = str(pat.get("key") or "")
        created = p["created_ms"]
        doc = dict(inbox_version=2, proposal_id=p["proposal_id"], created_ms=created, expires_ms=created + int(qb.get("expires_after_days", 60)) * 86_400_000, target_engine=p["target_engine"], family=p["family"],
                   changes=_j(p["changes"], {}), within_authorised_bounds=bool(p["within_bounds"]),
                   status="RESEARCH_ONLY_OUTSIDE_BOUNDS" if p["status"] == "RESEARCH_ONLY" else "PROPOSED", question=qb, authority="none: a proposal only; promotion belongs to the target engine's own validated lifecycle",
                   max_leverage=20,
                   # version 2: everything a consumer needs to judge transferability and to build its own acceptance test
                   source_engine=(key.split("|")[-1] if "|" in key else "UNKNOWN").upper(), diagnosis=str(qb.get("kind") or ""), question_id=p["question_id"],
                   hypothesis=qb.get("proposed_explanation"), expected_mechanism=qb.get("proposed_explanation"), independent_opportunities=pat.get("independent"),
                   evidence_digest=eng.db.execute("SELECT evidence_digest FROM research_questions WHERE question_id=?", (p["question_id"],)).fetchone()[0],
                   acceptance_criteria=qb.get("required_evidence"), validation_protocol=qb.get("validation_protocol"),
                   invalidation_criteria="the consumer's own decision-path analysis shows the change alters none of its recorded decisions, or the independent evaluation reports no improvement",
                   risk_constraints=dict(max_leverage=20, bounded_step=True, shadow_only=True), protocol=eng.proto["protocol"], protocol_sha=eng.proto["_sha256"][:16], provenance="AUTONOMOUS_LEARNING")
        _write(out / "research-inbox" / f"{p['proposal_id']}.json", doc)
        n += 1
    return n


def run(eng, now):
    out = eng.paths.publish
    cov = COV.per_engine(eng, now)
    hl = COV.health(eng, now, cov)
    ver = _j(eng.meta("verification", "null"), None)
    sid = digest([now, eng.db.execute("SELECT count(*) FROM decision_evaluations").fetchone()[0], eng.db.execute("SELECT count(*) FROM patterns").fetchone()[0]], 20)
    fresh = {r["source"]: dict(status=r["status"], latest=iso(r["latest_source_ms"])) for r in eng.db.execute("SELECT * FROM de_source_health")}
    env = lambda **data: dict(schema_version=SCHEMA, snapshot_id=sid, generated_at=iso(now), expires_at=iso(now + FRESH_MS), mode=MODE, production_activation=False, banner=BANNER, source_freshness=fresh,
                              note=NOTE, data=_clean(data))
    files = dict(lineage=lineage_doc(eng), summary=summary(eng, now, cov, hl), decisions=dict(items=decisions(eng), limit=MAX_ITEMS), abstentions=abstentions(eng, now), thresholds=dict(items=TH.latest(eng), incumbent=eng.proto["thresholds"]["incumbent"],
                 grid=dict(min_edge=eng.proto["thresholds"]["min_edge_grid"], cost_scale=eng.proto["thresholds"]["cost_scale_grid"]), operational_bounds=eng.proto["thresholds"]["operational_bounds"],
                 note="every candidate replays the whole eligible opportunity set, never only executed trades; candidates outside the operational bounds are isolated research only"),
                 patterns=patterns_doc(eng), questions=questions_doc(eng), evolution=evolution_doc(eng),
                 verification=ver or dict(answer=dict(conclusion="INSUFFICIENT_EVIDENCE", reason="the verification analysis has not run yet"), limits=[]), health=health_doc(eng, now, cov, hl))
    for name, data in files.items():
        _write(out / f"{name}.json", env(**data))
    for name, data in detail_docs(eng, now).items():
        _write(out / "detail" / f"{name}.json", env(**data))
    n_in = inbox(eng, now, out)
    manifest = dict(schema_version=SCHEMA, snapshot_id=sid, generated_at=iso(now), expires_at=iso(now + FRESH_MS), mode=MODE, production_activation=False, banner=BANNER, software=SOFTWARE_VERSION,
                    protocol=eng.proto["protocol"], files=sorted(files), inbox_proposals=n_in)
    _write(out / "manifest.json", manifest)
    return dict(snapshot_id=sid, files=len(files), inbox=n_in)
