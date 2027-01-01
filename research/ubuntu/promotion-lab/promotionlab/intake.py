"""Read-only intake of research findings. Each adapter opens its source read-only, keeps the source's own identity, never copies a ledger, and reports a connection state. Nothing is
written to any source. Findings are deduplicated by (producer, record, content digest); a changed record becomes a new revision that supersedes the old one."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from . import evidence as EVD
from . import routing
from .config import digest, dump
from .db import open_db

CONNECTED, ABSENT, UNREADABLE = "CONNECTED", "ABSENT", "UNREADABLE"


def finding(producer, origin_engine, source_database, source_record, body, evidence_class, **kw):
    f = dict(producer=producer, origin_engine=origin_engine, origin_version=None, origin_policy=None, source_database=str(source_database), source_record=str(source_record),
             source_protocol=None, candidate_ref=None, hypothesis_id=None, correction_id=None, parent_ref=None, asset=None, regime=None, decision_cutoff=None, training_cutoff=None,
             outcome_maturity=None, independent_count=0, evaluation_period=None, evaluation_result=None, limitations=[], category=None, flags=[], opportunities=[],
             execution="UNKNOWN", availability="UNKNOWN", downstream="UNKNOWN", validated=False, changes=None)
    f.update(kw)
    f.update(body=body, evidence_class=evidence_class)
    f["source_digest"] = kw.get("source_digest") or digest(body)
    return f


def _ro(path):
    p = Path(path)
    if not p.is_file():
        return None
    db = None
    try:
        db = open_db(p, readonly=True)
        db.execute("SELECT count(*) FROM sqlite_master").fetchone()          # forces the file header to be read: a non-database is reported, not trusted
        return db
    except sqlite3.Error:
        if db is not None:
            db.close()
        return False


def _rows(db, sql, args=()):
    try:
        return [dict(r) for r in db.execute(sql, args)]
    except sqlite3.Error:
        return []


# ---- Fusion's own candidates (correction-derived challengers, pattern challengers) and the independent evaluator's verdict on them -----------------------------------------------
def fusion(paths):
    db = _ro(paths.fusion_db)
    if db is None:
        return [], dict(state=ABSENT, source=str(paths.fusion_db))
    if db is False:
        return [], dict(state=UNREADABLE, source=str(paths.fusion_db))
    from . import fusionview as FV                                    # the independent evaluator's stored comparisons (read-only)
    reports = FV.reports(paths)
    out = []
    with closing(db):
        raw = _rows(db, "SELECT value FROM fusion_meta WHERE key='primary_portfolio_id'")
        primary = json.loads(raw[0]["value"]) if raw else "fusion-primary"          # Fusion stores meta values JSON-encoded
        for c in _rows(db, "SELECT c.*,o.origin,o.proposal_id FROM fusion_candidates c LEFT JOIN fusion_candidate_origin o ON o.candidate_id=c.candidate_id ORDER BY c.created_ms,c.candidate_id"):
            ev = _rows(db, "SELECT stage,verdict,evidence_class,body FROM fusion_candidate_events WHERE candidate_id=? ORDER BY event_id", (c["candidate_id"],))
            last = ev[-1] if ev else None
            pf = "fusion-challenger-" + c["candidate_id"].split("-")[1]
            rev = _rows(db, "SELECT conclusion,body,at_ms FROM fusion_reviews WHERE subject=? ORDER BY review_id DESC LIMIT 1", (pf,))
            rep = reports.get(("MATCHED_SINCE_START", pf, primary))
            body = rep["body"] if rep else (json.loads(rev[0]["body"]) if rev else {})
            conclusion = rep["conclusion"] if rep else (rev[0]["conclusion"] if rev else None)
            changes = json.loads(c["mutation"])
            cls = EVD.normalise(last["evidence_class"] if last else None)
            if last and last["verdict"] == "NOT_REPLAYABLE":
                cls = "HISTORICAL_ESTIMATE"
            if c["stage"] in ("PROSPECTIVE_SHADOW", "MONITORING", "AWAITING_AUTHORIZATION") and EVD.RANK[cls] < EVD.RANK["PROSPECTIVE_SHADOW"]:
                cls = "PROSPECTIVE_SHADOW"
            matched, weeks = int(body.get("matched") or 0), float(body.get("prospective_weeks") or 0)
            # the content digest uses coarse tiers so that a growing sample does not create a new revision every 4h slot
            coarse = dict(candidate=c["candidate_id"], status=c["status"], stage=c["stage"], conclusion=conclusion, matched_tier=0 if matched < 40 else 1 if matched < 100 else 2, weeks_tier=int(weeks >= 16),
                          events=[(e["stage"], e["verdict"]) for e in ev])
            out.append(finding("fusion", "fusion-lab", paths.fusion_db, c["candidate_id"], dict(coarse, policy=c["policy_id"], matched=matched, weeks=weeks), cls, source_digest=digest(coarse),
                               origin_policy=c["policy_id"], candidate_ref=c["candidate_id"], parent_ref=c["parent_policy"], hypothesis_id=c["hypothesis"], correction_id=c["proposal_id"],
                               category=routing.category_of(changes), changes=changes, independent_count=matched, evaluation_result=conclusion, evaluation_period="MATCHED_SINCE_START" if (rep or rev) else None,
                               validated=bool(conclusion in ("VALIDATED_IMPROVEMENT", "PROMOTION_ELIGIBLE_NOT_ENABLED", "PROMOTED")), execution="COMPLETE", availability="CONFIRMED", downstream="VERIFIED",
                               limitations=["Fusion's own candidate record; its own gates remain authoritative"]))
    return out, dict(state=CONNECTED, source=str(paths.fusion_db), records=len(out))


# ---- Decision Evaluation research proposals (the same inbox Fusion reads) ----------------------------------------------------------------------------------------------------------
def proposals(paths):
    return _inbox(paths, paths.inbox_dir, "decision-evaluation")


def evolution_proposals(paths):
    """Follow-up proposals this controller's own closed-loop package published. They use the same contract, the same review in Fusion and the same lifecycle as any other correction proposal;
    only the producer name differs, so lineage can tell them apart."""
    return _inbox(paths, getattr(paths, "evolution_inbox", paths.publish / "research-inbox"), "evolution")


def _inbox(paths, directory, producer):
    d = Path(directory)
    if not d.is_dir():
        return [], dict(state=ABSENT, source=str(d))
    out, bad = [], 0
    for f in sorted(d.glob("C-*.json"))[:200]:
        try:
            raw = f.read_bytes()
            doc = json.loads(raw)
            pid = str(doc["proposal_id"])
            changes = {k: [float(v[0]), float(v[1])] for k, v in (doc.get("changes") or {}).items()}
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            bad += 1
            continue
        q = doc.get("question") if isinstance(doc.get("question"), dict) else {}
        n = doc.get("independent_opportunities") or (q.get("recurring_pattern") or {}).get("independent") or 0
        out.append(finding(producer, producer, f, pid, doc, "HISTORICAL_ESTIMATE", source_digest=digest(raw.decode("utf-8", "replace")), category=routing.category_of(changes),
                           changes=changes, correction_id=pid, independent_count=int(n) if isinstance(n, (int, float)) else 0, hypothesis_id=str(doc.get("question_id") or q.get("question_id") or ""),
                           evaluation_result=str(doc.get("status") or ""), limitations=["a research proposal diagnosed on recorded decisions; it is not a validated improvement"],
                           flags=[x for x in (doc.get("flags") or []) if isinstance(x, str)]))
    return out, dict(state=CONNECTED, source=str(d), records=len(out), invalid=bad)


# ---- The depth evidence bridge: position-specific liquidity research, historical only -------------------------------------------------------------------------------------------------
def depth_bridge(paths):
    """Reads the newest snapshot of bridge.sqlite. One finding per asset cohort. Scenarios are NEVER independent observations: a cohort of 366 is one opportunity, an incomplete one is none."""
    db = _ro(paths.bridge_db)
    if db is None:
        return [], dict(state=ABSENT, source=str(paths.bridge_db))
    if db is False:
        return [], dict(state=UNREADABLE, source=str(paths.bridge_db))
    out = []
    with closing(db):
        snap = _rows(db, "SELECT s.id,s.at,s.summary FROM snapshots s JOIN ticks t ON t.snapshot_id=s.id ORDER BY t.at DESC LIMIT 1")
        if not snap:
            return [], dict(state=CONNECTED, source=str(paths.bridge_db), records=0)
        try:
            summary = json.loads(snap[0]["summary"])
            audit = summary["audit"]
        except (ValueError, KeyError, TypeError):
            return [], dict(state=UNREADABLE, source=str(paths.bridge_db), detail="the snapshot summary is not readable")
        for a in audit:
            if not isinstance(a, dict) or "asset" not in a or "target" not in a:
                continue
            ok = bool(a.get("eligible"))
            n = int(a.get("n") or 0)
            original = int(a.get("original") or 0)
            opp = dict(asset=a["asset"], decision_cutoff=a["target"], role="COUNTED" if ok else "EXCLUDED", scenarios=n, reason=None if ok else str(a.get("reason") or "partial_or_unconfirmed"))
            flags = [] if ok else ["INCOMPLETE_EVIDENCE", "PATH_COVERAGE_GAP"] if "partial" in str(a.get("reason", "")) or "incomplete" in str(a.get("reason", "")) else ["INCOMPLETE_EVIDENCE"]
            out.append(finding("depth-evidence", "depth-evidence-v1", paths.bridge_db, f"{snap[0]['id']}:{a['asset']}:{a['target']}", dict(audit=a, snapshot=snap[0]["id"], summary_mode=summary.get("mode")),
                               "HISTORICAL_EXECUTION_SIMULATION" if ok else "HISTORICAL_ESTIMATE", asset=a["asset"], decision_cutoff=a["target"], category="LIQUIDITY_EXECUTION",
                               independent_count=1 if ok else 0, opportunities=[opp], flags=flags, execution="COMPLETE" if ok else "PARTIAL", availability="RECONSTRUCTED", downstream="UNKNOWN",
                               origin_policy="depth-paper-v1", evaluation_result=("MISSED_PROFIT_HYPOTHETICAL" if ok else "EXCLUDED"),
                               limitations=["reconstructed after outcomes were known; downstream policy gates are unverified; confers no prospective credit",
                                            f"{n} scenarios = {1 if ok else 0} independent opportunity ({original} original-direction, {n - original} controls)" if ok else f"{n} scenarios excluded: {opp['reason']}"]))
    return out, dict(state=CONNECTED, source=str(paths.bridge_db), records=len(out), snapshot=snap[0]["id"])


# ---- Historical replay publication (read-only sections written atomically by replay-lab) ----------------------------------------------------------------------------------------------
def replay(paths):
    d = Path(paths.replay_dir)
    mf = d / "manifest.json"
    if not mf.is_file():
        return [], dict(state=ABSENT, source=str(d))
    try:
        manifest = json.loads(mf.read_bytes())["data"]
        exps = json.loads((d / "experiments.json").read_bytes())["data"]["experiments"]
    except (OSError, ValueError, KeyError, TypeError):
        return [], dict(state=UNREADABLE, source=str(d))
    out = []
    for e in exps:
        lvls = {o.get("evidence_level") for o in e.get("outcomes", [])}
        cls = "HISTORICAL_EXECUTION_SIMULATION" if "LEVEL_3_EXECUTION" in lvls else "HISTORICAL_ESTIMATE"
        flags = ["INCOMPLETE_EVIDENCE"] if e.get("invalidated") or lvls <= {"LEVEL_1_CANDLE"} else []
        out.append(finding("historical-replay", "replay-lab", d / "experiments.json", e["experiment_id"], dict(experiment=e["experiment_id"], kind=e.get("kind"), decisions=e.get("decisions"), levels=sorted(l for l in lvls if l)),
                           cls, category=None, independent_count=0, flags=flags, execution="COMPLETE" if cls == "HISTORICAL_EXECUTION_SIMULATION" else "PARTIAL", availability="RECONSTRUCTED",
                           limitations=["replay publishes experiment totals, not opportunity identities: counted as 0 independent opportunities until it does", "historical replay can never supply prospective weeks"],
                           evaluation_result="INVALIDATED" if e.get("invalidated") else None))
    return out, dict(state=CONNECTED, source=str(d), records=len(out), manifest_protocol=manifest.get("protocol_sha"))


# ---- Leverage research (read-only, off unless the operator switch exists) ----------------------------------------------------------------------------------------------------------
LEVERAGE_MIN_INDEPENDENT = 100   # the matched-opportunity floor; a smaller count is reported, and the finding is marked INCOMPLETE_EVIDENCE


def leverage(paths):
    """Leverage-lab evaluations as RESEARCH findings. Raw leverage outcomes are never passed on: a finding carries the evaluation's own conclusion and the number of INDEPENDENT
    OPPORTUNITIES behind it (never scenarios; an example with no cells is quarantined and not counted). Nothing here has a Fusion receiver: the route for LEVERAGE_SELECTION is
    unsupported, so a finding cannot become a candidate and no leverage rule is changed. Fusion keeps its own 1x-20x search and the 20x ceiling."""
    flag = getattr(paths, "leverage_flag", None)
    if flag is None or not Path(flag).is_file():
        return [], dict(state=ABSENT, source=str(paths.leverage_db), detail="operator switch leverage_intake.enabled is absent; leverage research is not read")
    db = _ro(paths.leverage_db)
    if db is None:
        return [], dict(state=ABSENT, source=str(paths.leverage_db))
    if db is False:
        return [], dict(state=UNREADABLE, source=str(paths.leverage_db))
    out = []
    with closing(db):
        # the same rule as the integrity census (evolution/integrity.py census_leverage): an example is usable when it holds cells or a RECOVERED supplement supplies them
        ex = _rows(db, "SELECT opportunity_id,independent,cells FROM leverage_learning_examples")
        supp = {r["opportunity_id"] for r in _rows(db, "SELECT opportunity_id,cells FROM leverage_learning_supplements") if r["cells"] not in (None, "", "{}", "[]")}
        has = lambda r: r["cells"] not in (None, "", "{}", "[]") or r["opportunity_id"] in supp
        usable = sum(1 for r in ex if r["independent"] and has(r))
        empty = sum(1 for r in ex if not has(r))
        for ev in _rows(db, "SELECT evaluation_id,at_ms,window,subject,versus,question,conclusion,body FROM leverage_evaluations ORDER BY evaluation_id"):
            flags = ["RESEARCH_ONLY", "NO_FUSION_RECEIVER"] + ([] if usable >= LEVERAGE_MIN_INDEPENDENT else ["INCOMPLETE_EVIDENCE"]) + ([f"EMPTY_EXAMPLES_QUARANTINED:{empty}"] if empty else [])
            out.append(finding("leverage-exploration", "leverage-lab", paths.leverage_db, f"evaluation:{ev['evaluation_id']}", dict(subject=ev["subject"], versus=ev["versus"], window=ev["window"], question=ev["question"], conclusion=ev["conclusion"]),
                               "HISTORICAL_ESTIMATE", category="LEVERAGE_SELECTION", independent_count=usable, flags=flags, evaluation_result=ev["conclusion"], evaluation_period=ev["window"],
                               execution="UNKNOWN", availability="RECONSTRUCTED", downstream="UNKNOWN", origin_policy=str(ev["subject"]),
                               limitations=["leverage research evidence only: Fusion has no receiver for a leverage rule and the 20x ceiling is fixed",
                                            f"{usable} independent opportunities with cells; {empty} empty example(s) quarantined; scenarios are never counted as observations"]))
    return out, dict(state=CONNECTED, source=str(paths.leverage_db), records=len(out), independent_opportunities=usable, quarantined_empty=empty)


ADAPTERS = (("fusion", fusion), ("decision-evaluation", proposals), ("evolution", evolution_proposals), ("depth-evidence", depth_bridge), ("historical-replay", replay), ("leverage-exploration", leverage))


def gather(paths):
    findings, status = [], {}
    for name, fn in ADAPTERS:
        try:
            f, s = fn(paths)
        except Exception as e:                                    # one broken producer never stops the others and is reported, not hidden
            f, s = [], dict(state=UNREADABLE, detail=f"{type(e).__name__}: {e}"[:200])
        findings += f
        status[name] = s
    return findings, status


def ingest(db, now, protocol, findings):
    """Idempotent. Returns counts. A repeated digest records nothing; a changed record for the same source record becomes a revision that supersedes the earlier finding."""
    counts = dict(new=0, duplicate=0, revisions=0, quarantined=0)
    for f in findings:
        fid = "F-" + digest([f["producer"], f["source_record"], f["source_digest"]])[:20]
        if db.execute("SELECT 1 FROM pm_findings WHERE finding_id=?", (fid,)).fetchone():
            counts["duplicate"] += 1
            continue
        prev = db.execute("SELECT finding_id FROM pm_findings WHERE producer=? AND source_record=? ORDER BY first_seen_ms DESC,rowid DESC LIMIT 1", (f["producer"], f["source_record"])).fetchone()
        if f["evidence_class"] not in EVD.CLASSES:
            f["evidence_class"] = "HISTORICAL_ESTIMATE"
        body = dict(f["body"], changes=f.get("changes"), flags=f.get("flags", []))
        db.execute("INSERT INTO pm_findings VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (fid, f["producer"], f["origin_engine"], f["origin_version"], f["origin_policy"], f["source_database"], f["source_record"], f["source_digest"], f["source_protocol"], f["candidate_ref"],
                    f["hypothesis_id"], f["correction_id"], prev[0] if prev else f["parent_ref"], f["asset"], f["regime"], f["decision_cutoff"], f["training_cutoff"], f["outcome_maturity"],
                    f["evidence_class"], int(f["independent_count"]), f["evaluation_period"], f["evaluation_result"], dump(f["limitations"]), f["category"], dump(body), now))
        db.execute("INSERT INTO pm_finding_status(finding_id,status,reason,at_ms) VALUES(?,?,?,?)", (fid, "RECEIVED", None, now))
        if prev:
            db.execute("INSERT OR IGNORE INTO pm_finding_status(finding_id,status,reason,at_ms) VALUES(?,?,?,?)", (prev[0], "SUPERSEDED", f"revision {fid}", now))
            counts["revisions"] += 1
        counts["new"] += 1
        # independent opportunity accounting: scenarios never add to the count
        for o in f["opportunities"]:
            oid = EVD.opportunity_id(o["asset"], o["decision_cutoff"])
            db.execute("INSERT OR IGNORE INTO pm_opportunities VALUES(?,?,?,?)", (oid, o["asset"], o["decision_cutoff"], now))
            db.execute("INSERT OR IGNORE INTO pm_finding_opps VALUES(?,?,?,?,?)", (fid, oid, o["role"], int(o["scenarios"]), o.get("reason")))
        dims = EVD.dimensions(f["evidence_class"], f.get("flags", []), f["independent_count"], f["execution"], f["availability"], f["downstream"], f["validated"], protocol)
        perm, why = EVD.permission(f["evidence_class"], dims)
        db.execute("INSERT INTO pm_evidence VALUES(?,?,?,?,?,?)", (fid, f["evidence_class"], dump(dims), dump(dict(permitted=perm, reasons=why)), dump(dims["blocking_flags"]), now))
        if dims["blocking_flags"]:
            db.execute("INSERT INTO pm_finding_status(finding_id,status,reason,at_ms) VALUES(?,?,?,?)", (fid, "QUARANTINED", "blocking evidence flags: " + ", ".join(dims["blocking_flags"]), now))
            counts["quarantined"] += 1
        else:
            db.execute("INSERT INTO pm_finding_status(finding_id,status,reason,at_ms) VALUES(?,?,?,?)", (fid, "SCREENED", None, now))
    return counts
