"""The autonomous research cycle, run by the controller's own scheduled tick: a discovered weakness leads, with no one launching anything, to an executed historical experiment, to a recognised failure,
to a materially different alternative, and to a retained or rejected conclusion that rests on evidence the discovery never saw.

One pass (one `tick`) does bounded work, in this order, and every step is recorded before and after it runs:
  1. recover   a request registered but never answered (a crash) is run again, at most `max_attempts` times in total; then the failure itself becomes its result and the research moves on;
  2. plan      for every open DISCOVERED_ASSOCIATION question Decision Evaluation published, the next step is derived from what has already been recorded for it:
                 no experiment yet      -> REPLICATION on a window the discovery never saw (the association must recur there, or the question is closed as not replicated);
                 replicated             -> CORRECTION candidates are generated from the incumbent's own recorded decisions: parameters whose bounded step changes enough of those decisions in the
                                           direction the evidence points. A candidate that changes nothing is recorded as a failure WITHOUT a replay; a candidate equivalent to one already tried, here or
                                           anywhere, is skipped; candidates at a stage that has not failed come first, so the alternative is materially different;
                 a correction failed    -> the next candidate, then (when the replay can build them) forecast configurations, until a budget ends the research;
                 a correction supported -> RETAINED as a hypothesis for prospective shadow testing. Nothing is promoted, nothing is activated: promotion keeps its frozen requirements;
  3. execute   through the bounded executor (replay-lab), at most `max_requests_per_tick` per pass.

Safeguards that are enforced here and not left to configuration: off unless `autonomy_enabled` = 1 in the controller's own metadata (a human switch, recorded); every window lies before the discovery's own
data and before the sealed holdout; a model-level experiment waits while the rehabilitation engine's cooldown, cycle limit or open cycle says so; a failure of any step is an incident that never stops the
controller's own work."""
import json
import sys
from pathlib import Path

from .. import db as DB
from ..config import digest, dump
from . import behavior as BH
from . import experiment as XP
from . import rehab as RH
from . import store as ST
from .executor import level_of
from .reuse import Unavailable

VERSION = "autonomy-v1"
LIMITS = dict(max_requests_per_tick=2, max_attempts=2, max_requests_per_question=8, max_generation=4, replication_slots=84, evaluation_slots=84, purge_gap=16, step_fractions=(0.5, 1.0),
              configurations=("SELECTED_FORECASTS", "BASELINES_ONLY", "RELIABILITY_CONDITIONED", "SELECTED_ML_DETAILED_STRUCTURE", "RAW_ML_SELECTED_STRUCTURE", "INCREMENTAL_CONTRIBUTION_WEIGHTED"),
              boundaries=None, hard_max_slots=504)
CLOSED = ("REPLICATED_THEN_RETAINED", "NOT_REPLICATED", "RETAINED", "STOPPED", "INCONCLUSIVE", "MISSING_CAPABILITY", "WAITING_FOR_WINDOW")
ENABLED = "autonomy_enabled"


def enabled(db):
    return DB.meta(db, ENABLED, "0") == "1"


def set_enabled(ctl, on, actor, reason):
    """A human action, recorded with the other mode changes. Never switched on by the cycle itself."""
    DB.set_meta(ctl.db, ENABLED, "1" if on else "0")
    ctl.record_intervention("MANUAL_CONFIGURATION", f"autonomy_enabled={'1' if on else '0'} by {actor}: {reason}", ref=ENABLED)


# ---- reading --------------------------------------------------------------------------------------------------------------------------------------------------------------------
def published_questions(paths):
    """Decision Evaluation's published DISCOVERED_ASSOCIATION questions that carry a recomputable cell, read-only. Returns (questions, status)."""
    f = paths.questions_json
    try:
        doc = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return [], dict(status="UNAVAILABLE", reason=f"{f}: {type(e).__name__}")
    out = []
    for it in (doc.get("data") or {}).get("items", []):
        body = it.get("body") or {}
        d = body.get("discovery") or {}
        if body.get("kind") == "DISCOVERED_ASSOCIATION" and d.get("cell") and it.get("status") in ("OPEN", "TESTING"):
            out.append(dict(question_id=it["question_id"], cell=[list(c) for c in d["cell"]], effect=d.get("effect"), scan=d.get("scan"), assets=sorted({v for k, v in d["cell"] if k == "asset"}) or ["BTC", "ETH"]))
    return out, dict(status="OK", published=doc.get("generated_at"))


def history(db, qid):
    rows = db.execute("SELECT q.experiment_id,q.request,q.created_ms,(SELECT response FROM ev_experiment_results r WHERE r.experiment_id=q.experiment_id ORDER BY result_id DESC LIMIT 1) response "
                      "FROM ev_experiment_requests q WHERE q.source_question_id=? ORDER BY q.created_ms,q.experiment_id", (qid,)).fetchall()
    out = []
    for r in rows:
        req = json.loads(r["request"])
        out.append(dict(experiment_id=r["experiment_id"], request=req, kind=req["decision_parameters"].get("kind"), generation=req["decision_parameters"].get("generation", 0),
                        response=json.loads(r["response"]) if r["response"] else None))
    return out


def closed(db, qid):
    for o in CLOSED:
        if ST.recall(db, "QUESTION", qid + "|" + o):
            return o
    return None


def attempts(db, experiment_id):
    return db.execute("SELECT count(*) FROM ev_memory WHERE kind='ATTEMPT' AND key LIKE ?", (experiment_id + "#%",)).fetchone()[0]


# ---- windows --------------------------------------------------------------------------------------------------------------------------------------------------------------------
def windows(limits):
    """Replication window then evaluation window: both after the recorded source began, both before the discovery's own data began (so neither was seen by the discovery), separated by a purge gap."""
    b = limits.get("boundaries") or XP.BOUNDARIES
    if limits["replication_slots"] > limits["hard_max_slots"] or limits["evaluation_slots"] > limits["hard_max_slots"]:
        return None
    r0 = b["source_start"]
    r1 = r0 + limits["replication_slots"] - 1
    e0 = r1 + 1 + limits["purge_gap"]
    e1 = e0 + limits["evaluation_slots"] - 1
    if e1 >= b["discovery_start"]:
        return None
    return (r0, r1), (e0, e1)


# ---- candidates -----------------------------------------------------------------------------------------------------------------------------------------------------------------
def generate(kit, decisions, effect_sign, limits):
    """Bounded steps of every tunable parameter, judged by Fusion's own decision-path analysis on the incumbent's recorded decisions. Returns (effective, ineffective). Nothing here optimises: a step
    is effective when it changes at least the minimum number of decisions in the direction the evidence points (more exposure when the group did better than the rest, less when it did worse)."""
    from . import followup as FU
    bounds = kit.tunable_bounds()
    proto = kit.fusion_protocol()
    cur = proto["policies"]["primary@1"] if "policies" in proto else {}
    step = proto["learning"]["max_step_fraction"]
    stage_of = getattr(kit.correction, "PARAM_STAGE", {})
    need = FU._min_changed(kit)
    good, none = [], []
    for param in sorted(bounds):
        v = cur.get(param)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not v:
            continue
        lo, hi = bounds[param]
        for frac in limits["step_fractions"]:
            for sign in (1, -1):
                new = min(hi, max(lo, v * (1 + sign * frac * step)))
                if abs(new - v) < 1e-9:
                    continue
                changes = {param: [v, round(new, 6)]}
                try:
                    eff = BH.effect(kit, changes, decisions)
                except Unavailable:
                    continue
                toward = eff["newly_accepted"] if effect_sign > 0 else eff["newly_rejected"]
                rec = dict(changes=changes, effect=eff, stage=stage_of.get(param, "UNKNOWN"), fraction=frac, key=ST.material_key(changes), toward=toward, hypothesis=(param, sign))
                (good if eff["changed"] >= need and toward > 0 else none).append(rec)
    return good, none


# ---- planning -------------------------------------------------------------------------------------------------------------------------------------------------------------------
def _request(q, kind, first, last, generation, parent, origin, **dp):
    return XP.make_request(question=q["question_id"], incumbent=dict(policy_id="primary@1"), challenger=dict(policy_id=dp.get("name", "challenger")), assets=q["assets"], first_slot=first, last_slot=last,
                           features=["HISTORICAL_FORECASTS", "DECISION_TRACES", "CANDLE_OUTCOMES"], params=dict(kind=kind, generation=generation, parent=parent, **dp), training_cutoff=first, origin=origin,
                           budget=dict(max_slots=last - first + 1, max_events=1_000_000))


def next_step(ctl, kit, env, q, hist, limits, wins):
    """('REQUEST', request) | ('CLOSE', outcome, reason) | ('WAIT', reason). Derived from what is recorded, never from in-memory state, so a crash or a repeated tick plans the same thing."""
    db, now = ctl.db, ctl.now
    if not hist:
        return ("REQUEST", _request(q, "REPLICATION", *wins[0], 0, None, "AUTONOMOUS_HISTORICAL_EXPERIMENT", cell=q["cell"], discovery_effect=q["effect"], scan=q["scan"]))
    if len(hist) >= limits["max_requests_per_question"]:
        return ("CLOSE", "STOPPED", f"the budget of {limits['max_requests_per_question']} experiments for this question is spent")
    last = hist[-1]
    resp = last["response"]
    if resp is None:
        return ("WAIT", "the last experiment has no recorded result yet")
    act = resp.get("next_eligible_action")
    if last["kind"] == "REPLICATION":
        if resp["experiment_status"] == "REQUIRES_NEW_CAPABILITY":
            return ("CLOSE", "MISSING_CAPABILITY", "; ".join(resp.get("limitations") or []))
        if act == "CLOSE_NOT_REPLICATED":
            return ("CLOSE", "NOT_REPLICATED", "the association did not recur on a window the discovery never saw")
        if act != "PROCEED_TO_CORRECTION":
            return ("CLOSE", "INCONCLUSIVE", "the replication window held too little evidence to say")
    elif act == "REGISTER_PROSPECTIVE_SHADOW_NOT_PROMOTION":
        return ("CLOSE", "RETAINED", f"{last['experiment_id']}: net better than the incumbent with an interval above zero on {resp['independent_opportunity_count']} independent opportunities; a hypothesis for prospective shadow testing only")
    elif act == "COLLECT_MORE_EVIDENCE":
        return ("CLOSE", "INCONCLUSIVE", f"{last['experiment_id']}: better on average but not distinguishable from no difference")
    elif resp["experiment_status"] in ("INTEGRITY_FAILURE",):
        return ("CLOSE", "STOPPED", "an experiment's ledger or chunk boundary check failed; the evidence cannot be trusted")
    # a correction (or configuration) failed, or the replication succeeded: the next materially different alternative
    corrections = [h for h in hist if h["kind"] in ("CORRECTION", "FORECAST_CONFIGURATION")]
    if len(corrections) >= limits["max_generation"]:
        return ("CLOSE", "STOPPED", f"{len(corrections)} alternatives were tried; the generation limit is {limits['max_generation']}")
    rep = next(h for h in hist if h["kind"] == "REPLICATION")
    try:
        everything = env.decisions(rep["experiment_id"])
        cell = [tuple(c) for c in q["cell"]]
        decisions = [d for d in everything if all(level_of(dim, d["asset"], d["p_fused"], d["target_ms"]) == v for dim, v in cell)]      # the group's own decisions: that is where a change must act
        if not decisions:
            return ("CLOSE", "INCONCLUSIVE", "the replication recorded no decision in the group, so no change can be judged against it")
        sign = 1 if (q["effect"] or 0) > 0 else -1
        good, none = generate(kit, decisions, sign, limits)
    except Unavailable as e:
        return ("CLOSE", "MISSING_CAPABILITY", f"Fusion's decision-path analysis is unavailable: {e}")
    for rec in none:                                                               # recorded as failures without spending a replay
        ST.remember(db, now, "MATERIAL", rec["key"], "FAILED", f"NO_BEHAVIORAL_EFFECT in the right direction: {rec['effect']['changed']} of {rec['effect']['evaluated']} recorded decisions change", None,
                    "new decisions or a different mechanism", q["question_id"])
    failed = [h for h in corrections if h["response"] and h["response"].get("next_eligible_action") != "REGISTER_PROSPECTIVE_SHADOW_NOT_PROMOTION"]
    tried_stage = {h["request"]["decision_parameters"].get("stage") for h in failed}
    tried_hypothesis = {(p, (v[1] > v[0]) - (v[1] < v[0])) for h in failed for p, v in (h["request"]["decision_parameters"].get("changes") or {}).items()}
    # a direction of one parameter that failed is one hypothesis, whatever the size of the step: a larger step in the same direction is not a different idea
    fresh = [r for r in good if not ST.recall(db, "MATERIAL", r["key"]) and r["hypothesis"] not in tried_hypothesis]
    fresh.sort(key=lambda r: (r["stage"] in tried_stage, r["fraction"], list(r["changes"])[0]))
    if fresh:
        r = fresh[0]
        name = "c" + digest(r["changes"])[:10]
        return ("REQUEST", _request(q, "CORRECTION", *wins[1], len(corrections) + 1, last["experiment_id"], "AUTONOMOUS_FAILURE_FOLLOW_UP" if corrections else "AUTONOMOUS_HISTORICAL_EXPERIMENT",
                                    changes=r["changes"], stage=r["stage"], name=name, behavioral_screen=dict(changed=r["effect"]["changed"], evaluated=r["effect"]["evaluated"], newly_accepted=r["effect"]["newly_accepted"],
                                                                                                             newly_rejected=r["effect"]["newly_rejected"])))
    done = {h["request"]["decision_parameters"].get("configuration") for h in corrections}
    for cfg in limits["configurations"]:
        if cfg in done or ST.recall(db, "MATERIAL", "CONFIG|" + cfg):
            continue
        blocked = RH.blocking(RH.standings(ctl.paths.rehabilitation_db, now), q["assets"])
        if blocked:
            return ("WAIT", "the rehabilitation engine's own cooldown or limit applies: " + "; ".join(f"{m}: {', '.join(w)}" for m, w in blocked))
        return ("REQUEST", _request(q, "FORECAST_CONFIGURATION", *wins[1], len(corrections) + 1, last["experiment_id"], "AUTONOMOUS_FAILURE_FOLLOW_UP", configuration=cfg, name=cfg.lower()))
    return ("CLOSE", "STOPPED", "no further materially different alternative exists within the bounds")


# ---- replay -> shadow: the transfer ----------------------------------------------------------------------------------------------------------------------------------------------
SHADOW_SWITCH = "shadow_transfer.enabled"       # operator switch in the lab's state directory; absent means a retained correction is recorded and nothing is transferred


def shadow_transfer_enabled(paths):
    return (Path(paths.state) / SHADOW_SWITCH).is_file()


def _shadow_request(ctl, kit, q, last):
    """A correction the replay RETAINED becomes ONE proposal in the existing Fusion inbox, so that Fusion's own receiver reviews it and its own challenger lifecycle runs it in prospective shadow.
    This is the same proposal contract and folder the follow-up module already uses; no second channel. The proposal states that its evidence is a historical replay, which confers no prospective credit.
    Idempotent (the receipt in ev_memory and the file name are both keyed by the proposal id) and never raises into the cycle."""
    from . import followup as FU
    db, now = ctl.db, ctl.now
    try:
        req = last["request"]
        changes = (req.get("decision_parameters") or {}).get("changes")
        resp = last["response"] or {}
        if not changes or req.get("kind") != "CORRECTION":
            return dict(status="NOT_APPLICABLE", reason="only a correction with explicit parameter changes can become a proposal")
        rid = ST.research_id("autonomy", 0, None, ST.parameter_digest(changes))
        pid = ST.proposal_id(rid)
        if ST.recall(db, "SHADOW_REQUEST", pid):
            return dict(status="ALREADY_REQUESTED", proposal_id=pid)
        try:
            pol = json.loads((kit.fusion_dir / "protocols" / "correction_policy_v1.json").read_text(encoding="utf-8"))
            version = pol["proposal"]["accepted_inbox_versions"][0]
        except (OSError, ValueError, KeyError, IndexError, Unavailable, AttributeError):
            version = 1
        n = resp.get("independent_opportunity_count")
        doc = dict(inbox_version=version, proposal_id=pid, target_engine="fusion", source_engine="FUSION", changes=changes, created_ms=now, expires_ms=now + 60 * 86_400_000,
                   diagnosis="RETAINED_BY_HISTORICAL_REPLAY", question_id=q["question_id"], independent_opportunities=n, max_leverage=20, status="PROPOSED",
                   expected_mechanism=("A historical replay found this bounded change net better than the incumbent with an interval above zero. That is a hypothesis for prospective shadow testing: "
                                       "it confers no prospective credit and no promotion."),
                   lineage=dict(research_id=rid, experiment_id=last["experiment_id"], generation=1, parent=None, evidence_class="HISTORICAL_REPLAY", behavioral_effect=req.get("decision_parameters", {}).get("behavioral_screen")))
        FU._publish(Path(ctl.paths.evolution_inbox) / f"{pid}.json", doc)
        ST.remember(db, now, "SHADOW_REQUEST", pid, "REQUESTED", f"{last['experiment_id']}: retained by replay on {n} independent opportunities; proposal written to the Fusion inbox", None, None, q["question_id"])
        return dict(status="REQUESTED", proposal_id=pid, experiment_id=last["experiment_id"])
    except Exception as e:  # noqa: BLE001 - the transfer must never stop the research cycle; the reason is reported
        return dict(status="ERROR", reason=f"{type(e).__name__}: {str(e)[:160]}")


# ---- one pass -------------------------------------------------------------------------------------------------------------------------------------------------------------------
def _attempt(ctl, env, req, executor, limits, out):
    db, now = ctl.db, ctl.now
    n = attempts(db, req["experiment_id"])
    if n >= limits["max_attempts"]:
        XP.record_failure(db, now, req, f"the request failed {n} times; the bounded retry limit of {limits['max_attempts']} is reached", "EXECUTION_FAILED")
        out["gave_up"] += 1
        return
    ST.remember(db, now, "ATTEMPT", f"{req['experiment_id']}#{n + 1}", "TRIED", "execution attempt", None, None, req["source_question_id"])
    try:
        resp = XP.run(db, now, req, executor, boundaries=limits.get("boundaries") or XP.BOUNDARIES)
        out["executed"] += 1
        dp, act = req["decision_parameters"], resp.get("next_eligible_action")
        if resp.get("executed") and dp.get("kind") in ("CORRECTION", "FORECAST_CONFIGURATION") and act not in ("REGISTER_PROSPECTIVE_SHADOW_NOT_PROMOTION", "COLLECT_MORE_EVIDENCE"):
            key = ST.material_key(dp["changes"]) if dp.get("changes") else "CONFIG|" + dp.get("configuration", "")
            ST.remember(db, now, "MATERIAL", key, "FAILED", f"{act}: net {((resp.get('financial_metrics') or {}).get('net_vs_incumbent'))}, behaviour {resp.get('behavioral_effect')}", None,
                        "a different mechanism or new evidence", req["source_question_id"])
    except XP.ExperimentRefused as e:
        XP.record_failure(db, now, req, "refused before running: " + str(e), "REFUSED")
        out["refused"] += 1
    except Exception as e:                                                             # noqa: BLE001 - one request failing never stops the others; it is retried within its bound
        ctl.incident("autonomy_attempt_failed", req["experiment_id"], f"{type(e).__name__}: {e}")
        out["failed_attempts"] += 1


def run(ctl, mode=None, env=None, kit=None, limits=None):
    """One bounded pass. Returns a summary. Disabled unless a human enabled it; never raises into the controller."""
    db, now = ctl.db, ctl.now
    limits = dict(LIMITS, **(limits or {}))
    if not enabled(db):
        return dict(enabled=False)
    from .executor import ReplayExecutor
    from . import followup as FU
    out = dict(enabled=True, recovered=0, planned=0, executed=0, closed=0, waiting=0, gave_up=0, refused=0, failed_attempts=0, questions=0, skipped=None)
    kit = kit or FU.kit_for(ctl.paths)
    env = env or default_environment(ctl, kit)
    if env is None:
        return dict(out, skipped="the replay engine is not available; nothing is guessed")
    executor = ReplayExecutor(env, limits.get("executor"))
    budget = limits["max_requests_per_tick"]
    for req in XP.pending(db):                                                         # 1. recover
        if budget <= 0:
            break
        _attempt(ctl, env, req, executor, limits, out)
        out["recovered"] += 1
        budget -= 1
    qs, status = published_questions(ctl.paths)
    from . import paired as PR
    claim = limits.get("claim") or (PR.handles if PR.enabled(ctl.paths) else None)     # the paired replay claims its questions when its own operator switch exists
    # optional: a callable that says another, separately recorded investigation already owns a question
    if claim:                                                                          # (the Ubuntu paired Central-Fusion recorded-decision replay claims its PARTICIPATION questions this way);
        owned = [q for q in qs if claim(q)]                                            # default None leaves this loop exactly as it was. A claimed question is left open, never closed or failed here.
        qs = [q for q in qs if not claim(q)]
        out["claimed_elsewhere"] = len(owned)
    out["questions"] = len(qs)
    wins = windows(limits)
    for q in qs:                                                                       # 2. plan and 3. execute
        if closed(db, q["question_id"]) or budget <= 0:
            continue
        if wins is None:
            ST.remember(db, now, "QUESTION", q["question_id"] + "|WAITING_FOR_WINDOW", "WAITING", "no historical window lies before the discovery's own data and after the recorded source start", None, "more history", q["question_id"])
            out["waiting"] += 1
            continue
        hist = history(db, q["question_id"])
        if any(h["response"] is None for h in hist):
            continue                                                                   # an unanswered request is the recover step's business
        step = next_step(ctl, kit, env, q, hist, limits, wins)
        if step[0] == "CLOSE":
            ST.remember(db, now, "QUESTION", q["question_id"] + "|" + step[1], step[1], step[2], None, None, q["question_id"])
            out["closed"] += 1
            if step[1] == "RETAINED" and shadow_transfer_enabled(ctl.paths) and ctl.allows("candidates", mode) and hist:   # like every other proposal: only in a mode that permits candidates
                out.setdefault("shadow_requests", []).append(_shadow_request(ctl, kit, q, hist[-1]))
        elif step[0] == "WAIT":
            out["waiting"] += 1
        else:
            out["planned"] += 1
            _attempt(ctl, env, step[1], executor, limits, out)
            budget -= 1
    if PR.enabled(ctl.paths):                                                          # the consumer of the claim: answers the questions the generic executor left open, diagnostic only
        out["paired"] = PR.run(ctl, mode, sys.modules[__name__], FU)
    return out


def default_environment(ctl, kit):
    """The production environment: the deployed replay engine, the six real members, isolated work folders under this lab's own state. None when the replay engine cannot be loaded."""
    from .executor import Environment
    try:
        M = kit.replay("members")
        paths = ctl.paths
        reused = lambda: M.MemberProvider(M.Reused(paths.home / "trackb-ml", paths.home / "trackb-structure"))
        return Environment(kit, paths.home, paths.experiments_dir, reused, fusion_dir=paths.fusion_code)
    except Unavailable:
        return None
