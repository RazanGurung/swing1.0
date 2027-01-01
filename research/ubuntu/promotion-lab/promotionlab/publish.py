"""One atomic, read-only publication for the dashboard and the Go API. Everything is read from the controller's own records; an empty database publishes an explicit state, never zeros that look like
results. Sections are written first, the manifest last, in the research service's envelope."""
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from . import db as DB
from . import fusionview as FV
from . import lifecycle as LC
from . import routing
from . import verdict as VER
from .config import BANNER, sha
from .evolution import contract as CT

SECTIONS = ("summary", "health", "knowledge", "candidates", "evidence", "champions", "rollbacks", "lineage", "improvement", "audit", "integrity")
UPSTREAM_NOT_CONNECTED = (
    ("analytical-models", "no adapter; analytical findings reach Fusion only through Fusion-native candidates"), ("ml-models", "no adapter; ML calibration findings stay in rehabilitation"),
    ("hypothesis-engine", "no adapter; hypotheses stay shadow-only"), ("knowledge-integration", "no adapter; knowledge stays shadow-only"), ("rehabilitation", "shadow-only by database constraint"),
    ("dynamic-weighting", "shadow-only by database constraint; no Fusion parameter models it"), ("market-regime", "shadow-only; no Fusion parameter models it"), ("risk-intelligence", "shadow-only; reaches Fusion only through its bounded risk parameters"),
    ("entry-exit-intelligence", "shadow-only; no Fusion parameter changes timing"), ("leverage-exploration", "shadow-only; the 20x ceiling and leverage search are not changeable"))


def q(db, sql, *a):
    return [dict(r) for r in db.execute(sql, a)]


def _j(x):
    return json.loads(x) if isinstance(x, str) and x else x


def knowledge(ctl):
    status = _j(DB.meta(ctl.db, "producer_status", "{}")) or {}
    out = []
    names = dict(fusion="Fusion candidates and independent evaluator", **{"decision-evaluation": "Decision Evaluation research proposals", "depth-evidence": "Depth evidence bridge (historical)", "historical-replay": "Historical replay publication"})
    for p, s in status.items():
        rows = q(ctl.db, "SELECT evidence_class,count(*) n FROM pm_findings WHERE producer=? GROUP BY evidence_class", p)
        rec = sum(r["n"] for r in rows)
        quarantined = ctl.db.execute("SELECT count(DISTINCT finding_id) FROM pm_finding_status WHERE status='QUARANTINED' AND finding_id IN (SELECT finding_id FROM pm_findings WHERE producer=?)", (p,)).fetchone()[0]
        consumed = ctl.db.execute("SELECT count(*) FROM pm_candidates c JOIN pm_findings f ON f.finding_id=c.finding_id WHERE f.producer=?", (p,)).fetchone()[0]
        state = {"ABSENT": "UNAVAILABLE", "UNREADABLE": "DISCONNECTED"}.get(s.get("state"))
        if state is None:
            state = "CONNECTED_AND_CONSUMED" if consumed else "PROPOSAL_ONLY" if p == "decision-evaluation" else "CONNECTED_BUT_INELIGIBLE"
        out.append(dict(producer=p, name=names.get(p, p), connection=state, source=s.get("source"), received=rec, quarantined=quarantined, consumed_as_candidates=consumed, evidence_classes={r["evidence_class"]: r["n"] for r in rows},
                        destination="Fusion paper policy through Fusion's own lifecycle" if p in ("fusion", "decision-evaluation") else "research evidence only; cannot change a policy",
                        blockers=([] if state == "CONNECTED_AND_CONSUMED" else ["historical evidence cannot support a paper promotion"] if p in ("depth-evidence", "historical-replay") else [s.get("detail") or state]),
                        last_seen=ctl.db.execute("SELECT max(first_seen_ms) FROM pm_findings WHERE producer=?", (p,)).fetchone()[0]))
    for p, why in UPSTREAM_NOT_CONNECTED:
        if p in status:   # an adapter now exists for this producer; its own status row above is the truth
            continue
        out.append(dict(producer=p, name=p, connection="DISCONNECTED", source=None, received=0, quarantined=0, consumed_as_candidates=0, evidence_classes={}, destination="none", blockers=[why], last_seen=None))
    hist = q(ctl.db, "SELECT f.finding_id,f.producer,f.source_record,f.evidence_class,f.independent_count,f.first_seen_ms,(SELECT status FROM pm_finding_status s WHERE s.finding_id=f.finding_id ORDER BY event_id DESC LIMIT 1) status "
                     "FROM pm_findings f ORDER BY f.first_seen_ms DESC,f.rowid DESC LIMIT 60")
    try:
        from .evolution import knowledge as KNW
        rc = {r["outcome"]: r["n"] for r in q(ctl.db, "SELECT outcome,count(DISTINCT key) n FROM ev_memory WHERE kind=? GROUP BY outcome", KNW.RECEIPT)}
        receipts = dict(enabled=KNW.enabled(ctl.db), by_stage=rc, stages=list(KNW.STAGES) + [KNW.REJECTED],
                        note="A stage is counted only where the consumer's own record proves it. Stored is not delivered, read, accepted, used, applied, behaviour-changing or improving; research knowledge is never active trading knowledge.")
    except Exception as e:  # noqa: BLE001 - a missing store is reported, not shown as zero
        receipts = dict(status="NOT_AVAILABLE", reason=f"{type(e).__name__}: {str(e)[:120]}")
    try:
        from .evolution import knowledge as KNW2
        chains = {}
        for key in [r["key"] for r in q(ctl.db, "SELECT DISTINCT key FROM ev_memory WHERE kind=?", KNW2.RECEIPT)]:
            stage, gaps = KNW2.consumption_stage({r["outcome"] for r in q(ctl.db, "SELECT outcome FROM ev_memory WHERE kind=? AND key=?", KNW2.RECEIPT, key)})
            chains[stage or "NONE"] = chains.get(stage or "NONE", 0) + 1
            if gaps:
                chains["INCONSISTENT"] = chains.get("INCONSISTENT", 0) + 1
        receipts["chains"] = chains
        receipts["unrouted_kinds"] = sorted({r["kind"] for r in q(ctl.db, "SELECT DISTINCT kind FROM ev_knowledge") if KNW2.route_of(r["kind"]) is None})
    except Exception:  # noqa: BLE001 - optional detail
        pass
    try:
        transfer = dict(paired={r["outcome"]: r["n"] for r in q(ctl.db, "SELECT outcome,count(*) n FROM ev_memory WHERE kind='PAIRED_REPLAY' GROUP BY outcome")},
                        shadow_requests=ctl.db.execute("SELECT count(*) FROM ev_memory WHERE kind='SHADOW_REQUEST'").fetchone()[0],
                        ownership=__import__("promotionlab.evolution.paired", fromlist=["ownership"]).ownership(ctl.paths))
    except Exception as e:  # noqa: BLE001
        transfer = dict(status="NOT_AVAILABLE", reason=f"{type(e).__name__}")
    try:
        fl = flags(ctl)
    except Exception as e:  # noqa: BLE001
        fl = dict(status="NOT_AVAILABLE", reason=f"{type(e).__name__}: {str(e)[:100]}")
    return dict(producers=out, history=hist, receipts=receipts, transfer=transfer, flags=fl)


_REPLAYED = ("HISTORICAL_SCREENING", "HISTORICAL_REJECTED", "WALK_FORWARD_TESTING", "WALK_FORWARD_REJECTED", "HOLDOUT_TESTING", "HOLDOUT_REJECTED", "AWAITING_PROSPECTIVE_SHADOW", "PROSPECTIVE_SHADOW_RUNNING",
             "INDEPENDENT_REVIEW", "REVIEW_REJECTED", "PROMOTION_ELIGIBLE", "PAPER_CANARY", "PAPER_ACTIVE", "MONITORING")
_SCREENED = ("WALK_FORWARD_TESTING", "HOLDOUT_TESTING", "AWAITING_PROSPECTIVE_SHADOW", "PROSPECTIVE_SHADOW_RUNNING", "INDEPENDENT_REVIEW", "PROMOTION_ELIGIBLE", "PAPER_CANARY", "PAPER_ACTIVE", "MONITORING")
_REQUESTED = ("AWAITING_PROSPECTIVE_SHADOW", "PROSPECTIVE_SHADOW_RUNNING", "INDEPENDENT_REVIEW", "PROMOTION_ELIGIBLE", "PAPER_CANARY", "PAPER_ACTIVE", "MONITORING")
_ACCEPTED = ("PROSPECTIVE_SHADOW_RUNNING", "INDEPENDENT_REVIEW", "PROMOTION_ELIGIBLE", "PAPER_CANARY", "PAPER_ACTIVE", "MONITORING")


def handoff(state, visited, failures, fusion_candidate):
    """The replay-to-shadow reading of one candidate, derived from records this controller already owns (its lifecycle history and failure rows). Publication only: nothing is written and
    no transition is caused. The prospective observation count and the decision-effect classification are not stored here, so they are passed as unknown and the reading says so."""
    seen = set(visited) | {state}
    effect = CT.decision_effect({"effect": "NO_DECISION_EFFECT"}) if any(f.get("classification") == "NO_BEHAVIORAL_EFFECT" for f in failures) else None   # any other failure says nothing about the decision: it stays UNRESOLVED
    r = CT.handoff_state(dict(experiment_done=bool(seen & set(_REPLAYED)), effect=effect if effect else "UNRESOLVED", screen_passed=bool(seen & set(_SCREENED)),
                              shadow_requested=bool(seen & set(_REQUESTED)), shadow_accepted=bool(seen & set(_ACCEPTED)) and bool(fusion_candidate), shadow_records=None, shadow_floor=None))
    if r.get("state") == "SHADOW_ACCEPTED" and state == "PROSPECTIVE_SHADOW_RUNNING":
        r = dict(r, reason="the challenger is registered with the receiver and running; the prospective observation count is not part of this publication")
    return dict(r, contract=CT.VERSION, effect_known=effect is not None)


def flags(ctl):
    """The activation stage of every switch this integration added, read from the switches themselves. Read-only. A switch that is on without its prerequisite is reported, not corrected."""
    from .evolution import autonomy as A, knowledge as KNW, paired as PR
    state = Path(ctl.paths.state)
    cfg = Path(ctl.paths.rehabilitation_db).parent.parent / "configuration"
    rows = [dict(stage=1, name="leverage_intake", on=(state / "leverage_intake.enabled").is_file(), does="read leverage research as research-only findings", needs=None),
            dict(stage=2, name="specialist_feedback", on=(cfg / "specialist_feedback.enabled").is_file(), does="rehabilitation reads specialist feedback (operator switch in rehabilitation's configuration)", needs=None),
            dict(stage=3, name="knowledge_receipts", on=KNW.enabled(ctl.db), does="record what became of retained findings at their consumers", needs=None),
            dict(stage=4, name="autonomy", on=A.enabled(ctl.db), does="the bounded historical research cycle", needs=None),
            dict(stage=5, name="paired_replay", on=(state / PR.SWITCH).is_file(), does="Central-versus-Fusion recorded-decision diagnostics (never prospective evidence)", needs="autonomy"),
            dict(stage=6, name="shadow_transfer", on=(state / A.SHADOW_SWITCH).is_file(), does="write a retained correction to the Fusion inbox as a proposal", needs="autonomy")]
    on = {r["name"]: r["on"] for r in rows}
    for r in rows:
        r["out_of_sequence"] = bool(r["on"] and r["needs"] and not on.get(r["needs"]))
    stage = 0
    for r in sorted(rows, key=lambda x: x["stage"]):
        if not r["on"] or r["out_of_sequence"]:
            break
        stage = r["stage"]
    mode = ctl.mode()
    return dict(stage=stage, switches=rows, mode=mode, stage_7="Fusion's own challenger lifecycle runs a transferred proposal in prospective shadow (observed through the candidate hand-off, not a switch here)",
                stage_8=f"promotion: the mode is {mode}; authorise is {'permitted' if ctl.allows('authorise') else 'not permitted'} in this mode",
                note="Each switch is an operator action. Everything is off unless its file or setting exists.")


def capability_matrix(ctl):
    """Per candidate type: where it goes, whether a receiver exists, and what each mode permits. Derived from routing and the frozen protocol."""
    perms = {m: dict(v) for m, v in (ctl.proto.get("mode_permissions") or {}).items()}
    rows = []
    for cat in sorted(routing.ROUTES):
        r = routing.route(cat)
        rows.append(dict(category=cat, destination=r["destination"], receiver=bool(r["supported"]), blocker=r["blocker"], note=r["note"]))
    return dict(rows=rows, modes=perms, current_mode=ctl.mode(), generator_qualifier_applier="separate: this controller authorises, Fusion's receiver applies, the independent evaluator qualifies",
                note="A type with no receiver is recorded as an explicit blocker and is never converted into another parameter change.")


def candidates(ctl, fs):
    out = []
    for c in q(ctl.db, "SELECT * FROM pm_candidates ORDER BY created_ms,candidate_id"):
        cid = c["candidate_id"]
        hist = [dict(t["to_state"] and dict(state=t["to_state"], at_ms=t["at_ms"], engine=t["engine"], reason=t["reason"], blockers=_j(t["blockers"]))) for t in LC.history(ctl.db, cid)]
        gate = ctl.db.execute("SELECT verdict,body,at_ms FROM pm_checks WHERE subject=? AND verdict IN ('GATE_PASSED','GATE_BLOCKED') ORDER BY check_id DESC LIMIT 1", (cid,)).fetchone()
        b = ctl.db.execute("SELECT digest,version,body FROM pm_bundles WHERE candidate_id=? ORDER BY version DESC LIMIT 1", (cid,)).fetchone()
        out.append(dict(candidate_id=cid, category=c["category"], destination=c["destination"], supported=routing.route(c["category"])["supported"], changes=_j(c["changes"]), parent_policy=c["parent_policy"],
                        fusion_candidate=c["fusion_candidate_id"], origin=c["origin"], state=LC.current(ctl.db, cid), history=hist, handoff=handoff(LC.current(ctl.db, cid), [h.get("state") for h in hist], [dict(classification=f["classification"]) for f in q(ctl.db, "SELECT classification FROM pm_failures WHERE candidate_id=?", cid)], c["fusion_candidate_id"]), bundle=dict(digest=b["digest"], version=b["version"]) if b else None,
                        gate=dict(verdict=gate["verdict"], at_ms=gate["at_ms"], requirements=_j(gate["body"])) if gate else None,
                        failures=[dict(classification=f["classification"], follow_up=f["follow_up"], analysis=_j(f["analysis"])) for f in q(ctl.db, "SELECT * FROM pm_failures WHERE candidate_id=?", cid)]))
    supported, unsupported = routing.supported_types()
    return dict(candidates=out, supported_types=supported, unsupported_types=unsupported, capability_matrix=capability_matrix(ctl))


def champions(ctl, fs):
    bundles = q(ctl.db, "SELECT bundle_id,digest,policy_id,version,parent_version,candidate_id,body,created_ms FROM pm_bundles ORDER BY version")
    for b in bundles:
        b["body"] = _j(b["body"])
        b["receipt"] = ctl.db.execute("SELECT r.verified,r.observed,r.at_ms FROM pm_receipts r JOIN pm_requests q ON q.request_id=r.request_id WHERE q.candidate_id=? AND r.kind='ACTIVATION' ORDER BY receipt_id DESC LIMIT 1", (b["candidate_id"],)).fetchone()
        b["receipt"] = dict(b["receipt"]) if b["receipt"] else None
        if b["receipt"]:
            b["receipt"]["observed"] = _j(b["receipt"]["observed"])
    pol = lambda pid: dict(policy_id=pid, params=fs["policies"][pid]["params"]) if pid in fs["policies"] else None
    return dict(current=dict(portfolio=fs["primary"], policy=pol(fs["champion_policy"])), previous=dict(portfolio=fs["previous"], policy=pol(fs["previous_policy"])) if fs["previous"] else None,
                frozen=dict(portfolio="fusion-frozen-baseline", policy=pol("frozen_baseline@1"), note="never changed by any promotion"), bundles=bundles, entries_paused=bool(fs.get("entries_paused")),
                central=dict(note="the existing Central portfolio is a separate benchmark and is never affected by a Fusion promotion"))


def build(ctl):
    now = ctl.now
    try:
        fs = FV.state(ctl.paths)
        reports = FV.reports(ctl.paths)
        fusion_ok = True
    except FV.FusionUnavailable:
        fs, reports, fusion_ok = None, {}, False
    overall = ctl.db.execute("SELECT verdict FROM pm_verdicts WHERE scope='OVERALL' ORDER BY verdict_id DESC LIMIT 1").fetchone()
    overall = overall[0] if overall else "NO_AUTONOMOUS_CHANGE"
    states = {}
    for c in q(ctl.db, "SELECT candidate_id FROM pm_candidates"):
        s = LC.current(ctl.db, c["candidate_id"])
        states[s] = states.get(s, 0) + 1
    lastrun = ctl.db.execute("SELECT * FROM pm_runs ORDER BY run_id DESC LIMIT 1").fetchone()
    last_action = ctl.db.execute("SELECT at_ms,candidate_id,to_state,reason FROM pm_transitions ORDER BY event_id DESC LIMIT 1").fetchone()
    req = lambda kind, st: ctl.db.execute("SELECT count(DISTINCT request_id) FROM pm_requests WHERE kind=? AND state=?", (kind, st)).fetchone()[0]
    limitations = ["the independent promotion gate needs 100 matched opportunities and 16 prospective weeks; neither can be supplied by historical replay or synthetic tests",
                   "production improvement is unproven until genuine prospective evidence accumulates"]
    if overall in ("NO_AUTONOMOUS_CHANGE", "CORRECTION_PROPOSED"):
        limitations.append("no autonomous policy change has been completed")
    summary = dict(banner=BANNER, mode=ctl.mode(), protocol=ctl.proto["protocol"], protocol_sha=ctl.proto_sha, hard_limits=ctl.proto["hard_limits"], overall_verdict=overall, plain_language=VER.PLAIN[overall],
                   fusion_connected=fusion_ok, candidates_by_state=states, requests=dict(issued=req("AUTHORISE_PROMOTION", "ISSUED"), consumed=req("AUTHORISE_PROMOTION", "CONSUMED"), rejected=req("AUTHORISE_PROMOTION", "REJECTED"),
                                                                                       rollbacks_issued=req("SAFETY_ROLLBACK", "ISSUED")), automatic_promotion_status="ENABLED" if ctl.mode() in ("AUTOMATIC_PAPER_PROMOTION", "AUTOMATIC_PAPER_CANARY") else "DISABLED",
                   champion=fs["champion_policy"] if fs else None, previous_champion=fs["previous_policy"] if fs else None, frozen_benchmark="frozen_baseline@1", limitations=limitations,
                   last_autonomous_action=dict(last_action) if last_action else None, generated_ms=now)
    health = dict(mode=ctl.mode(), software=lastrun["software"] if lastrun else None, last_run=dict(lastrun) if lastrun else None, protocol_ok=ctl.protocol_ok, fusion_readable=fusion_ok,
                  receiver_present=FV.receiver_available(ctl.paths) if fusion_ok else None, producers=_j(DB.meta(ctl.db, "producer_status", "{}")), incidents=q(ctl.db, "SELECT at_ms,kind,ref,detail FROM pm_incidents ORDER BY incident_id DESC LIMIT 50"),
                  track_a=dict(protected=True, note="the controller never touches Track A; automatic modes additionally require the verified end of its window and explicit deployment verification"),
                  pending_requests=q(ctl.db, "SELECT DISTINCT request_id,candidate_id,kind FROM pm_requests q WHERE NOT EXISTS(SELECT 1 FROM pm_requests x WHERE x.request_id=q.request_id AND x.state IN ('CONSUMED','REJECTED','EXPIRED','SUPERSEDED','APPLIED','APPLIED_PAUSED'))"),
                  cooldown_until_ms=ctl.cooldown_until() or None)
    evidence = dict(findings=[dict(f, dimensions=_j(f["dimensions"]), permitted=_j(f["permitted"])) for f in q(ctl.db, "SELECT f.finding_id,f.producer,f.source_record,f.evidence_class,f.independent_count,f.limitations,e.dimensions,e.permitted "
                                                                                                                  "FROM pm_findings f JOIN pm_evidence e ON e.finding_id=f.finding_id ORDER BY f.first_seen_ms DESC,f.rowid DESC LIMIT 200")],
                    opportunities=dict(counted=ctl.db.execute("SELECT count(DISTINCT opportunity_id) FROM pm_finding_opps WHERE role='COUNTED'").fetchone()[0],
                                       excluded=ctl.db.execute("SELECT count(DISTINCT opportunity_id) FROM pm_finding_opps WHERE role='EXCLUDED' AND opportunity_id NOT IN (SELECT opportunity_id FROM pm_finding_opps WHERE role='COUNTED')").fetchone()[0],
                                       scenarios_counted_as_zero_extra=ctl.db.execute("SELECT coalesce(sum(scenarios),0) FROM pm_finding_opps").fetchone()[0],
                                       note="scenarios, leverages and margins never add to the independent count"))
    rollbacks = dict(checks=q(ctl.db, "SELECT at_ms,subject,versus,verdict FROM pm_checks WHERE verdict NOT IN ('GATE_PASSED','GATE_BLOCKED') ORDER BY check_id DESC LIMIT 100"),
                     requests=q(ctl.db, "SELECT request_id,candidate_id,state,at_ms FROM pm_requests WHERE kind='SAFETY_ROLLBACK' ORDER BY event_id DESC LIMIT 100"), previous_safe_policy=fs["previous_policy"] if fs else None)
    lineage = []
    for c in q(ctl.db, "SELECT c.candidate_id,c.finding_id,c.fusion_candidate_id FROM pm_candidates c"):
        f = ctl.db.execute("SELECT producer,source_record,evidence_class,correction_id FROM pm_findings WHERE finding_id=?", (c["finding_id"],)).fetchone()
        lineage.append(dict(candidate_id=c["candidate_id"], finding=dict(f) if f else None, transitions=[dict(state=t["to_state"], at_ms=t["at_ms"]) for t in LC.history(ctl.db, c["candidate_id"])],
                            requests=q(ctl.db, "SELECT request_id,kind,state,at_ms FROM pm_requests WHERE candidate_id=? ORDER BY event_id", c["candidate_id"]), receipts=q(ctl.db, "SELECT r.request_id,r.verified,r.at_ms FROM pm_receipts r JOIN pm_requests q ON q.request_id=r.request_id WHERE q.candidate_id=? GROUP BY r.receipt_id", c["candidate_id"]),
                            failures=[dict(classification=x["classification"], follow_up=x["follow_up"]) for x in q(ctl.db, "SELECT * FROM pm_failures WHERE candidate_id=?", c["candidate_id"])],
                            verdict=(ctl.db.execute("SELECT verdict FROM pm_verdicts WHERE scope=? ORDER BY verdict_id DESC LIMIT 1", (c["candidate_id"],)).fetchone() or [None])[0]))
    improvement = dict(overall=overall, plain_language=VER.PLAIN[overall], per_candidate=q(ctl.db, "SELECT scope,verdict,at_ms FROM pm_verdicts WHERE scope<>'OVERALL' ORDER BY verdict_id DESC LIMIT 200"),
                       history=q(ctl.db, "SELECT at_ms,verdict FROM pm_verdicts WHERE scope='OVERALL' ORDER BY verdict_id"), interventions=q(ctl.db, "SELECT at_ms,origin,description,ref FROM pm_interventions ORDER BY intervention_id DESC LIMIT 100"),
                       origin_counts=dict((r["origin"], r["n"]) for r in q(ctl.db, "SELECT origin,count(*) n FROM pm_candidates GROUP BY origin")), note="infrastructure repairs, historical data recovery and newly designed engines are never counted as autonomous learning")
    audit = dict(runs=q(ctl.db, "SELECT started_ms,finished_ms,mode,status,error FROM pm_runs ORDER BY run_id DESC LIMIT 100"), mode_log=q(ctl.db, "SELECT at_ms,mode,actor,reason FROM pm_mode_log ORDER BY mode_id DESC LIMIT 100"),
                 incidents=health["incidents"])
    from .evolution import integrity as INTEG
    integrity = INTEG.report(ctl.db)
    return dict(summary=summary, health=health, knowledge=knowledge(ctl), candidates=candidates(ctl, fs) if fs else dict(candidates=[], note="Fusion unreadable"), evidence=evidence,
                champions=champions(ctl, fs) if fs else dict(note="Fusion unreadable"), rollbacks=rollbacks, lineage=dict(items=lineage), improvement=improvement, audit=audit, integrity=integrity)


def _atomic(path, body):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".pub-", suffix=".tmp")
    with os.fdopen(fd, "wb") as f:
        f.write(body)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def publish(ctl):
    d = Path(ctl.paths.publish)
    d.mkdir(parents=True, exist_ok=True)
    secs = build(ctl)
    at = datetime.fromtimestamp(ctl.now / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    shas = {}
    for name in SECTIONS:
        body = (json.dumps(dict(schema_version=1, generated_at=at, data=secs[name]), sort_keys=True, indent=1, default=str) + "\n").encode()
        _atomic(d / f"{name}.json", body)
        shas[f"{name}.json"] = sha(body)
    manifest = (json.dumps(dict(schema_version=1, generated_at=at, data=dict(files=shas, protocol_sha=ctl.proto_sha, mode=ctl.mode())), sort_keys=True) + "\n").encode()
    _atomic(d / "manifest.json", manifest)
    return dict(generated_at=at, files=shas)
