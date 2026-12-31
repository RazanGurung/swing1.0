"""Bounded, sequential, resumable deliberation over one immutable evidence packet.

One call to `run` performs as many sequential inferences as the budgets allow and then stops; it is meant to be called from an existing bounded tick, not from a new scheduler.
Every attempt, deferral, failure and release is an append-only event, so a crash at any point is recovered by calling `run` again: completed assessments are never regenerated (the
database refuses a second one), an interrupted attempt is counted against the budget and recorded as interrupted, and a model that did not confirm its release blocks the next load.

The independent round shows every model only the frozen packet. A single optional targeted challenge shows one model concise summaries of the disagreement. Synthesis is deterministic;
there is no LLM synthesis in this build. Consensus is never treated as proof and a majority never decides anything: the output is an organised set of claims, disagreements,
rejected claims and numerically testable experiments for the existing research lifecycle."""
import json

import reasoning_models as RM
import reasoning_packet as RP
from reasoning_models import canonical, sha

DEFERRED = ("DEFERRED_RESOURCE_PRESSURE", "DEFERRED_CRITICAL_WORKLOAD", "DEFERRED_DEADLINE", "DEFERRED_MODEL_CHANGED", "DEFERRED_ADMISSION", "DEFERRED_PROVIDER_UNAVAILABLE")


def register_models(db, usable, cfg, now):
    for m in usable:
        db.execute("INSERT OR IGNORE INTO brain_models(model_key,model_id,provider,model,digest,family,config,first_seen_ms) VALUES(?,?,?,?,?,?,?,?)",
                   (m["model_key"], m["id"], cfg["provider"], m["model"], m["digest"], m["family"], canonical({k: v for k, v in m.items() if k not in ("digest", "model_key")}), now))


def open_deliberation(db, cfg, packet, now, provider=None):
    """Idempotent: the same packet under the same configuration and the same installed model versions is the same deliberation. When a provider is given, the resolved model
    identities (id@digest) are part of that identity, so a replaced model version is evaluated afresh on the same packet instead of inheriting the old result."""
    keys = sorted(m["model_key"] for m in RM.roster(cfg, provider)[0]) if provider is not None else []
    cd = sha(RM.config_digest(cfg) + "|" + ",".join(keys))
    did = "DL-" + sha(packet["packet_digest"] + cd)[:20]
    db.execute("INSERT OR IGNORE INTO brain_deliberations(deliberation_id,packet_id,packet_digest,purpose,decision_cutoff_ms,expires_ms,config_digest,opened_ms,packet) VALUES(?,?,?,?,?,?,?,?,?)",
               (did, packet["packet_id"], packet["packet_digest"], packet["purpose"], packet["decision_cutoff_ms"], packet["expires_ms"], cd, now, canonical(packet)))
    return did


def _event(db, did, kind, now, m=None, role=None, rnd=None, status=None, detail=None, **kw):
    db.execute("INSERT INTO brain_inference_events(deliberation_id,model_key,role,round,kind,status,detail,input_tokens,output_tokens,seconds,peak_mem_mb,at_ms) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
               (did, m["model_key"] if m else None, role, rnd, kind, status, (detail or "")[:300] or None, kw.get("input_tokens"), kw.get("output_tokens"), kw.get("seconds"), kw.get("peak_mem_mb"), now))


def _counts(db, did):
    rows = db.execute("SELECT model_key,round,kind,count(*) n FROM brain_inference_events WHERE deliberation_id=? GROUP BY model_key,round,kind", (did,)).fetchall()
    c = {}
    for r in rows:
        c[(r["model_key"], r["round"], r["kind"])] = r["n"]
    return c


def used_inferences(db, did):
    return db.execute("SELECT count(*) FROM brain_inference_events WHERE deliberation_id=? AND kind='STARTED'", (did,)).fetchone()[0]


def recover(db, did, now):
    """Record any attempt that started and never finished as INTERRUPTED. It stays counted in the budget (the model may have consumed the resources)."""
    c = _counts(db, did)
    for (key, rnd, kind), n in list(c.items()):
        if kind != "STARTED":
            continue
        done = sum(c.get((key, rnd, k), 0) for k in ("COMPLETED", "FAILED", "INTERRUPTED"))
        for _ in range(n - done):
            _event(db, did, "INTERRUPTED", now, dict(model_key=key), None, rnd, "INTERRUPTED", "attempt started and never finished")


def assessments(db, did):
    out = []
    for r in db.execute("SELECT * FROM brain_assessments WHERE deliberation_id=? ORDER BY round,model_key", (did,)):
        out.append(dict(r, body=json.loads(r["body"]), issues=json.loads(r["issues"])))
    return out


def run(db, did, cfg, provider, sampler, clock, *, deadline_ms=None, critical_busy=lambda: False, known_failed=lambda h: False):
    """Advance one deliberation as far as budgets and resources allow. Returns a status string. Safe to call repeatedly."""
    RM.check_config(cfg)
    if not cfg["enabled"]:
        return "REASONING_DISABLED"
    lim = cfg["limits"]
    d = db.execute("SELECT * FROM brain_deliberations WHERE deliberation_id=?", (did,)).fetchone()
    if d is None:
        raise KeyError(did)
    if db.execute("SELECT 1 FROM brain_syntheses WHERE deliberation_id=?", (did,)).fetchone():
        return "ALREADY_SYNTHESISED"
    packet = json.loads(d["packet"])
    started = clock()
    now = started
    if now >= d["expires_ms"]:
        return _finish(db, did, packet, cfg, "EXPIRED", clock(), known_failed, {})
    usable, unavailable = RM.roster(cfg, provider)
    register_models(db, usable, cfg, now)
    if not usable:
        _event(db, did, "NO_MODELS", now, status="NO_MODELS", detail=canonical(unavailable))
        return "NO_MODELS"
    recover(db, did, now)
    fam = {m["id"]: m["family"] for m in usable}
    # ---- independent round: every model sees only the frozen packet ----------------------------------------------------------------------------------------------
    for m in usable:
        r = _one(db, did, cfg, provider, sampler, clock, packet, m, 1, None, started, deadline_ms, critical_busy)
        if r in DEFERRED or r == "RELEASE_NOT_CONFIRMED":
            return r
    done = [a for a in assessments(db, did) if a["round"] == 1 and a["status"] in ("VALID", "VALID_WITH_DOWNGRADES")]
    if not done:
        return _finish(db, did, packet, cfg, "NO_VALID_ASSESSMENT", clock(), known_failed, {}, unavailable)
    comp = RP.compare([a["body"] for a in done], fam)
    # ---- one optional targeted challenge --------------------------------------------------------------------------------------------------------------------------
    have_challenge = any(a["round"] == 2 for a in assessments(db, did)) or db.execute("SELECT 1 FROM brain_inference_events WHERE deliberation_id=? AND kind='CHALLENGE_SKIPPED'", (did,)).fetchone()
    if comp["needs_challenge"] and not have_challenge:
        if used_inferences(db, did) >= lim["max_total_inferences"] or lim["max_additional_challenges"] < 1:
            _event(db, did, "CHALLENGE_SKIPPED", clock(), status="BUDGET", detail="no inference budget left for the targeted challenge")
        else:
            pick = next((m for m in usable if m["role"] == "investigator" and any(a["model_key"] == m["model_key"] for a in done)), None) or next((m for m in usable if any(a["model_key"] == m["model_key"] for a in done)), None)
            others = [dict(model_id=a["body"]["model_id"], claims=[dict(claim=o["claim"][:120], evidence_ids=o["evidence_ids"], classification=o["classification"]) for o in a["body"]["observations"][:3]])
                      for a in done if a["model_key"] != pick["model_key"]]
            r = _one(db, did, cfg, provider, sampler, clock, packet, pick, 2, dict(conflicts=comp["conflicts"][:3], perspectives=others), started, deadline_ms, critical_busy, assessment_type="TARGETED_CHALLENGE")
            if r in DEFERRED or r == "RELEASE_NOT_CONFIRMED":
                return r
    return _finish(db, did, packet, cfg, "COMPLETE" if len(done) == len(usable) else "PARTIAL", clock(), known_failed, fam, unavailable)


def _one(db, did, cfg, provider, sampler, clock, packet, m, rnd, others, started, deadline_ms, critical_busy, assessment_type="INDEPENDENT"):
    lim = cfg["limits"]
    if db.execute("SELECT 1 FROM brain_assessments WHERE deliberation_id=? AND model_key=? AND round=?", (did, m["model_key"], rnd)).fetchone():
        return "ALREADY_DONE"
    role = m["role"]
    last = "PROVIDER_ERROR"
    while True:
        c = _counts(db, did)
        attempts = c.get((m["model_key"], rnd, "STARTED"), 0)
        if attempts > lim["max_retries_per_inference"]:
            return _persist(db, did, m, role, rnd, last, {}, ["every attempt failed"], clock(), packet)
        if used_inferences(db, did) >= lim["max_total_inferences"]:
            _event(db, did, "BUDGET_EXHAUSTED", clock(), m, role, rnd, "BUDGET", "total inference budget reached")
            return "BUDGET_EXHAUSTED"
        now = clock()
        wall_left = lim["max_total_wall_seconds"] - (now - started) / 1000
        ok, status, detail = _admission(db, did, provider, sampler, lim, m, now, deadline_ms, critical_busy, wall_left)
        if status == "DEFERRED_MODEL_CHANGED":
            # the model installed now is not the version this deliberation approved: this model is finished here (recorded, never credited under the old identity); the next deliberation
            # resolves the new digest as a new identity and starts afresh. The other models are unaffected.
            _event(db, did, "FAILED", now, m, role, rnd, "DIGEST_MISMATCH", detail)
            return _persist(db, did, m, role, rnd, "DIGEST_MISMATCH", {}, [detail], now, packet)
        if not ok:
            _event(db, did, "DEFERRED", now, m, role, rnd, status, detail)
            return status
        _event(db, did, "STARTED", now, m, role, rnd, "STARTED")
        try:
            args = (m, RP.SYSTEM, RP.prompt(packet, role, others), m["num_ctx"], lim["max_output_tokens"], min(lim["max_inference_seconds"], max(1, int(wall_left))))
            if getattr(provider, "accepts_identity", False):
                out = provider.generate(*args, identity=_identity(db, did, packet, m, role, rnd, assessment_type))
            else:
                out = provider.generate(*args)
            err = None
        except RM.InferenceError as e:
            out, err = None, e
        except Exception as e:                                   # any provider fault is a recorded failure, never a crash that loses the budget count
            out, err = None, RM.InferenceError("PROVIDER_ERROR", type(e).__name__)
        try:
            released = provider.release(m)
        except Exception:
            released = False
        t = clock()
        if err is not None:
            last = err.kind
            _event(db, did, "FAILED", t, m, role, rnd, err.kind, err.detail)
        else:
            st, body, issues = RP.validate_assessment(out["text"], out.get("truncated"), packet, m, role, assessment_type)
            last = st
            _event(db, did, "COMPLETED", t, m, role, rnd, st, "; ".join(issues)[:300], input_tokens=out.get("input_tokens"), output_tokens=out.get("output_tokens"), seconds=out.get("seconds"))
        _event(db, did, "RELEASED" if released else "RELEASE_NOT_CONFIRMED", t, m, role, rnd, "CONFIRMED" if released else "UNCONFIRMED")
        if err is None and st in ("VALID", "VALID_WITH_DOWNGRADES"):
            _persist(db, did, m, role, rnd, st, body, issues, t, packet)
            return "OK" if released else "RELEASE_NOT_CONFIRMED"
        if not released:
            return "RELEASE_NOT_CONFIRMED"


def _identity(db, did, packet, m, role, rnd, assessment_type):
    """The immutable description of ONE logical inference. A retransmission after a crash has the same identity, so a runner that already finished it answers from its record; an
    interrupted attempt does not consume an identity (the next try is the same logical attempt), a finished one does (the next try is a new attempt). The execution guarantee is therefore
    at-most-one RECORDED result per identity and at-least-once EXECUTION when a worker dies between starting and recording: exactly-once cannot be promised across that window."""
    c = _counts(db, did)
    finished = sum(c.get((m["model_key"], rnd, k), 0) for k in ("COMPLETED", "FAILED"))
    return dict(deliberation_id=did, packet_digest=packet["packet_digest"], model_key=m["model_key"], digest=m["digest"], role=role, round=rnd, assessment_type=assessment_type,
                prompt_version=RP.PROMPT_VERSION, attempt=finished + 1)


def _clear_orphans(provider):
    """A model JEV's own runner loaded, that no live lease protects, is the leftover of a worker that died: release it, then observe again. Anything else resident (an unrelated workload, or a
    model another JEV worker is using under a live lease) is never touched: it is returned so admission defers. Providers that cannot say who owns what are treated as having no orphans."""
    if not hasattr(provider, "resident_state"):
        return [x for x in provider.resident() if x]
    st = provider.resident_state()
    orphans = [x for x in st["models"] if x in st["owned_by_jev"] and x not in st["leased"]]
    for x in orphans:
        provider.release(dict(model=x))
    return [x for x in (provider.resident_state()["models"] if orphans else st["models"]) if x]


def _admission(db, did, provider, sampler, lim, m, now, deadline_ms, critical_busy, wall_left):
    """Everything is observed again, from the runner, immediately before the load. Returns (ok, status, detail). An observation that cannot be made is a deferral, never an assumption:
    admitting on a guess is the unsafe direction."""
    try:
        d = provider.describe(m["model"])
        if not d or not d.get("available") or d.get("digest") != m["digest"]:
            return False, "DEFERRED_MODEL_CHANGED", "the installed model is not the approved version (digest changed, model removed or unreadable)"
        resident = _clear_orphans(provider)
        ok, status = RM.admit(m, sampler(), lim, now, deadline_ms=deadline_ms, critical_busy=critical_busy(), other_resident=resident, wall_left_s=wall_left)
        if not ok:
            return False, status, "resident: " + ",".join(resident) if resident else ""
        if hasattr(provider, "admit"):
            a = provider.admit(m, int(m["size_mb"] * RM.MEM_FACTOR + RM.RESERVE_MEM_MB), lim["max_inference_seconds"] + 30)
            if not a["admitted"]:
                return False, "DEFERRED_ADMISSION", a["reason"]
    except RM.InferenceError as e:
        return False, "DEFERRED_PROVIDER_UNAVAILABLE", f"{e.kind}: {e.detail}"[:200]
    except Exception as e:
        return False, "DEFERRED_RESOURCE_PRESSURE", type(e).__name__
    return True, "ADMITTED", ""


def _persist(db, did, m, role, rnd, status, body, issues, now, packet):
    late = 1 if packet["purpose"] == "PRE_DECISION" and now >= packet["decision_cutoff_ms"] else 0
    aid = "AS-" + sha(f"{did}|{m['model_key']}|{rnd}")[:20]
    db.execute("INSERT OR IGNORE INTO brain_assessments(assessment_id,deliberation_id,model_key,role,round,status,body,issues,late,at_ms) VALUES(?,?,?,?,?,?,?,?,?,?)",
               (aid, did, m["model_key"], role, rnd, status, canonical(body), canonical(issues), late, now))
    return status


def _finish(db, did, packet, cfg, status, now, known_failed, fam, unavailable=None):
    got = [a for a in assessments(db, did)]
    ok = [a for a in got if a["status"] in ("VALID", "VALID_WITH_DOWNGRADES")]
    comp = RP.compare([a["body"] for a in ok], fam) if ok else None
    exps, seen = [], set()
    for a in ok:
        for e in a["body"]["proposed_experiments"]:
            k = sha(e["kind"] + "|" + " ".join(e["hypothesis"].lower().split()))
            if k in seen:
                continue
            seen.add(k)
            exps.append(dict(e, experiment_digest=k, proposed_by=a["body"]["model_id"], similar_to_failed=bool(known_failed(e["hypothesis"])), status="PROPOSAL_ONLY"))
    qs = sorted({q for a in ok for q in a["body"]["research_questions"]})
    supported = [dict(claim=o["claim"], evidence_ids=o["evidence_ids"], by=a["body"]["model_id"]) for a in ok for o in a["body"]["observations"] if o["classification"] == "SUPPORTED"]
    still = comp["conflicts"] if comp else []
    late = any(a["late"] for a in got)
    body = dict(status=status, model_failures=[dict(model_key=a["model_key"], round=a["round"], status=a["status"]) for a in got if a not in ok], unavailable_models=unavailable or {},
                comparison=comp, supported_observations=supported, unresolved_disagreements=still, rejected_claims=comp["unsupported_claims"] if comp else [], research_questions=qs,
                proposed_experiments=exps, consensus_is_proof=False, inference_count=used_inferences(db, did), packet_id=packet["packet_id"], mode=cfg["mode"],
                influences_decision=False)
    usable = 1 if (packet["purpose"] == "PRE_DECISION" and ok and not late and status in ("COMPLETE", "PARTIAL")) else 0
    db.execute("INSERT OR IGNORE INTO brain_syntheses(deliberation_id,status,body,usable_for_decision,at_ms) VALUES(?,?,?,?,?)", (did, status, canonical(body), usable, now))
    return status
