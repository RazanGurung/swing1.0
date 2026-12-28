"""Policy receiver: the ONLY door through which an external controller can influence Fusion's champion, and it can only ask.

The promotion controller writes small signed-by-digest request files into a directory it owns. Fusion validates every field, records every state transition in an
append-only table and applies a request through the SAME lifecycle code that already promotes and rolls back challengers (`analysis.lifecycle`). Nothing here edits a
policy, a parameter, a threshold or a leverage limit. A request that is malformed, expired, aimed at a policy that changed, or claiming more than 20x leverage or real
trading is refused and the refusal is recorded. With no request directory nothing happens at all.

Two request kinds exist:
  AUTHORISE_PROMOTION  permits one correction-derived challenger whose independent evaluation already passed the unchanged promotion gates to become the primary. It
                       never lowers a gate: `lifecycle` still requires VALIDATED_IMPROVEMENT, `promotion_min_matched` and `promotion_min_weeks`.
  SAFETY_ROLLBACK      restores the previous primary after a hard safety failure, or pauses new entries of the primary when no safe previous policy exists."""
import hashlib
import json
import re
from pathlib import Path

import database as D
from configuration import MAX_LEVERAGE, dump

REQUEST_ID = re.compile(r"^[AR]-[A-Za-z0-9_.-]{4,64}$")
MODES = ("AUTOMATIC_PAPER_PROMOTION", "AUTOMATIC_PAPER_CANARY")
SAFETY_REASONS = ("LEVERAGE_LIMIT_VIOLATION", "UNAUTHORIZED_POLICY_CHANGE", "INVALID_POLICY_DIGEST", "INVALID_MARGIN_ALLOCATION", "UNSUPPORTED_EXECUTION_POLICY",
                  "CORRUPTED_POLICY_BUNDLE", "CRITICAL_INPUT_INTEGRITY_FAILURE", "ACTIVATION_RECEIPT_MISMATCH", "PERFORMANCE_DETERIORATION")
MAX_VALIDITY_MS = 24 * 3_600_000
AUTH_KEYS = {"request_version", "request_id", "kind", "candidate_id", "policy_id", "params_digest", "champion_policy_id", "mode", "max_leverage", "real_trading", "issued_ms",
             "expires_ms", "evidence_digest", "controller"}
ROLL_KEYS = {"request_version", "request_id", "kind", "reason", "from_portfolio", "to_portfolio", "max_leverage", "real_trading", "issued_ms", "expires_ms", "evidence_digest", "controller"}


def params_digest(params):
    return hashlib.sha256(dump(params).encode()).hexdigest()


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and x == x and x not in (float("inf"), float("-inf"))


def state(db, request_id):
    r = db.execute("SELECT state FROM fusion_promotion_requests WHERE request_id=? ORDER BY event_id DESC LIMIT 1", (request_id,)).fetchone()
    return r[0] if r else None


def _event(db, now, request_id, kind, st, reason=None, body=None):
    db.execute("INSERT OR IGNORE INTO fusion_promotion_requests(request_id,kind,state,at_ms,reason,body) VALUES(?,?,?,?,?,?)", (request_id, kind, st, now, reason, dump(body) if body is not None else None))


def validate(eng, doc, now):
    """Returns (canonical, errors). Structure first, then identity against Fusion's own records."""
    errs = []
    if not isinstance(doc, dict):
        return None, ["not an object"]
    kind = doc.get("kind")
    allowed = AUTH_KEYS if kind == "AUTHORISE_PROMOTION" else ROLL_KEYS if kind == "SAFETY_ROLLBACK" else None
    if allowed is None:
        return None, [f"unknown kind {kind!r}"]
    extra = sorted(set(doc) - allowed)
    missing = sorted(allowed - set(doc))
    if extra:
        errs.append("unknown fields: " + ", ".join(extra))
    if missing:
        errs.append("missing fields: " + ", ".join(missing))
    if errs:
        return None, errs
    rid = doc["request_id"]
    if not isinstance(rid, str) or not REQUEST_ID.match(rid) or rid[0] != ("A" if kind == "AUTHORISE_PROMOTION" else "R"):
        errs.append("request_id is malformed")
    if doc["request_version"] != 1:
        errs.append("unsupported request_version")
    if doc["max_leverage"] != MAX_LEVERAGE or isinstance(doc["max_leverage"], bool):
        errs.append(f"max_leverage must be exactly {MAX_LEVERAGE}")
    if doc["real_trading"] is not False:
        errs.append("real_trading must be false")
    if not (_num(doc["issued_ms"]) and _num(doc["expires_ms"])) or doc["expires_ms"] <= doc["issued_ms"] or doc["expires_ms"] - doc["issued_ms"] > MAX_VALIDITY_MS:
        errs.append("issued_ms/expires_ms must be numbers with a validity of at most 24 hours")
    elif now > doc["expires_ms"]:
        errs.append("the request expired")
    elif doc["issued_ms"] > now + 300_000:
        errs.append("the request is issued in the future")
    if not isinstance(doc["evidence_digest"], str) or not re.fullmatch(r"[0-9a-f]{64}", doc["evidence_digest"]):
        errs.append("evidence_digest must be a sha256")
    if errs:
        return None, errs
    primary = eng.meta("primary_portfolio_id", "fusion-primary")
    if kind == "AUTHORISE_PROMOTION":
        if doc["mode"] not in MODES:
            errs.append(f"mode must be one of {MODES}")
        c = eng.db.execute("SELECT c.*,p.params FROM fusion_candidates c JOIN fusion_policies p ON p.policy_id=c.policy_id WHERE c.candidate_id=?", (doc["candidate_id"],)).fetchone()
        if c is None:
            errs.append("unknown candidate")
        else:
            if c["policy_id"] != doc["policy_id"]:
                errs.append("the candidate's policy is not the one named in the request")
            if params_digest(json.loads(c["params"])) != doc["params_digest"]:
                errs.append("the policy parameters do not match the request digest")
            if c["status"] not in ("ACTIVE", "PROMOTION_ELIGIBLE"):
                errs.append(f"the candidate is {c['status']}, not eligible")
        cur = eng.db.execute("SELECT policy_id FROM fusion_portfolios WHERE portfolio_id=?", (primary,)).fetchone()
        if cur is None or cur[0] != doc["champion_policy_id"]:
            errs.append("the incumbent champion changed since the request was prepared")
    else:
        if doc["reason"] not in SAFETY_REASONS:
            errs.append("unknown safety reason")
        if doc["from_portfolio"] != primary:
            errs.append("from_portfolio is not the current primary")
    return (dict(doc) if not errs else None), errs


def consume(eng, now):
    """Idempotent: a request is judged once; repeated delivery records nothing new."""
    d = getattr(eng.paths, "promotion_requests_dir", None)
    out = dict(seen=0, accepted=0, rejected=0, invalid=0)
    if d is None or not Path(d).is_dir():
        return dict(out, inbox="absent")
    for f in sorted(Path(d).glob("[AR]-*.json"))[:100]:
        try:
            doc = json.loads(f.read_bytes())
        except (OSError, ValueError):
            out["invalid"] += 1
            continue
        out["seen"] += 1
        rid = doc.get("request_id") if isinstance(doc, dict) else None
        if not isinstance(rid, str) or not REQUEST_ID.match(rid):
            out["invalid"] += 1
            continue
        if state(eng.db, rid) is not None:
            continue
        kind = doc.get("kind") if doc.get("kind") in ("AUTHORISE_PROMOTION", "SAFETY_ROLLBACK") else "UNKNOWN"
        _event(eng.db, now, rid, kind, "RECEIVED", None, dict(file=f.name))
        canon, errs = validate(eng, doc, now)
        if canon is None:
            _event(eng.db, now, rid, kind, "REJECTED", "; ".join(errs)[:500], dict(errors=errs))
            out["rejected"] += 1
        else:
            _event(eng.db, now, rid, kind, "ACCEPTED", None, dict(request=canon))
            out["accepted"] += 1
    return out


def authorised(eng, candidate_id, now):
    """True when an accepted, unexpired, unused authorisation names this candidate AND the stored policy still has the authorised digest."""
    for r in eng.db.execute("SELECT request_id,body FROM fusion_promotion_requests WHERE kind='AUTHORISE_PROMOTION' AND state='ACCEPTED' ORDER BY event_id DESC"):
        req = json.loads(r["body"])["request"]
        if req["candidate_id"] != candidate_id or now > req["expires_ms"] or state(eng.db, r["request_id"]) != "ACCEPTED":
            continue
        row = eng.db.execute("SELECT p.params FROM fusion_candidates c JOIN fusion_policies p ON p.policy_id=c.policy_id WHERE c.candidate_id=?", (candidate_id,)).fetchone()
        if row and params_digest(json.loads(row[0])) == req["params_digest"]:
            return True
    return False


def mark_used(eng, candidate_id, now):
    for r in eng.db.execute("SELECT request_id FROM fusion_promotion_requests WHERE kind='AUTHORISE_PROMOTION' AND state='ACCEPTED'").fetchall():
        if state(eng.db, r["request_id"]) != "ACCEPTED":
            continue
        req = json.loads(eng.db.execute("SELECT body FROM fusion_promotion_requests WHERE request_id=? AND state='ACCEPTED'", (r["request_id"],)).fetchone()[0])["request"]
        if req["candidate_id"] == candidate_id:
            _event(eng.db, now, r["request_id"], "AUTHORISE_PROMOTION", "CONSUMED", None, dict(candidate_id=candidate_id, primary=eng.meta("primary_portfolio_id")))


def apply_rollbacks(eng, now):
    """Apply accepted safety rollbacks. Restoring the previous primary reuses exactly the state transition `analysis.lifecycle` performs; if there is nothing safe to
    restore, the primary stops taking NEW paper entries (positions already open are never touched) and an incident is recorded."""
    done = []
    for r in eng.db.execute("SELECT request_id,body FROM fusion_promotion_requests WHERE kind='SAFETY_ROLLBACK' AND state='ACCEPTED' ORDER BY event_id").fetchall():
        rid = r["request_id"]
        if state(eng.db, rid) != "ACCEPTED":
            continue
        req = json.loads(r["body"])["request"]
        primary = eng.meta("primary_portfolio_id", "fusion-primary")
        prev = eng.meta("previous_primary_portfolio_id")
        if primary != req["from_portfolio"]:
            _event(eng.db, now, rid, "SAFETY_ROLLBACK", "SUPERSEDED", "the primary is no longer the one this request named")
            continue
        if prev and prev == req["to_portfolio"] and eng.db.execute("SELECT 1 FROM fusion_portfolios WHERE portfolio_id=?", (prev,)).fetchone():
            pol = eng.db.execute("SELECT policy_id FROM fusion_portfolios WHERE portfolio_id=?", (primary,)).fetchone()[0]
            eng.db.execute("INSERT INTO fusion_reviews(at_ms,subject,versus,window,conclusion,body) VALUES(?,?,?,?,?,?)", (now, primary, prev, "SAFETY_ROLLBACK", "ROLLED_BACK", dump(dict(reason=req["reason"], request=rid))))
            eng.set_meta("primary_portfolio_id", prev)
            eng.set_meta("previous_primary_portfolio_id", None)
            eng.db.execute("INSERT INTO fusion_policy_events(policy_id,at_ms,event,detail) VALUES(?,?,?,?)", (pol, now, "ROLLED_BACK", f"safety rollback {req['reason']} ({rid})"))
            eng.db.execute("UPDATE fusion_candidates SET status='ROLLED_BACK',stage='MONITORING' WHERE policy_id=?", (pol,))
            c = eng.db.execute("SELECT candidate_id FROM fusion_candidates WHERE policy_id=?", (pol,)).fetchone()
            if c:
                eng.db.execute("INSERT INTO fusion_candidate_events(candidate_id,at_ms,stage,verdict,evidence_class,body) VALUES(?,?,?,?,?,?)", (c[0], now, "MONITORING", "ROLLED_BACK", "INDEPENDENTLY_VALIDATED", dump(dict(safety=req["reason"], request=rid))))
            _event(eng.db, now, rid, "SAFETY_ROLLBACK", "APPLIED", None, dict(restored=prev, from_portfolio=primary))
            done.append((rid, "RESTORED"))
        else:
            eng.set_meta("entries_paused", dump(dict(portfolio=primary, reason=req["reason"], request=rid, at_ms=now)))
            eng.incident("entries_paused", rid, f"no safe previous policy to restore after {req['reason']}; new paper entries of {primary} are paused", klass="SAFETY")
            _event(eng.db, now, rid, "SAFETY_ROLLBACK", "APPLIED_PAUSED", None, dict(paused=primary))
            done.append((rid, "PAUSED"))
    return done


def entries_paused(eng, portfolio_id):
    raw = eng.meta("entries_paused")
    if not raw:
        return False
    try:
        return json.loads(raw).get("portfolio") == portfolio_id
    except ValueError:
        return True          # a corrupted pause record fails closed
