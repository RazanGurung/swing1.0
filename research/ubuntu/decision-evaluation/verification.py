"""Independent improvement verification: is JEV genuinely improving itself without human intervention, and how do we know?

This module never decides that something improved. It lines up what the existing independent evaluators concluded (Fusion's evaluator, the leverage engine's evaluator), reconstructs the
auditable chain of every correction, separates autonomous learning from human configuration, software deployments and infrastructure changes, measures performance before and after each
autonomous change on identical terms, and states honestly what is not yet demonstrated."""
import json
from pathlib import Path

import database as D
import skill
import sources as S
from configuration import B, canonical, digest

WEEK = 7 * 24 * 3600 * 1000
HUMAN_KINDS = ("HUMAN_CONFIGURATION", "SOFTWARE_DEPLOYMENT", "INFRASTRUCTURE_CORRECTION", "DATA_SOURCE_CHANGE", "ALGORITHM_VERSION_CHANGE")


def collect_events(eng, now):
    """Mirror the other engines' learning events and software changes into this engine's append-only event log, classified by provenance."""
    new = 0
    fl = S.fusion_learning(eng.paths.fusion_db)
    ll = S.leverage_learning(eng.paths.leverage_db)

    def add(at, engine, kind, subject, event, prov, detail, ref):
        nonlocal new
        new += eng.db.execute("INSERT OR IGNORE INTO improvement_events(at_ms,engine,subject_kind,subject_id,event,provenance,detail,source_ref) VALUES(?,?,?,?,?,?,?,?)",
                              (at, engine, kind, subject, event, prov, canonical(detail), ref)).rowcount
    for e in fl.get("policy_events", []):
        add(e["at_ms"], "FUSION", "POLICY", e["policy_id"], e["event"], "AUTONOMOUS_LEARNING", dict(detail=e["detail"]), f"fusion_policy_event:{e['event_id']}")
    for e in fl.get("candidate_events", []):
        add(e["at_ms"], "FUSION", "CANDIDATE", e["candidate_id"], f"{e['stage']}:{e['verdict']}", "AUTONOMOUS_LEARNING", dict(evidence_class=e["evidence_class"]), f"fusion_candidate_event:{e['event_id']}")
    for c in fl.get("candidates", []):
        add(c["created_ms"], "FUSION", "CANDIDATE", c["candidate_id"], "PROPOSED", "AUTONOMOUS_LEARNING", dict(mutation=c["mutation"], hypothesis=c["hypothesis"], parent=c["parent_policy"]), f"fusion_candidate:{c['candidate_id']}")
    for e in ll.get("promotions", []):
        add(e.get("at_ms") or e.get("promoted_ms") or 0, "LEVERAGE", "CHALLENGER", str(e.get("candidate_id") or e.get("policy_id") or "?"), "PROMOTED", "AUTONOMOUS_LEARNING", e, f"leverage_promotion:{digest(e)}")
    for e in ll.get("rollbacks", []):
        add(e.get("at_ms") or e.get("rolled_back_ms") or 0, "LEVERAGE", "CHALLENGER", str(e.get("candidate_id") or e.get("policy_id") or "?"), "ROLLED_BACK", "AUTONOMOUS_LEARNING", e, f"leverage_rollback:{digest(e)}")
    for engine, runs in (("FUSION", fl.get("runs", [])), ("LEVERAGE", ll.get("runs", []))):
        seen = None
        for r in sorted(runs, key=lambda r: r["started_ms"]):
            if seen is not None and r["software"] != seen:
                add(r["started_ms"], engine, "SOFTWARE", r["software"], "SOFTWARE_VERSION_CHANGED", "SOFTWARE_DEPLOYMENT", dict(previous=seen), f"{engine}_software:{r['software']}")
            seen = r["software"]
    decl = eng.paths.root / "configuration" / "interventions.json"
    if decl.exists():
        try:
            for i, d in enumerate(json.loads(decl.read_text())):
                kind = d.get("kind")
                if kind in HUMAN_KINDS:
                    add(int(d["at_ms"]), d.get("engine", "JEV"), "DECLARED", str(d.get("subject", i)), "DECLARED_INTERVENTION", kind, dict(note=str(d.get("note", ""))[:300]), f"declared:{digest(d)}")
        except (ValueError, KeyError, TypeError, OSError):
            D.incident(eng.db, now, "interventions_unreadable", "interventions.json", "the operator's declared-intervention file could not be parsed")
    return new


def policy_values(eng):
    """Per eligible primary opportunity: the portfolio value (realised PnL if it traded, zero if it held cash), chronological."""
    rows = eng.db.execute("""SELECT r.target_ms,r.asset,r.action,e.realized_net_usd,e.evidence_provenance FROM decision_reviews r JOIN decision_evaluations e ON e.review_id=r.review_id
                             JOIN (SELECT review_id, max(rev) m FROM decision_evaluations GROUP BY review_id) x ON x.review_id=e.review_id AND x.m=e.rev
                             WHERE r.source_engine='FUSION' AND r.portfolio_id='fusion-primary' AND e.financial_outcome!='UNRESOLVED' ORDER BY r.target_ms,r.asset""").fetchall()
    return [(r["target_ms"], (r["realized_net_usd"] or 0.0) if r["action"] == "TRADE" else 0.0, r["evidence_provenance"] == "PROSPECTIVE_SHADOW") for r in rows]


def before_after(eng, at_ms, proto):
    vals = policy_values(eng)
    before = [v for t, v, _ in vals if t < at_ms]
    after = [(v, f) for t, v, f in vals if t >= at_ms]
    s = proto["skill"]
    out = dict(n_before=len(before), n_after=len(after), mean_before=round(sum(before) / len(before), 4) if before else None, mean_after=round(sum(v for v, _ in after) / len(after), 4) if after else None)
    if len(before) >= s["min_matched_collecting"] and len(after) >= s["min_matched_collecting"]:
        n = min(len(before), len(after))
        diffs = [a[0] - b for a, b in zip(after[:n], before[-n:])]
        out["assessment"] = skill.assess(diffs, prospective_flags=[a[1] for a in after[:n]], weeks_prospective=0.0, proto=proto)
        out["note"] = "after minus before, paired chronologically by position; a candidate for confounding by market conditions, so never proof by itself"
    else:
        out["assessment"] = dict(conclusion="INSUFFICIENT_EVIDENCE", reason="too few opportunities before or after the change")
    return out


def chains(eng, now, proto):
    """One auditable chain per learning candidate: weakness -> supporting decisions -> hypothesis -> correction -> validation -> verdict -> subsequent performance."""
    out = []
    fl = S.fusion_learning(eng.paths.fusion_db)
    ev_by = {}
    for e in fl.get("candidate_events", []):
        ev_by.setdefault(e["candidate_id"], []).append(e)
    for c in fl.get("candidates", []):
        try:
            mut = json.loads(c["mutation"])
        except ValueError:
            mut = {}
        # Explicit lineage: the proposal identifier is stored by Fusion on the candidate it created. A same-parameter-and-direction match is only an association.
        explicit = [r[0] for r in eng.db.execute("SELECT DISTINCT l.proposal_id FROM lineage_links l WHERE l.basis='EXPLICIT' AND l.ref_kind='fusion_candidate' AND l.ref_id=?", (c["candidate_id"],))]
        qs = [r[0] for pid in explicit for r in eng.db.execute("SELECT question_id FROM correction_proposals WHERE proposal_id=?", (pid,))]
        inferred = [r[0] for r in eng.db.execute("SELECT DISTINCT proposal_id FROM lineage_links WHERE basis='INFERRED_ASSOCIATION' AND ref_kind='fusion_candidate' AND ref_id=?", (c["candidate_id"],))]
        events = ev_by.get(c["candidate_id"], [])
        promoted = [e for e in events if e["verdict"].upper().startswith("PROMOT")]
        status = str(c["status"]).upper()
        links = dict(weakness=[dict(question=q, basis="EXPLICIT") for q in sorted(set(qs))] or "no explicitly linked evaluation-engine question (the weakness came from Fusion's own mistake memory)",
                     proposals=dict(explicit=explicit, inferred_associations=inferred, note="inferred associations share a parameter and direction with this candidate but no recorded identifier, so they are not causal evidence"),
                     hypothesis=c["hypothesis"], correction=mut, validation=[dict(stage=e["stage"], verdict=e["verdict"], evidence_class=e["evidence_class"], at_ms=e["at_ms"]) for e in events],
                     verdict=status, provenance="AUTONOMOUS_LEARNING")
        if promoted or status == "PROMOTED":
            links["subsequent_performance"] = before_after(eng, (promoted[0]["at_ms"] if promoted else c["created_ms"]), proto)
        out.append(dict(candidate_id=c["candidate_id"], engine="FUSION", created_ms=c["created_ms"], chain=links))
    return out


def run(eng, now):
    proto = eng.proto
    with D.tx(eng.db):
        new_events = collect_events(eng, now)
    fr = S.fusion_reports(eng.paths.fusion_eval_db)
    ll = S.leverage_learning(eng.paths.leverage_db)
    sections = {}
    sections["fusion_reports"] = None if fr is None else [dict(subject=r["subject"], versus=r["versus"], window=r["window"], conclusion=r["conclusion"], at_ms=r["at_ms"], n=(r["body"] or {}).get("matched")) for r in fr]
    adaptive_vs_frozen = [r for r in (sections["fusion_reports"] or []) if "frozen" in str(r["versus"]).lower() or "frozen" in str(r["subject"]).lower()]
    fusion_vs_central = [r for r in (sections["fusion_reports"] or []) if "central" in str(r["versus"]).lower()]
    leverage_cmp = [dict(subject=e.get("subject"), versus=e.get("versus"), window=e.get("window"), conclusion=e.get("conclusion")) for e in ll.get("evaluations", [])]
    chain = chains(eng, now, proto)
    ev = eng.db.execute("SELECT provenance,count(*) n FROM improvement_events GROUP BY provenance").fetchall()
    prov = {r["provenance"]: r["n"] for r in ev}
    # abstention and mistake trends
    ab = eng.db.execute("""SELECT count(*) n, sum(CASE WHEN e.financial_outcome='AVOIDED_LOSS' THEN 1 ELSE 0 END) avoided, sum(CASE WHEN e.financial_outcome='MISSED_PROFIT' THEN 1 ELSE 0 END) missed,
                                  sum(CASE WHEN e.financial_outcome='AVOIDED_LOSS' THEN -e.alt_net_usd ELSE 0 END) avoided_usd, sum(CASE WHEN e.financial_outcome='MISSED_PROFIT' THEN e.alt_net_usd ELSE 0 END) missed_usd
                           FROM decision_reviews r JOIN decision_evaluations e ON e.review_id=r.review_id JOIN (SELECT review_id,max(rev) m FROM decision_evaluations GROUP BY review_id) x ON x.review_id=e.review_id AND x.m=e.rev
                           WHERE r.action='NO_TRADE' AND r.portfolio_id IN ('fusion-primary','central') AND e.alt_net_usd IS NOT NULL""").fetchone()
    by_q = {r["quality"]: r["n"] for r in eng.db.execute("""SELECT e.quality,count(*) n FROM decision_evaluations e JOIN (SELECT review_id,max(rev) m FROM decision_evaluations GROUP BY review_id) x ON x.review_id=e.review_id AND x.m=e.rev GROUP BY e.quality""")}
    weak = eng.db.execute("SELECT count(*) FROM patterns WHERE kind='WEAKNESS' AND state IN ('RECURRING','CANDIDATE_EXPLANATION')").fetchone()[0]
    props = {r["status"]: r["n"] for r in eng.db.execute("SELECT status,count(*) n FROM correction_proposals GROUP BY status")}
    vals = policy_values(eng)
    vseries = [v for _, v, _ in vals]
    flags = [f for *_, f in vals]
    tg = [t for t, _, f in vals if f]
    primary_value = skill.assess(vseries, prospective_flags=flags, weeks_prospective=((max(tg) - min(tg)) / WEEK if len(tg) > 1 else 0.0), proto=proto)
    # the selection-skill question: does the policy's choice of which opportunities to take beat random selection of the same number?
    pts = [(r["asset"], r["alt"], r["took"]) for r in eng.db.execute("""SELECT r.asset,e.alt_net_usd alt, (r.action='TRADE') took FROM decision_reviews r JOIN decision_evaluations e ON e.review_id=r.review_id
             JOIN (SELECT review_id,max(rev) m FROM decision_evaluations GROUP BY review_id) x ON x.review_id=e.review_id AND x.m=e.rev
             WHERE r.source_engine='FUSION' AND r.portfolio_id='fusion-primary' AND e.alt_net_usd IS NOT NULL""")]
    sel = skill.random_selection_test([(a, v) for a, v, t in pts if t], [(a, v) for a, v, t in pts], proto) if pts and any(t for *_, t in pts) else dict(note="no accepted decision with an alternative yet", n_taken=0, n_eligible=len(pts))
    autonomous_validated = [c for c in chain if any(str(v["verdict"]).upper().startswith("VALIDATED") for v in c["chain"]["validation"])]
    if autonomous_validated:
        answer = dict(conclusion="POTENTIAL_REPEATABLE_ADVANTAGE", reason=f"{len(autonomous_validated)} autonomous correction(s) reached a validated verdict in the existing lifecycle; their subsequent performance is listed in the chain below")
    else:
        answer = dict(conclusion="INSUFFICIENT_EVIDENCE" if not chain and not vals else "NO_DEMONSTRATED_ADVANTAGE" if primary_value["conclusion"] == "NO_DEMONSTRATED_ADVANTAGE" else "INSUFFICIENT_EVIDENCE",
                      reason="no autonomous correction has completed the independent validation lifecycle yet; improvement is not demonstrated")
    answer["required_for_validation"] = f"{proto['skill']['min_matched_for_conclusion']} independent opportunities and {proto['skill']['min_prospective_weeks_validated']} prospective weeks per correction, evaluated independently of the selection mechanism"
    return dict(answer=answer, new_events=new_events, provenance_counts=prov, adaptive_vs_frozen=dict(fusion=adaptive_vs_frozen, leverage=[e for e in leverage_cmp if "frozen" in str(e["versus"]).lower() or "frozen" in str(e["subject"]).lower()]),
                fusion_vs_central=fusion_vs_central, leverage_comparisons=leverage_cmp, improvement_chains=chain,
                decision_quality=by_q, open_recurring_weaknesses=weak, proposals=props,
                abstention=dict(n=ab["n"], avoided=ab["avoided"] or 0, missed=ab["missed"] or 0, avoided_usd=round(ab["avoided_usd"] or 0, 4), missed_usd=round(ab["missed_usd"] or 0, 4),
                                net_value_usd=round((ab["avoided_usd"] or 0) - (ab["missed_usd"] or 0), 4)),
                primary_portfolio_value=primary_value, selection_vs_random=sel,
                limits=["performance numbers here are per independent opportunity and net of costs in the settled evidence",
                        "reconstructed history is never counted as prospective evidence",
                        "an improvement made by a human, a deployment or an infrastructure change is listed under its own provenance and is not claimed as autonomous"])
