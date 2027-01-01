"""Evidence integrity: JEV questioning the reliability of its own conclusions before it learns from them.

It reuses the existing architecture and adds no engine, scheduler or database: it runs from the controller's own scheduled tick (`Controller._evolution`), reads the other engines' databases
read-only, writes only to this lab's append-only tables (m006) and records what it learned in the existing research memory (`ev_memory`).

    census     per component: raw records, unique observations, unique opportunities, independent evidence, and what the component itself reports. Unknown is None, never 0.
    detect     deterministic invariants for what is mathematically certain (a repeated row is repeated; a count cannot exceed what is underneath it; evidence cannot be used before it existed).
               A ratio between raw and unique records is NOT a failure by itself: several policies, portfolios and leverage scenarios per opportunity are intentional, so a component declares
               its expected multiplicity and only what exceeds it is flagged.
    investigate each finding becomes a record: where, what was expected, what was observed, how severe, what it estimated to cost statistically, competing explanations tested against the data,
               what it affected, what correction is allowed, and how the correction will be verified.
    correct    only append-only, authorised actions (a superseding interpretation; blocking the affected evidence from promotion). The original evidence is never rewritten or deleted, source
               code, validation rules, security controls and promotion permissions are never touched.
    verify     a correction is closed only after a LATER run still reproduces the corrected figures and the violation has not grown. A violation that grows after a correction means that correction did
               not work: it is remembered as failed, an equivalent retry is refused, a bounded alternative is tried, and when none is left the finding is escalated to a person.
    remember   a problem that returns is the SAME finding reopened; the actions that worked for earlier findings of the same kind are tried first, those that failed are not repeated.
"""
import json
import math
import sqlite3
from pathlib import Path

from . import identity as ID
from . import store as ST

HISTORICAL = "HISTORICAL_RECONSTRUCTION"
MATERIAL_AREAS = frozenset({"TRAINING_POPULATIONS", "LEARNED_PARAMETERS", "FORECAST_SELECTION", "STATISTICAL_CONFIDENCE", "CANDIDATE_REJECTION", "CANDIDATE_PROMOTION", "PAPER_TRADING_DECISIONS",
                            "IMPROVEMENT_CLAIMS"})
LIMITS = dict(max_findings_per_run=20, max_attempts=3, max_oscillation_checks=2000, enabled_meta="integrity_enabled")
OPEN_STATES = ("DETECTED", "INVESTIGATED", "REOPENED", "GATE_BLOCKED", "ESCALATED", "NEEDS_REVIEW")
# the allowed correction ladder, safest first. None of them edits evidence, code, rules or permissions.
LADDER = ("APPEND_CORRECTED_INTERPRETATION", "BLOCK_AFFECTED_EVIDENCE_FROM_PROMOTION")


def ro(path):
    """A read-only handle that can never write (the controller's own `open_db(readonly=True)`, including its bounded snapshot fallback for a stale journal), or None when the source does not exist
    or cannot be read: a missing source is a degraded run, not a failure and not a zero."""
    from .. import db as DB
    p = Path(path)
    if not p.is_file():
        return None
    try:
        return DB.open_db(p, readonly=True)
    except (sqlite3.Error, OSError):
        return None


def _tables(db):
    return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def unavailable(component, why):
    return dict(component=component, available=False, reason=why, raw=None, unique_observations=None, unique_opportunities=None, independent=None, reported=None, detail={}, multiplicity=1)


# ---- census providers --------------------------------------------------------------------------------------------------------------------------------------------------
_DE_COLS = ("financial_outcome", "alt_outcome", "realized_net_usd", "alt_name", "alt_net_usd", "alt_margin_usd", "alt_evidence", "alt_mae_usd", "hindsight_cell", "hindsight_net_usd", "quality",
            "learning_disposition", "root_causes", "supporting", "limitations", "evidence_provenance")


def census_decision_evaluation(ctx):
    """Evaluation revisions against what they SAY. A revision that repeats the content of an earlier one (ignoring its time and number) is redundant; a content that reappears after a different one
    is an oscillation."""
    db = ro(ctx["paths"].decision_evaluation_db)
    if db is None or "decision_evaluations" not in _tables(db):
        return unavailable("decision-evaluation", "the Decision Evaluation database is not readable")
    cols = ",".join(_DE_COLS)
    tup = f"json_array({cols})"
    try:                                                                                   # counted by the database: the cost is one grouped scan, not a row-by-row digest in Python
        raw, decisions = db.execute("SELECT count(*),count(DISTINCT review_id) FROM decision_evaluations").fetchone()
        per = db.execute(f"SELECT review_id,count(*) n,count(DISTINCT {tup}) d FROM decision_evaluations GROUP BY review_id").fetchall()
    except sqlite3.Error as e:
        db.close()
        return unavailable("decision-evaluation", f"unreadable: {type(e).__name__}")
    contents = sum(r["d"] for r in per)
    worst = max((r["n"] for r in per), default=0)
    repeated = [r["review_id"] for r in per if r["n"] > r["d"]]
    osc = set()
    for rid in repeated[:LIMITS["max_oscillation_checks"]]:                               # a sequence is only needed where a content repeats
        seq = [ID.semantic_digest({c: r[c] for c in _DE_COLS}) for r in db.execute(f"SELECT {cols} FROM decision_evaluations WHERE review_id=? ORDER BY rev", (rid,))]
        if any(seq[i] == seq[i - 2] and seq[i] != seq[i - 1] for i in range(2, len(seq))):
            osc.add(rid)
    db.close()
    return dict(component="decision-evaluation", available=True, raw=raw, unique_observations=contents, unique_opportunities=decisions, independent=decisions, reported=None, multiplicity=None,
                detail=dict(decisions=decisions, distinct_contents=contents, redundant=raw - contents, oscillating_decisions=len(osc), most_revisions=worst, repeated_identical=len(repeated)))


def census_leverage(ctx):
    """Learning examples against the usable evidence they hold, and against what the engine publishes as ready."""
    paths = ctx["paths"]
    db = ro(paths.leverage_db)
    if db is None or "leverage_learning_examples" not in _tables(db):
        return unavailable("leverage", "the Leverage database is not readable")
    t = _tables(db)
    ex = db.execute("SELECT opportunity_id,cells FROM leverage_learning_examples").fetchall()
    supp = {}
    if "leverage_learning_supplements" in t:
        for r in db.execute("SELECT opportunity_id,cells FROM leverage_learning_supplements"):
            supp.setdefault(r["opportunity_id"], set()).update(json.loads(r["cells"]))
    usable = sum(1 for r in ex if json.loads(r["cells"]) or supp.get(r["opportunity_id"]))
    before = 0
    if "leverage_learning_supplements" in t:                                              # a supplement may never predate the settlement it reports
        before = db.execute("SELECT count(*) FROM leverage_learning_supplements s JOIN leverage_scenario_results r ON r.scenario_id=s.scenario_id WHERE s.known_ms<r.settled_ms").fetchone()[0]
    registered = db.execute("SELECT count(*) FROM leverage_opportunities").fetchone()[0]
    scen = db.execute("SELECT count(*) FROM leverage_scenario_results").fetchone()[0]
    db.close()
    reported = None
    try:
        s = json.loads(Path(paths.leverage_summary).read_text())
        o = (s.get("data") or s).get("opportunities") or {}
        reported = o.get("ready")
    except (OSError, ValueError, AttributeError):
        reported = None
    return dict(component="leverage", available=True, raw=scen, unique_observations=scen, unique_opportunities=registered, independent=usable, reported=reported, multiplicity=None,
                detail=dict(examples_recorded=len(ex), usable=usable, empty=len(ex) - usable, registered=registered, settled_scenarios=scen, recovered=sum(1 for r in ex if not json.loads(r["cells"]) and supp.get(r["opportunity_id"])),
                            supplements_before_availability=before, reported_ready=reported))


def census_studies(ctx):
    """Registered historical studies: raw rows are the sum of their populations, independent evidence is the union of their opportunities."""
    db = ctx["db"]
    studies = [dict(r) for r in db.execute("SELECT study_id,kind,n,population_digest,evidence_class FROM ev_studies ORDER BY study_id")]
    if not studies:
        return dict(component="studies", available=True, raw=0, unique_observations=0, unique_opportunities=0, independent=0, reported=None, multiplicity=None, detail=dict(studies=[], groups=[]))
    keys = {s["study_id"]: {(r["asset"], r["slot"]) for r in db.execute("SELECT asset,slot FROM ev_study_population WHERE study_id=?", (s["study_id"],))} for s in studies}
    exact = {k for k, v in keys.items() if v}
    union = set().union(*keys.values()) if keys else set()
    raw = sum(s["n"] for s in studies)
    pairs = []
    ids = [s["study_id"] for s in studies]
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            if a in exact and b in exact:
                shared = len(keys[a] & keys[b])
                pairs.append(dict(a=a, b=b, shared=shared, only_a=len(keys[a]) - shared, only_b=len(keys[b]) - shared, overlap="FULL" if shared == len(keys[a]) == len(keys[b]) else "PARTIAL" if shared else "NONE", exact=True))
            else:
                same = next(s for s in studies if s["study_id"] == a)["population_digest"] == next(s for s in studies if s["study_id"] == b)["population_digest"]
                pairs.append(dict(a=a, b=b, shared=None, overlap="FULL" if same else "UNKNOWN", exact=False))
    n_union = len(union) if len(exact) == len(ids) else None
    if n_union is None:                                                                    # keys missing for some study: only fully identical populations can be collapsed, honestly
        n_union = sum(s["n"] for s in {s["population_digest"]: s for s in studies}.values())
    classes = sorted({s["evidence_class"] for s in studies})
    return dict(component="studies", available=True, raw=raw, unique_observations=raw, unique_opportunities=n_union, independent=n_union, reported=None, multiplicity=None,
                detail=dict(studies=[dict(study_id=s["study_id"], kind=s["kind"], n=s["n"], evidence_class=s["evidence_class"]) for s in studies], pairs=pairs, keys_exact=len(exact) == len(ids), evidence_classes=classes))


def census_quarantine(ctx):
    db = ctx["db"]
    n = {r[0]: r[1] for r in db.execute("SELECT kind,count(*) FROM ev_evidence_quarantine GROUP BY kind")}
    return dict(component="learner-ingestion", available=True, raw=sum(n.values()), unique_observations=None, unique_opportunities=None, independent=None, reported=None, multiplicity=None,
                detail=dict(identical_dropped=n.get("IDENTICAL_DUPLICATE_DROPPED", 0), conflicts_quarantined=n.get("CONFLICTING_DUPLICATE_QUARANTINED", 0)))


def census_exposure(ctx):
    """Confirmation experiments whose evaluation window lies inside a population that was used to choose the hypothesis."""
    db = ctx["db"]
    out = []
    for r in db.execute("SELECT experiment_id,request FROM ev_experiment_requests"):
        q = json.loads(r["request"])
        kind = (q.get("decision_parameters") or {}).get("kind")
        if kind not in ("CORRECTION", "FORECAST_CONFIGURATION"):
            continue
        a, b = q.get("first_slot"), q.get("last_slot")
        if a is None or b is None:
            continue
        hit = db.execute("SELECT experiment_id FROM ev_exposure WHERE role='SELECTION_EXPOSED' AND experiment_id<>? AND range_start<=? AND range_end>?", (r["experiment_id"], b, a)).fetchall()
        if hit:
            out.append(dict(experiment=r["experiment_id"], window=[a, b], exposed_by=sorted({h[0] for h in hit})))
    return dict(component="experiments", available=True, raw=db.execute("SELECT count(*) FROM ev_experiment_requests").fetchone()[0], unique_observations=None, unique_opportunities=None,
                independent=None, reported=None, multiplicity=None, detail=dict(evaluated_on_exposed=out))


PROVIDERS = {"decision-evaluation": census_decision_evaluation, "leverage": census_leverage, "studies": census_studies, "learner-ingestion": census_quarantine, "experiments": census_exposure}


def register_provider(name, fn):
    """Other analytical models are developed independently: a provider returns the census dict above for its component and every detector applies. No other change is needed."""
    PROVIDERS[name] = fn


def take_census(ctx):
    out = {}
    for name, fn in sorted(PROVIDERS.items()):
        try:
            out[name] = fn(ctx)
        except Exception as e:                                                             # one unreadable component never stops the audit of the others
            out[name] = unavailable(name, f"{type(e).__name__}: {e}"[:160])
    return out


# ---- detection ---------------------------------------------------------------------------------------------------------------------------------------------------------
def _f(component, kind, subject, severity, violation, expected, observed, areas, explanations, evidence, corrected, impact):
    return dict(component=component, kind=kind, subject=subject, severity=severity, violation=violation, expected=expected, observed=observed, areas=sorted(areas),
                material=bool(set(areas) & MATERIAL_AREAS), explanations=explanations, evidence=evidence, corrected=corrected, impact=impact)


def se_understatement(raw, independent):
    return round(math.sqrt(raw / independent), 3) if raw and independent else None


def detect(census, previous=None):
    """Findings as plain dicts. `violation` is the integer measure the lifecycle watches: it must stop growing once a correction works."""
    out = []
    de = census.get("decision-evaluation")
    if de and de["available"] and de["detail"]["redundant"] > 0:
        d = de["detail"]
        out.append(_f("decision-evaluation", "REDUNDANT_REVISIONS", "evaluation revisions", "MEDIUM" if d["redundant"] > d["distinct_contents"] * 0.25 else "LOW", d["redundant"],
                      "a new revision exists only when the evaluation says something different", f"{de['raw']} revisions hold {d['distinct_contents']} distinct contents for {d['decisions']} decisions; {d['redundant']} repeat an earlier content",
                      ["REPORTING", "HISTORICAL_CONCLUSIONS"],
                      [dict(explanation="a retried unresolved decision writes a revision each run", supported=d["repeated_identical"] > 0, test="a decision holds the same content more than once"),
                       dict(explanation="a recurring-weakness label and the retry alternate", supported=d["oscillating_decisions"] > 0, test="a content returns after a different one (A,B,A)"),
                       dict(explanation="only timestamps or numbering change", supported=d["repeated_identical"] > 0, test="contents are equal once operational fields are ignored")],
                      dict(decisions=d["decisions"], oscillating=d["oscillating_decisions"], most_revisions=d["most_revisions"]),
                      dict(raw=de["raw"], unique_decisions=d["decisions"], distinct_contents=d["distinct_contents"], redundant=d["redundant"]),
                      dict(se_understatement_if_counted_as_evidence=se_understatement(de["raw"], d["distinct_contents"]),
                           note="pattern discovery selects the latest revision, so the statistical damage is limited; the recording itself is the defect")))
    lv = census.get("leverage")
    if lv and lv["available"]:
        d = lv["detail"]
        if lv["reported"] is not None and d["empty"] > 0 and lv["reported"] > d["usable"]:
            out.append(_f("leverage", "EMPTY_EXAMPLES_REPORTED_AS_USABLE", "learning examples", "MEDIUM", lv["reported"] - d["usable"],
                          "only examples holding at least one usable outcome are ready for learning", f"{lv['reported']} examples are published as ready; {d['usable']} hold a usable outcome and {d['empty']} are empty",
                          ["REPORTING", "STATISTICAL_CONFIDENCE"],
                          [dict(explanation="an example is created when the settlement queue drains, whatever it settled to", supported=d["empty"] > 0, test="empty examples exist"),
                           dict(explanation="the learner statistics are inflated", supported=False, test="an empty example adds nothing to any per-cell statistic; only the example counter moves")],
                          dict(registered=d["registered"], examples=d["examples_recorded"]), dict(registered=d["registered"], usable=d["usable"], empty=d["empty"], recovered=d["recovered"]),
                          dict(se_understatement_if_counted_as_evidence=se_understatement(lv["reported"], d["usable"]), note="claims made from the example count are overstated; learned cell statistics are not")))
        if d["supplements_before_availability"] > 0:
            out.append(_f("leverage", "EVIDENCE_BEFORE_AVAILABILITY", "recovered outcomes", "HIGH", d["supplements_before_availability"], "recovered evidence is usable only from the time it was settled",
                          f"{d['supplements_before_availability']} recovered outcomes carry an availability time earlier than their settlement", ["TRAINING_POPULATIONS", "LEARNED_PARAMETERS"],
                          [dict(explanation="the availability time was set from the horizon instead of the settlement", supported=True, test="known_ms < settled_ms")], dict(), dict(count=d["supplements_before_availability"]), dict()))
    st = census.get("studies")
    if st and st["available"] and st["detail"].get("pairs"):
        shared = [p for p in st["detail"]["pairs"] if p["overlap"] in ("FULL", "PARTIAL")]
        if shared:
            dup = st["raw"] - st["unique_opportunities"]
            out.append(_f("studies", "STUDY_POPULATION_OVERLAP", "registered studies", "HIGH" if any(p["overlap"] == "FULL" for p in shared) else "MEDIUM", max(dup, 1),
                          "records from different studies are independent only where they describe different market events",
                          f"{st['raw']} study records describe {st['unique_opportunities']} unique opportunities; {len(shared)} study pair(s) overlap ({', '.join(sorted({p['overlap'] for p in shared}))})",
                          ["STATISTICAL_CONFIDENCE", "IMPROVEMENT_CLAIMS"],
                          [dict(explanation="two studies are treatments of one population (legitimate to compare, not to add)", supported=True, test="the populations share opportunity keys"),
                           dict(explanation="the studies are independent replications", supported=False, test="shared opportunities share forecasts and realised outcomes")],
                          dict(pairs=[dict(a=p["a"], b=p["b"], overlap=p["overlap"], shared=p.get("shared")) for p in shared]), dict(raw=st["raw"], unique_opportunities=st["unique_opportunities"], independent_studies_claimable=0 if shared else None),
                          dict(se_understatement_if_counted_as_evidence=se_understatement(st["raw"], st["unique_opportunities"]), note="agreement between overlapping studies is one observation, not two")))
        if not st["detail"].get("keys_exact", True) and not shared and len(st["detail"]["studies"]) > 1:
            pass                                                                            # unknown overlap is reported by the census; it is not a violation
    qr = census.get("learner-ingestion")
    if qr and qr["available"] and qr["detail"]["conflicts_quarantined"] > 0:
        out.append(_f("learner-ingestion", "CONFLICTING_OBSERVATIONS", "conflicting versions of one observation", "HIGH", qr["detail"]["conflicts_quarantined"],
                      "one observation has one version", f"{qr['detail']['conflicts_quarantined']} observations have contradictory versions and were excluded from learning", ["TRAINING_POPULATIONS"],
                      [dict(explanation="a source re-exported different content", supported=True, test="different digests for one (slot, asset)")], dict(), dict(quarantined=qr["detail"]["conflicts_quarantined"]), dict()))
    ex = census.get("experiments")
    if ex and ex["available"] and ex["detail"]["evaluated_on_exposed"]:
        n = len(ex["detail"]["evaluated_on_exposed"])
        out.append(_f("experiments", "EVALUATED_ON_EXPOSED_POPULATION", "confirmation experiments", "HIGH", n, "a correction is confirmed on opportunities that did not choose it",
                      f"{n} confirmation experiment(s) were evaluated on a population that was used to select the hypothesis", ["IMPROVEMENT_CLAIMS", "CANDIDATE_PROMOTION"],
                      [dict(explanation="the window was not checked against recorded exposure", supported=True, test="window intersects a SELECTION_EXPOSED range")], dict(experiments=ex["detail"]["evaluated_on_exposed"]),
                      dict(experiments=n), dict()))
    for name, c in sorted(census.items()):                                                  # raw records beyond what the component's DECLARED multiplicity explains
        if not c["available"] or c["multiplicity"] is None or None in (c["raw"], c["unique_opportunities"]):
            continue
        extra = c["raw"] - c["unique_opportunities"] * c["multiplicity"]
        if extra > 0:
            out.append(_f(name, "UNEXPLAINED_MULTIPLICITY", "raw records", "HIGH", extra, "raw records never exceed unique opportunities times the declared multiplicity (policies, portfolios, scenarios)",
                          f"{c['raw']} raw records describe {c['unique_opportunities']} unique opportunities with a declared multiplicity of {c['multiplicity']}; {extra} records are unexplained",
                          ["TRAINING_POPULATIONS", "STATISTICAL_CONFIDENCE"],
                          [dict(explanation="retries or re-exports are recorded as new evidence", supported=True, test="raw exceeds unique times the declared multiplicity")], dict(raw=c["raw"], unique=c["unique_opportunities"]),
                          dict(raw=c["raw"], unique_opportunities=c["unique_opportunities"], multiplicity=c["multiplicity"]),
                          dict(se_understatement_if_counted_as_evidence=se_understatement(c["raw"], c["unique_opportunities"] * c["multiplicity"]))))
    return out


# ---- the investigation lifecycle -------------------------------------------------------------------------------------------------------------------------------------------
def finding_id(component, kind, subject):
    return "IF-" + ID.digest([component, kind, subject], 16)


def state_of(db, fid):
    r = db.execute("SELECT state,detail FROM ev_integrity_events WHERE finding_id=? ORDER BY event_id DESC LIMIT 1", (fid,)).fetchone()
    return (r["state"], json.loads(r["detail"] or "{}")) if r else (None, {})


def _event(db, fid, state, now, detail, idem):
    cur = db.execute("INSERT OR IGNORE INTO ev_integrity_events(finding_id,state,at_ms,detail,idem) VALUES(?,?,?,?,?)", (fid, state, now, json.dumps(detail, sort_keys=True, default=str), idem))
    return cur.rowcount > 0


def history(db, fid):
    return [dict(state=r["state"], at_ms=r["at_ms"], detail=json.loads(r["detail"] or "{}")) for r in db.execute("SELECT state,at_ms,detail FROM ev_integrity_events WHERE finding_id=? ORDER BY event_id", (fid,))]


def _failed_actions(db, fid):
    return {r["key"].split("|", 1)[1] for r in db.execute("SELECT key FROM ev_memory WHERE kind='INTEGRITY_CORRECTION' AND outcome='FAILED' AND key LIKE ?", (fid + "|%",))}


def _worked_for_kind(db, kind):
    """Actions that closed an earlier finding of this kind (any component): what JEV has already learned works."""
    return [r["key"].split("|", 2)[2] for r in db.execute("SELECT key FROM ev_memory WHERE kind='INTEGRITY_CORRECTION' AND outcome='VERIFIED' AND key LIKE ?", ("%|" + kind + "|%",))]


def plan(db, f, fid):
    """The next correction to try: the ladder, with what worked for this KIND before first, and anything that already failed for THIS finding removed. None when nothing safe is left."""
    failed = _failed_actions(db, fid)
    order = [a for a in _worked_for_kind(db, f["kind"]) if a in LADDER] + list(LADDER)
    seen = []
    for a in order:
        if a not in seen:
            seen.append(a)
    for a in seen:
        if a not in failed:
            return a
    return None


def _investigation(db, f, now, fid):
    related = [dict(component=r["component"], finding=r["finding_id"]) for r in db.execute("SELECT finding_id,component FROM ev_integrity_findings WHERE kind=? AND finding_id<>?", (f["kind"], fid))]
    prior = ST.recall(db, "INTEGRITY_PROBLEM", f["component"] + "|" + f["kind"])
    return dict(detected_ms=now, component=f["component"], population=f["subject"], evidence_identities=f["evidence"], expected=f["expected"], observed=f["observed"], severity=f["severity"],
                estimated_statistical_impact=f["impact"], competing_explanations=f["explanations"], root_cause=[e["explanation"] for e in f["explanations"] if e["supported"]] or ["not established from the available evidence"],
                affected=f["areas"], material=f["material"], related_findings=related, earlier_occurrences=len(prior),
                reasoning="a violation of a deterministic invariant" if f["kind"] != "GROWTH_WITHOUT_EVIDENCE" else "a statistical pattern that the declared multiplicity does not explain",
                verification="a later run must reproduce the corrected figures and the violation must not have grown")


def _apply(db, f, fid, action, now):
    if action == "APPEND_CORRECTED_INTERPRETATION":
        body = json.dumps(f["corrected"], sort_keys=True)
        orig = ID.digest(f["evidence"] | dict(observed=f["observed"]) if isinstance(f["evidence"], dict) else f["observed"], 24)
        db.execute("INSERT OR IGNORE INTO ev_integrity_supersessions(finding_id,subject_kind,subject_id,original_digest,corrected,reason,at_ms) VALUES(?,?,?,?,?,?,?)",
                   (fid, f["kind"], f["component"] + "/" + f["subject"], orig, body, "a corrected interpretation is appended; the original records are untouched", now))
        return dict(action=action, corrected=f["corrected"])
    if action == "BLOCK_AFFECTED_EVIDENCE_FROM_PROMOTION":
        return dict(action=action, blocks=f["component"], note="the promotion gate refuses claims that rest on this component until the finding is verified")
    raise ValueError(action)


def process(db, now, findings, limits=None):
    """Advance every finding one step. Returns a summary. Idempotent per (finding, state, run) and bounded."""
    lim = dict(LIMITS, **(limits or {}))
    out = dict(detected=0, corrected=0, verified=0, closed=0, reopened=0, escalated=0, unchanged=0)
    seen_now = {finding_id(f["component"], f["kind"], f["subject"]): f for f in findings}
    for fid, f in list(seen_now.items())[:lim["max_findings_per_run"]]:
        if not db.execute("SELECT 1 FROM ev_integrity_findings WHERE finding_id=?", (fid,)).fetchone():
            db.execute("INSERT INTO ev_integrity_findings VALUES(?,?,?,?,?,?,?)", (fid, f["component"], f["kind"], f["subject"], f["severity"], now, json.dumps(_investigation(db, f, now, fid), sort_keys=True, default=str)))
            ST.remember(db, now, "INTEGRITY_PROBLEM", f["component"] + "|" + f["kind"], "OPEN", f["observed"], ref=fid)
        state, det = state_of(db, fid)
        m, rd = f["violation"], ID.digest(f["corrected"], 24)
        if state is None:
            _event(db, fid, "DETECTED", now, dict(violation=m, observed=f["observed"]), f"detected@{now}")
            _event(db, fid, "INVESTIGATED", now, json.loads(db.execute("SELECT body FROM ev_integrity_findings WHERE finding_id=?", (fid,)).fetchone()[0]), f"investigated@{now}")
            out["detected"] += 1
            state, det = "INVESTIGATED", dict(violation=m)
        if state in ("INVESTIGATED", "REOPENED"):
            a = plan(db, f, fid)
            if a is None:
                _event(db, fid, "ESCALATED", now, dict(reason="every safe automatic correction has failed or is exhausted", violation=m, needs="human review"), f"escalated@{m}")
                out["escalated"] += 1
                continue
            if db.execute("SELECT count(*) FROM ev_integrity_events WHERE finding_id=? AND state IN ('CORRECTED','GATE_BLOCKED')", (fid,)).fetchone()[0] >= lim["max_attempts"]:
                _event(db, fid, "ESCALATED", now, dict(reason="the attempt budget is spent", violation=m), f"escalated-budget@{m}")
                out["escalated"] += 1
                continue
            res = _apply(db, f, fid, a, now)
            _event(db, fid, "GATE_BLOCKED" if a.startswith("BLOCK") else "CORRECTED", now, dict(violation=m, action=a, corrected_digest=rd, result=res), f"{a}@{now}")
            out["corrected"] += 1
        elif state in ("CORRECTED", "GATE_BLOCKED"):
            at = det.get("violation", m)
            action = det.get("action")
            if m > at:                                                                          # the violation grew after the correction: it did not work
                ST.remember(db, now, "INTEGRITY_CORRECTION", f"{fid}|{action}", "FAILED", f"the violation grew {at}->{m} after the correction", ref=fid)
                _event(db, fid, "REOPENED", now, dict(violation=m, previous=at, failed_action=action, reason="the violation grew after the correction"), f"reopened@{m}")
                out["reopened"] += 1
            elif state == "CORRECTED" and det.get("corrected_digest") != rd:                  # the corrected figures are not reproducible
                ST.remember(db, now, "INTEGRITY_CORRECTION", f"{fid}|{action}", "FAILED", "the corrected figures were not reproduced by a later run", ref=fid)
                _event(db, fid, "REOPENED", now, dict(violation=m, failed_action=action, reason="corrected figures not reproduced"), f"reopened-digest@{rd}")
                out["reopened"] += 1
            else:
                _event(db, fid, "VERIFIED", now, dict(violation=m, action=action, corrected_digest=rd), f"verified@{m}")
                _event(db, fid, "CLOSED", now, dict(resolution="the corrected interpretation was reproduced by a later run and the violation has not grown", violation=m), f"closed@{m}")
                ST.remember(db, now, "INTEGRITY_CORRECTION", f"{fid}|{f['kind']}|{action}", "VERIFIED", "verified by a later run", ref=fid)
                ST.remember(db, now, "INTEGRITY_PROBLEM", f["component"] + "|" + f["kind"], "CLOSED", f["observed"], ref=fid)
                out["verified"] += 1
                out["closed"] += 1
        elif state == "CLOSED":
            at = det.get("violation", m)
            if m > at:                                                                          # the same problem came back: the same finding is reopened, not a new unrelated one
                _event(db, fid, "REOPENED", now, dict(violation=m, previous=at, reason="the problem returned after it was closed"), f"returned@{m}")
                ST.remember(db, now, "INTEGRITY_PROBLEM", f["component"] + "|" + f["kind"], "RETURNED", f["observed"], ref=fid)
                out["reopened"] += 1
            else:
                out["unchanged"] += 1
        else:
            out["unchanged"] += 1
    for r in db.execute("SELECT finding_id FROM ev_integrity_findings"):                  # a finding that is no longer observed: its correction held, or it was fixed at the source
        fid = r["finding_id"]
        if fid in seen_now:
            continue
        state, det = state_of(db, fid)
        if state in ("CORRECTED", "GATE_BLOCKED"):
            _event(db, fid, "VERIFIED", now, dict(violation=0, action=det.get("action"), note="no longer observed"), "verified@0")
            _event(db, fid, "CLOSED", now, dict(resolution="the violation is no longer observed", violation=0), "closed@0")
            ST.remember(db, now, "INTEGRITY_CORRECTION", f"{fid}|{db.execute('SELECT kind FROM ev_integrity_findings WHERE finding_id=?', (fid,)).fetchone()[0]}|{det.get('action')}", "VERIFIED", "violation no longer observed", ref=fid)
            out["verified"] += 1
            out["closed"] += 1
        elif state in ("INVESTIGATED", "REOPENED", "ESCALATED", "NEEDS_REVIEW", "DETECTED"):
            _event(db, fid, "CLOSED", now, dict(resolution="the violation is no longer observed (resolved at the source)", violation=0), "closed@0")
            out["closed"] += 1
    return out


def current(db):
    """Every finding with its present state, for the Research Lab and the gate."""
    out = []
    for r in db.execute("SELECT * FROM ev_integrity_findings ORDER BY first_ms,finding_id"):
        s, d = state_of(db, r["finding_id"])
        inv = json.loads(r["body"])
        out.append(dict(finding_id=r["finding_id"], component=r["component"], kind=r["kind"], subject=r["subject"], severity=r["severity"], state=s, material=inv.get("material"), affected=inv.get("affected"),
                        detected_ms=r["first_ms"], observed=inv.get("observed"), expected=inv.get("expected"), impact=inv.get("estimated_statistical_impact"), history=history(db, r["finding_id"])))
    return out


# ---- the gate ------------------------------------------------------------------------------------------------------------------------------------------------------------------
def gate(db, claim=None):
    """Requirements for the promotion gate. A reporting-only discrepancy never blocks; a finding that touches learning, confidence, rejection, promotion or improvement claims blocks until it is
    verified. `claim` may name the studies it presents as independent and the evidence class it presents as prospective; both are checked against what is recorded."""
    claim = claim or {}
    reqs = []
    findings = current(db)
    open_material = [f for f in findings if f["state"] in OPEN_STATES + ("CORRECTED",) and f["material"]]
    reqs.append(dict(requirement="EVIDENCE_INTEGRITY_CLEAR", passed=not open_material,
                     detail="no unresolved material evidence-integrity finding" if not open_material else "unresolved: " + ", ".join(f"{f['component']}:{f['kind']}({f['state']})" for f in open_material)))
    indep = claim.get("independent_studies") or []
    if len(indep) > 1:
        ph = ",".join("?" * len(indep))
        keys = {s: {(r["asset"], r["slot"]) for r in db.execute("SELECT asset,slot FROM ev_study_population WHERE study_id=?", (s,))} for s in indep}
        pop = {s: db.execute("SELECT population_digest FROM ev_studies WHERE study_id=?", (s,)).fetchone() for s in indep}
        shared = [(a, b) for i, a in enumerate(indep) for b in indep[i + 1:] if (keys[a] & keys[b]) or (pop[a] and pop[b] and pop[a][0] == pop[b][0])]
        unknown = [s for s in indep if not keys[s]]
        reqs.append(dict(requirement="STUDIES_INDEPENDENT", passed=not shared and not unknown,
                         detail="the studies share no opportunity" if not shared and not unknown else (f"studies overlap: {shared}" if shared else f"opportunity keys unknown for {unknown}; independence cannot be shown")))
    if claim.get("prospective_evidence_class"):
        reqs.append(dict(requirement="PROSPECTIVE_EVIDENCE_IS_PROSPECTIVE", passed=claim["prospective_evidence_class"] not in (HISTORICAL, "SYNTHETIC", "RECONSTRUCTED"),
                         detail=f"evidence presented as prospective is classed {claim['prospective_evidence_class']}"))
    return reqs


def report(db):
    """What the Research Lab shows: the latest census per component (unknown stays None, never 0), the investigations with their history, and the plain definitions of every count so that a raw number is never mistaken for evidence."""
    cen = _previous(db)
    rows = []
    for name, c in sorted(cen.items()):
        d = c.get("detail") or {}
        rows.append(dict(component=name, available=c.get("available"), reason=c.get("reason"), raw_records=c.get("raw"), unique_observations=c.get("unique_observations"), unique_opportunities=c.get("unique_opportunities"),
                         independent_evidence=c.get("independent"), reported=c.get("reported"), redundant_revisions=d.get("redundant"), empty_evidence=d.get("empty"), recovered_evidence=d.get("recovered"),
                         quarantined_evidence=d.get("conflicts_quarantined"), duplicates_dropped=d.get("identical_dropped"), usable_training_evidence=d.get("usable")))
    fs = current(db)
    return dict(census=rows, findings=fs, open=[f["finding_id"] for f in fs if f["state"] in OPEN_STATES + ("CORRECTED",)], corrections=[dict(r) for r in db.execute(
        "SELECT finding_id,subject_kind,subject_id,corrected,reason,at_ms FROM ev_integrity_supersessions ORDER BY supersession_id DESC LIMIT 100")],
                definitions=DEFINITIONS)


DEFINITIONS = {"raw_records": "all recorded observations", "unique_observations": "deduplicated observation identities", "unique_opportunities": "underlying market events",
               "independent_evidence": "evidence satisfying the declared independence rules; never more than the unique opportunities", "effective_sample_size": "statistically adjusted estimate where a dependence structure is supplied; otherwise not available",
               "usable_training_evidence": "eligible training observations", "empty_evidence": "records with no usable settlement information", "redundant_revisions": "semantically repeated evaluations",
               "recovered_evidence": "previously unavailable evidence that has become usable", "quarantined_evidence": "observations excluded because versions of them contradict each other",
               "note": "unknown values are shown as not available, never as zero; an improvement claim is stated with the population it rests on"}


# ---- entry points ---------------------------------------------------------------------------------------------------------------------------------------------------------------
def _previous(db):
    out = {}
    for r in db.execute("SELECT component,body FROM ev_integrity_census c WHERE at_ms=(SELECT max(at_ms) FROM ev_integrity_census x WHERE x.component=c.component)"):
        out[r["component"]] = json.loads(r["body"])
    return out


def _snapshot(db, now, census):
    prev = _previous(db)
    n = 0
    for name, c in census.items():
        body = json.dumps(c, sort_keys=True, default=str)
        if prev.get(name) is not None and json.dumps(prev[name], sort_keys=True, default=str) == body:
            continue                                                                       # unchanged: nothing is appended
        db.execute("INSERT OR IGNORE INTO ev_integrity_census VALUES(?,?,?,?,?,?,?,?)", (name, now, c["raw"], c["unique_observations"], c["unique_opportunities"], c["independent"], c["reported"], body))
        n += 1
    return n


def audit(paths, db, now):
    """Read-only: the census and the findings, with the correction each would receive. Writes nothing."""
    ctx = dict(paths=paths, db=db)
    census = take_census(ctx)
    findings = detect(census, _previous(db))
    return dict(census=census, findings=[dict(f, proposed_action=plan(db, f, finding_id(f["component"], f["kind"], f["subject"]))) for f in findings], dry_run=True)


def run(ctl, mode=None):
    """The scheduled step. Off only by an explicit switch (it reads other engines read-only and writes only this lab's append-only tables, so it is on by default)."""
    from .. import db as DB
    if DB.meta(ctl.db, LIMITS["enabled_meta"], "1") != "1":
        return dict(enabled=False)
    now = ctl.now
    ctx = dict(paths=ctl.paths, db=ctl.db)
    census = take_census(ctx)
    findings = detect(census, _previous(ctl.db))
    with DB.tx(ctl.db):
        snap = _snapshot(ctl.db, now, census)
        res = process(ctl.db, now, findings)
    return dict(enabled=True, components=len(census), unavailable=sorted(k for k, v in census.items() if not v["available"]), snapshots=snap, findings=len(findings), **res)
