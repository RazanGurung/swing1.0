"""Failure-driven follow-up generation: the consumer that the controller never had.

For every failure the controller recorded (pm_failures) this decides, from evidence, one of: a justified alternative candidate (published through the same proposal contract every other research proposal
uses), more evidence needed, a missing capability, the incumbent retained, or a justified stop. It groups failures that share one underlying problem, never creates a second experiment for the same
problem, remembers what was tried, and links every outcome to the original failure through append-only rows (the failure records themselves are never edited).

Modes: OBSERVE_ONLY diagnoses and plans but publishes nothing; modes that allow candidates also publish the follow-up proposal, which Fusion's own receiver reviews."""
import json
import os
from pathlib import Path

from .. import fusionview as FV
from ..config import HOUR_MS, digest, dump
from . import behavior as BH
from . import knowledge as KN
from . import diagnose as DG
from . import store as ST
from . import taxonomy as TX
from .reuse import Kit, Unavailable

LIMITS = dict(max_concurrent_followups=2, max_descendants_per_failure=2, max_generated_per_tick=2, max_generation=4, review_interval_h=6, step_fractions=(0.05, 0.10, 0.15, 0.20, 0.25),
              max_failures_per_tick=60, proposal_ttl_days=14, receiver_grace_h=24)
ACTIVE_STATES = ("GENERATED", "CANDIDATE_GENERATED", "BEHAVIORAL_EFFECT_VERIFIED", "HISTORICAL_SCREENING", "WALK_FORWARD_EVALUATION", "PROSPECTIVE_SHADOW_TESTING", "INDEPENDENT_REVIEW")
DONE_STATES = ("EXPERIMENT_FAILED", "STOP_RESEARCH", "RETAIN_INCUMBENT", "ELIGIBLE_FOR_PROMOTION", "PAPER_PROMOTION", "RETAIN_OR_ROLLBACK")


class Context:
    """What the package needs from a controller: a database, a clock, the frozen protocol, the paths and the mode permissions. A dry run supplies one over an in-memory copy."""

    def __init__(self, db, now, proto, paths, allow_candidates):
        self.db, self._now, self.proto, self.paths, self._allow = db, now, proto, paths, allow_candidates

    @property
    def now(self):
        return self._now() if callable(self._now) else self._now

    def allows(self, what, mode=None):
        return self._allow if what == "candidates" else True


def kit_for(paths, fusion_dir=None, economics_dir=None):
    replay = getattr(paths, "replay_code", None)
    return Kit(fusion_dir or getattr(paths, "fusion_code", None), economics_dir or getattr(paths, "economics_code", None), replay if replay and Path(replay).is_dir() else None)


# ---- loading -------------------------------------------------------------------------------------------------------------------------------------------------------------------
def _load_open(db, now, limits):
    interval = limits["review_interval_h"] * HOUR_MS
    rows = []
    for f in db.execute("SELECT * FROM pm_failures ORDER BY failure_id").fetchall():
        last = ST.latest_resolution(db, f["failure_id"])
        if last is None:
            rows.append(f)
        elif last["disposition"] in TX.REVISIT and now - last["at_ms"] >= interval:
            rows.append(f)
    return rows[:limits["max_failures_per_tick"]]


def _candidate(db, cid):
    r = db.execute("SELECT * FROM pm_candidates WHERE candidate_id=?", (cid,)).fetchone()
    return dict(r) if r else None


def _changes_of(cand):
    try:
        ch = json.loads(cand["changes"]) if cand else {}
        return {k: [float(v[0]), float(v[1])] for k, v in ch.items()}
    except (ValueError, TypeError, IndexError, KeyError):
        return {}


def _parent_research(db, candidate_id):
    """The research lineage this failed candidate belongs to: set when the candidate came from a follow-up proposal this package published, else None (an original, non-evolved candidate)."""
    r = db.execute("SELECT l.* FROM ev_proposals p JOIN ev_lineage l ON l.research_id=p.research_id WHERE ?=('PC-' || p.proposal_id)", (candidate_id,)).fetchone()
    return dict(r) if r else None


# ---- the pass ------------------------------------------------------------------------------------------------------------------------------------------------------------------
def run(ctl, mode=None, kit=None, emit=None, limits=None):
    """One idempotent pass. `emit` (default: the mode permits candidates) decides whether follow-up proposals are published."""
    limits = dict(LIMITS, **(limits or {}))
    db, now, paths = ctl.db, ctl.now, ctl.paths
    emit = ctl.allows("candidates", mode) if emit is None else emit
    out = dict(failures=0, groups=0, resolved=0, generated=0, planned=0, duplicates=0, covered=0, stopped=0, waiting=0, capability=0, retained=0, followed=0, skipped=None)
    kit = kit or kit_for(paths)
    open_f = _load_open(db, now, limits)
    out["followed"] = follow_generated(ctl, emit, limits)
    if not open_f:
        return out
    out["failures"] = len(open_f)
    try:
        decisions = FV.decisions(paths)
        outcomes = FV.outcomes(paths)
    except FV.FusionUnavailable as e:
        for f in open_f:
            if ST.resolve(db, now, f["failure_id"], "WAIT_FOR_DATA_RECOVERY", dict(reason=f"Fusion's database cannot be read: {e}")):
                out["waiting"] += 1
        return dict(out, skipped="FUSION_UNAVAILABLE")
    # 1. distinct changes -> behavioural effect with Fusion's own decision path
    ctx, effects = {}, {}
    for f in open_f:
        cand = _candidate(db, f["candidate_id"])
        changes = _changes_of(cand)
        ctx[f["failure_id"]] = dict(failure=f, candidate=cand, changes=changes, pdigest=ST.parameter_digest(changes) if changes else None, analysis=ST.loads(f["analysis"]))
    for fid, c in ctx.items():
        if not c["changes"] or c["pdigest"] in effects:
            continue
        try:
            effects[c["pdigest"]] = BH.effect(kit, c["changes"], decisions)
        except Unavailable as e:
            effects[c["pdigest"]] = dict(unavailable=str(e))
    # 2. duplicates and groups
    reps, dups = {}, {}
    for fid in sorted(ctx):
        d = ctx[fid]["pdigest"]
        if d is None:
            continue
        if d in reps:
            dups[fid] = reps[d]
        else:
            reps[d] = fid
    groups = {}
    for d, fid in reps.items():
        e = effects[d]
        if "unavailable" in e:
            sig = digest(["UNAVAILABLE", e["unavailable"]])[:16]
        else:
            dep = BH.dependent_failure(e)
            sig = digest([dep or "NONE", ctx[fid]["failure"]["classification"], sorted(e["remaining_blockers"])])[:16]
        groups.setdefault(sig, []).append(fid)
    generated = 0
    for sig, members in sorted(groups.items()):
        out["groups"] += 1
        eff = [effects[ctx[m]["pdigest"]] for m in members]
        res = _handle_group(ctl, kit, sig, members, ctx, eff, dups, decisions, outcomes, emit, limits, generated)
        generated += res.get("generated", 0)
        for k in ("resolved", "generated", "planned", "duplicates", "covered", "stopped", "waiting", "capability", "retained"):
            out[k] += res.get(k, 0)
    # failures with no readable change (nothing to replay)
    for fid, c in ctx.items():
        if c["pdigest"] is None and ST.resolve(db, now, fid, "COLLECT_MORE_EVIDENCE", dict(reason="the failed candidate's change set is not readable, so nothing can be replayed")):
            out["waiting"] += 1
            out["resolved"] += 1
    return out


def _handle_group(ctl, kit, sig, members, ctx, effects, dups, decisions, outcomes, emit, limits, generated_so_far):
    db, now = ctl.db, ctl.now
    res = dict(resolved=0, generated=0, planned=0, duplicates=0, covered=0, stopped=0, waiting=0, capability=0, retained=0)
    rep = members[0]
    unavailable = [e["unavailable"] for e in effects if "unavailable" in e]
    gid = "G-" + sig
    first = ctx[rep]
    parent = _parent_research(db, first["failure"]["candidate_id"])
    root = parent["root_research_id"] if parent else ST.research_id("origin", 0, None, sig)
    generation = (parent["generation"] + 1) if parent else 1
    # ---- diagnosis -----------------------------------------------------------------------------------------------------------------------------------------------------
    if unavailable:
        diag = dict(root_cause="NO_BEHAVIORAL_EFFECT", binding_condition=None, reason=unavailable[0], supporting=[], contradicting=[], needs=["a Fusion release that can review these parameters"])
    else:
        diag = DG.diagnose_group(kit, effects, decisions, outcomes)
    with _tx(db):
        db.execute("INSERT OR IGNORE INTO ev_groups VALUES(?,?,?,?,?,?)", (gid, sig, diag["root_cause"], dump(diag), dump(sorted(ctx[m]["failure"]["failure_id"] for m in members)), now))
        if not ST.lineage(db, root):
            ST.add_lineage(db, now, research_id_=root, root=root, parent_candidate=first["failure"]["candidate_id"], generation=0, hypothesis=None, source_engine="PROMOTION-LAB", target_engine="FUSION",
                           failure_class=TX.FROM_EXISTING.get(first["failure"]["classification"], first["failure"]["classification"]), pdigest=first["pdigest"], protocol="behavioral-replay-on-recorded-decisions",
                           status="ROOT_CAUSE_ANALYSIS", evidence_class="HISTORICAL_ESTIMATE", origin="AUTONOMOUS", family=ctx[rep]["candidate"]["family"] if ctx[rep]["candidate"] else None, group_id=gid,
                           body=dict(diagnosis=diag["root_cause"], members=len(members)))
            for stage in ("OBSERVATION_RECORDED", "DECISION_EVALUATED", "MISTAKE_OR_OPPORTUNITY_IDENTIFIED", "ROOT_CAUSE_ANALYSIS", "RESEARCH_QUESTION_CREATED"):
                ST.provenance(db, now, root, stage, "AUTONOMOUS" if stage != "OBSERVATION_RECORDED" else "HISTORICAL_RECONSTRUCTION", gid)
    plan = _plan(ctl, kit, gid, members, ctx, effects, diag, decisions, outcomes, parent, generation, limits, generated_so_far, emit)
    # ---- disposition for the representative, then for every other failure of the group -----------------------------------------------------------------------------
    with _tx(db):
        rid = plan.get("research_id")
        if plan["disposition"] == "GENERATED_CANDIDATE":
            ST.add_lineage(db, now, research_id_=rid, root=root, parent_research=parent["research_id"] if parent else root, parent_candidate=first["failure"]["candidate_id"], candidate="PC-" + plan["proposal_id"],
                           generation=generation, hypothesis=plan["hypothesis_id"], source_engine="EVOLUTION", target_engine="FUSION", failure_class=plan["failure_class"], pdigest=plan["pdigest"],
                           protocol="fusion-own-review-then-shadow", status="CANDIDATE_GENERATED", evidence_class="HISTORICAL_ESTIMATE", origin="AUTONOMOUS", family=plan["family"], group_id=gid, body=plan["detail"])
            for stage in ("HYPOTHESIS_REGISTERED", "CANDIDATE_GENERATED", "BEHAVIORAL_EFFECT_VERIFIED"):
                ST.provenance(db, now, root, stage, "AUTONOMOUS", plan["proposal_id"])
            ST.event(db, now, rid, "BEHAVIORAL_EFFECT_VERIFIED", dict(changed=plan["effect"]["changed"], evaluated=plan["effect"]["evaluated"]), "effect")
            db.execute("INSERT OR IGNORE INTO ev_proposals VALUES(?,?,?,?,?,?)", (plan["proposal_id"], rid, dump(plan["changes"]), str(plan["path"]), now, dump(plan["doc"])))
            ST.remember(db, now, "MATERIAL", plan["material"], "REGISTERED", "follow-up candidate registered", plan["family"], None, plan["proposal_id"])
            ST.remember(db, now, "CANDIDATE", plan["pdigest"], "REGISTERED", "follow-up candidate registered", plan["family"], None, plan["proposal_id"])
            res["generated"] += 1
        elif plan["disposition"] == "PLANNED_CANDIDATE":
            res["planned"] += 1
        else:
            ST.event(db, now, root, plan["disposition"], plan["detail"], plan["disposition"])
            res[{"STOP_RESEARCH": "stopped", "RETAIN_INCUMBENT": "retained", "REQUIRES_NEW_CAPABILITY": "capability", "WAIT_FOR_DATA_RECOVERY": "waiting", "COLLECT_MORE_EVIDENCE": "waiting"}.get(plan["disposition"], "waiting")] += 1
        gen_rid = rid if plan["disposition"] == "GENERATED_CANDIDATE" else root
        digests = {ctx[m]["pdigest"]: m for m in members}
        for m in members:
            c = ctx[m]
            _remember_failure(db, now, c, plan)
            if not unavailable:
                KN.record(db, now, c["changes"], effects[members.index(m)], diag, c["failure"]["classification"], reference=gid)
            if m == rep:
                done = ST.resolve(db, now, c["failure"]["failure_id"], plan["disposition"], plan["detail"], gid, gen_rid)
            else:
                done = ST.resolve(db, now, c["failure"]["failure_id"], "COVERED_BY_GROUP",
                                  dict(group=gid, representative_failure=ctx[rep]["failure"]["failure_id"], reason="same underlying problem as the representative failure; one follow-up covers the group"), gid, gen_rid)
                res["covered"] += int(done)
            res["resolved"] += int(done)
        for fid, rep_fid in sorted(dups.items()):
            if ctx[fid]["pdigest"] in digests:
                done = ST.resolve(db, now, ctx[fid]["failure"]["failure_id"], "DUPLICATE_PROPOSAL",
                                  dict(duplicate_of_failure=ctx[rep_fid]["failure"]["failure_id"], reason="identical change digest to a failure already handled"), gid, gen_rid)
                res["duplicates"] += int(done)
                res["resolved"] += int(done)
    return res


def _tx(db):
    from .. import db as DB
    return DB.tx(db)


def _remember_failure(db, now, c, plan):
    f = c["failure"]
    if c["pdigest"]:
        ST.remember(db, now, "CANDIDATE", c["pdigest"], "FAILED", f"{f['classification']}: {plan['disposition']}", c["candidate"]["family"] if c["candidate"] else None,
                    "the loaded Fusion release or the evidence changes", f["candidate_id"])
        ST.remember(db, now, "MATERIAL", ST.material_key(c["changes"]), "FAILED", f"{f['classification']}", c["candidate"]["family"] if c["candidate"] else None,
                    "a different binding condition appears", f["candidate_id"])


# ---- planning -------------------------------------------------------------------------------------------------------------------------------------------------------------------
def _min_changed(kit):
    try:
        pol = json.loads((kit.fusion_dir / "protocols" / "correction_policy_v1.json").read_text(encoding="utf-8"))
        return int(pol["transfer"]["min_effective_decisions"])
    except (OSError, ValueError, KeyError, Unavailable):
        return 3


def _plan(ctl, kit, gid, members, ctx, effects, diag, decisions, outcomes, parent, generation, limits, generated_so_far, emit):
    db, now = ctl.db, ctl.now
    first = ctx[members[0]]
    family = first["candidate"]["family"] if first["candidate"] else None
    base = dict(disposition=None, detail={}, family=family)
    if any("unavailable" in e for e in effects):
        return dict(base, disposition="REQUIRES_NEW_CAPABILITY", detail=dict(reason=diag.get("reason"), note="no substitute analysis is used when the real one cannot run"))
    # budgets: the protocol's own retry limit per mutation family, plus this package's descendant and generation limits
    budget = int(ctl.proto["promotion"]["max_attempts_per_mutation_family"])
    if family and ST.family_failures(db, family) >= budget:
        return dict(base, disposition="STOP_RESEARCH", detail=dict(reason=f"{ST.family_failures(db, family)} distinct candidates of this mutation family already failed; the protocol's budget is {budget}"))
    if generation > limits["max_generation"]:
        return dict(base, disposition="STOP_RESEARCH", detail=dict(reason=f"generation {generation} exceeds the limit of {limits['max_generation']}"))
    binding = diag.get("binding_condition")
    audit = diag.get("rejection_audit", {})
    cal = diag.get("calibration", {})
    if audit.get("verdict") == "REJECTIONS_JUSTIFIED":
        ST.remember(db, now, "HYPOTHESIS", digest(["threshold", binding])[:16], "REFUTED", "settled counterfactuals show the rejections were right", family, "new settled evidence", gid)
        return dict(base, disposition="RETAIN_INCUMBENT", detail=dict(reason="the rejected decisions would not have earned money on the predeclared alternative; the rejections look correct", audit=audit))
    if binding != "EXPECTED_VALUE_POSITIVE":
        why = "the remaining binding condition is " + (binding or "not identified") + "; relaxing a threshold is never generated automatically, it is investigated"
        return dict(base, disposition="COLLECT_MORE_EVIDENCE", detail=dict(reason=why, research_question=f"Is {binding or 'the rejection rule'} too strict, and what would a calibrated alternative show?", needs=diag.get("needs"), shortfall=diag.get("shortfall")))
    if not kit.has_economics():
        return dict(base, disposition="REQUIRES_NEW_CAPABILITY", detail=dict(reason="the remaining blocker is the expected net return, which only the economics@1 parameters act on, and the loaded Fusion release does not review them",
                                                                           research_question="Is the expected net return per unit notional mis-estimated (probability calibration, payoff or cost)?"))
    if cal.get("status") != "CALIBRATION_SUPPORTED":
        return dict(base, disposition="COLLECT_MORE_EVIDENCE", detail=dict(reason=cal.get("reason") or "calibration is not supported by the settled evidence", needs=diag.get("needs"), shortfall=diag.get("shortfall"),
                                                                           research_question="Is the stated probability mis-calibrated for the realised moves?"))
    # ---- a justified calibration direction exists: find the smallest bounded change that alters decisions ----------------------------------------------------------------
    n_active = db.execute("SELECT count(*) FROM ev_lineage l WHERE l.origin='AUTONOMOUS' AND l.generation>0 AND (SELECT status FROM ev_events e WHERE e.research_id=l.research_id ORDER BY event_id DESC LIMIT 1) IN (%s)"
                          % ",".join("?" * len(ACTIVE_STATES)), ACTIVE_STATES).fetchone()[0]
    if n_active + generated_so_far >= limits["max_concurrent_followups"] or generated_so_far >= limits["max_generated_per_tick"]:
        return dict(base, disposition="COLLECT_MORE_EVIDENCE", detail=dict(reason="the concurrent follow-up limit is reached; this one waits its turn"))
    if parent and len(ST.children(db, parent["research_id"])) >= limits["max_descendants_per_failure"]:
        return dict(base, disposition="STOP_RESEARCH", detail=dict(reason="the parent research already has the maximum number of descendants"))
    model = DG.calibration_evidence(kit, DG.samples_from(decisions, DG.confirmed_outcomes(kit, outcomes)[0]))["model"]
    found = _smallest_change(ctl, kit, model, decisions, limits)
    if found is None:
        ST.remember(db, now, "HYPOTHESIS", digest(["calibration", family])[:16], "PREDICTIVE_ONLY", "a supported calibration changes no decision within the allowed step", family, "more settled outcomes", gid)
        return dict(base, disposition="COLLECT_MORE_EVIDENCE", detail=dict(reason="the supported calibration improves the stated probabilities but no bounded step changes a recorded decision: predictive evidence only", evidence_class="PREDICTIVE_ONLY"))
    changes, eff = found
    pdig, mat = ST.parameter_digest(changes), ST.material_key(changes)
    prior = ST.recall(db, "MATERIAL", mat) + ST.recall(db, "CANDIDATE", pdig)
    if prior:
        return dict(base, disposition="STOP_RESEARCH" if any(p["outcome"] == "FAILED" for p in prior) else "COLLECT_MORE_EVIDENCE",
                    detail=dict(reason="a materially equivalent candidate was already tried", prior=[dict(outcome=p["outcome"], reason=p["reason"], ref=p["ref"]) for p in prior][:3]))
    rid = ST.research_id(parent["root_research_id"] if parent else ST.research_id("origin", 0, None, gid[2:]), generation, parent["research_id"] if parent else None, pdig)
    pid = ST.proposal_id(rid)
    doc = _doc(kit, ctl, pid, changes, eff, diag, gid, rid, generation, parent)
    path = Path(ctl.paths.evolution_inbox) / f"{pid}.json"
    plan = dict(base, disposition="GENERATED_CANDIDATE" if emit else "PLANNED_CANDIDATE", research_id=rid, proposal_id=pid, changes=changes, effect=eff, pdigest=pdig, material=mat, doc=doc, path=path,
                hypothesis_id="H-" + digest(["calibration", gid])[:12], failure_class="EDGE_ESTIMATION_ERROR",
                detail=dict(changes=changes, justification="the settled, confirmable outcomes support a calibration of the stated probability (out-of-sample, economics engine's selection)", decisions_changed=eff["changed"],
                            newly_accepted=eff["newly_accepted"], newly_rejected=eff["newly_rejected"], evaluated=eff["evaluated"], proposal_id=pid, published=bool(emit)))
    if emit:
        _publish(path, doc)
    return plan


def _smallest_change(ctl, kit, model, decisions, limits):
    """Walks from the incumbent toward the fitted calibration in growing steps and returns the FIRST bounded change that alters at least the minimum number of Fusion's recorded decisions.
    Never steps away from the evidence, never beyond Fusion's own per-step and absolute bounds, never optimises for more trades."""
    ec = kit.economics_core
    bounds = kit.tunable_bounds()
    step = kit.fusion_protocol()["learning"]["max_step_fraction"]
    target = dict(calib_slope=model["params"]["slope"], calib_intercept=model["params"]["intercept"]) if model["method"] == "SHRUNK_LOGISTIC" else None
    if not target:
        return None
    need = _min_changed(kit)
    for frac in limits["step_fractions"]:
        change = {}
        for k, t in target.items():
            cur = ec.DEFAULTS[k]
            new = cur + frac * (t - cur)
            lo, hi = bounds[k]
            new = min(hi, max(lo, new))
            if cur and abs(new / cur - 1) > step + 1e-9:
                new = cur * (1 + step * (1 if new > cur else -1))
            if abs(new - cur) > 1e-6:
                change[k] = [cur, round(new, 6)]
        if not change:
            continue
        eff = BH.effect(kit, change, decisions)
        if eff["changed"] >= need:
            return change, eff
    return None


def _doc(kit, ctl, pid, changes, eff, diag, gid, rid, generation, parent):
    try:
        pol = json.loads((kit.fusion_dir / "protocols" / "correction_policy_v1.json").read_text(encoding="utf-8"))
        version = pol["proposal"]["accepted_inbox_versions"][0]
    except (OSError, ValueError, KeyError, IndexError, Unavailable):
        version = 1
    now = ctl.now
    return dict(inbox_version=version, proposal_id=pid, target_engine="fusion", source_engine="FUSION", changes=changes, created_ms=now, expires_ms=now + LIMITS["proposal_ttl_days"] * 86_400_000,
                diagnosis=diag["root_cause"], question_id="Q-" + digest([gid, "calibration"])[:16], independent_opportunities=diag["settled_confirmable"], max_leverage=20,
                expected_mechanism=("The stated probability is mis-calibrated against settled outcomes (economics engine's out-of-sample selection); correcting it moves the expected net return and so the decision, "
                                    "while the thresholds that rejected the original proposals stay untouched."),
                status="PROPOSED", lineage=dict(research_id=rid, group=gid, generation=generation, parent=parent["research_id"] if parent else None, behavioral_effect=dict(
                    evaluated=eff["evaluated"], changed=eff["changed"], newly_accepted=eff["newly_accepted"], newly_rejected=eff["newly_rejected"])))


def _publish(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes((json.dumps(doc, sort_keys=True, separators=(",", ":"), allow_nan=False)).encode("utf-8"))
    os.replace(tmp, path)


# ---- closing the loop on proposals this package published --------------------------------------------------------------------------------------------------------------------------
def follow_generated(ctl, emit, limits):
    """Re-publishes a proposal file that is missing (crash recovery), then mirrors Fusion's own judgement into the lineage. A rejection here becomes a new pm_failures row through the controller's
    existing analysis, which the next pass treats as the next generation."""
    db, now, paths = ctl.db, ctl.now, ctl.paths
    moved = 0
    rows = db.execute("SELECT p.proposal_id,p.research_id,p.path,p.body,p.changes,p.published_ms FROM ev_proposals p ORDER BY p.published_ms").fetchall()
    if not rows:
        return 0
    try:
        states = FV.proposals(paths)
    except FV.FusionUnavailable:
        return 0
    for r in rows:
        path = Path(r["path"])
        if emit and not path.exists():
            _publish(path, json.loads(r["body"]))
            moved += 1
        st = states.get(r["proposal_id"])
        if st is None:
            if now - r["published_ms"] >= limits["receiver_grace_h"] * HOUR_MS:
                with _tx(db):
                    if ST.event(db, now, r["research_id"], "AWAITING_RECEIVER", "Fusion has not recorded the proposal; its receiver may not read the evolution inbox yet", "awaiting"):
                        moved += 1
            continue
        s = st["state"]
        with _tx(db):
            if s in ("ACCEPTED_FOR_EXPERIMENT", "BACKTESTING"):
                moved += ST.event(db, now, r["research_id"], "HISTORICAL_SCREENING", f"Fusion state {s}", "fusion:" + s)
            elif s == "SHADOW_TESTING":
                moved += ST.event(db, now, r["research_id"], "PROSPECTIVE_SHADOW_TESTING", "Fusion is shadow-testing the challenger", "fusion:" + s)
            elif s in ("REJECTED_WITH_REASON", "INCOMPATIBLE", "EXPIRED", "REJECTED"):
                if ST.event(db, now, r["research_id"], "EXPERIMENT_FAILED", f"Fusion judged the proposal {s}: {(st['reason'] or '')[:200]}", "fusion:" + s):
                    moved += 1
                    lin = ST.lineage(db, r["research_id"])
                    why = f"{s}: {(st['reason'] or '')[:160]}"
                    ST.remember(db, now, "CANDIDATE", lin["parameter_digest"], "FAILED", why, lin["family"], None, r["proposal_id"])
                    ST.remember(db, now, "MATERIAL", ST.material_key(json.loads(r["changes"])), "FAILED", why, lin["family"], None, r["proposal_id"])
    return moved


