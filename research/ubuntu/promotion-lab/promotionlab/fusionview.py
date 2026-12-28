"""A read-only window onto Fusion's own database and the independent evaluator's stored comparisons. Nothing here writes; the controller never trusts a status word it can verify from a record."""
import json
import sqlite3
from contextlib import closing

from .db import open_db


class FusionUnavailable(Exception):
    pass


def guarded(fn):
    """Any sqlite failure reading Fusion's database (corrupt file, locked, missing table) becomes one explicit, catchable condition."""
    import functools

    @functools.wraps(fn)
    def wrapper(*a, **k):
        try:
            return fn(*a, **k)
        except sqlite3.Error as e:
            raise FusionUnavailable(f"{fn.__name__}: {e}")
    return wrapper


def _open(path):
    try:
        return open_db(path, readonly=True)
    except sqlite3.Error as e:
        raise FusionUnavailable(f"{path}: {e}")


@guarded
def state(paths):
    """champion / previous champion portfolios and policies, candidates, pause flag. Raises FusionUnavailable when the database cannot be read."""
    with closing(_open(paths.fusion_db)) as db:
        meta = {r["key"]: json.loads(r["value"]) for r in db.execute("SELECT key,value FROM fusion_meta")}          # Fusion stores every meta value JSON-encoded
        pf = {r["portfolio_id"]: dict(r) for r in db.execute("SELECT portfolio_id,kind,policy_id FROM fusion_portfolios")}
        pol = {r["policy_id"]: dict(policy_id=r["policy_id"], params=json.loads(r["params"]), params_hash=r["params_hash"], parent=r["parent"]) for r in db.execute("SELECT * FROM fusion_policies")}
        primary = meta.get("primary_portfolio_id", "fusion-primary")
        prev = meta.get("previous_primary_portfolio_id")
        cands = {r["candidate_id"]: dict(r) for r in db.execute("SELECT * FROM fusion_candidates")}
        origin = {r["candidate_id"]: dict(r) for r in db.execute("SELECT * FROM fusion_candidate_origin")}
        events = {}
        for r in db.execute("SELECT policy_id,event,at_ms,detail FROM fusion_policy_events ORDER BY event_id"):
            events.setdefault(r["policy_id"], []).append(dict(r))
        pause = meta.get("entries_paused")
    return dict(primary=primary, previous=prev, portfolios=pf, policies=pol, candidates=cands, origin=origin, policy_events=events, entries_paused=pause,
                champion_policy=pf[primary]["policy_id"] if primary in pf else None, previous_policy=pf[prev]["policy_id"] if prev in pf else None)


@guarded
def decisions_since(paths, portfolio_id, since_ms, limit=500):
    """Decisions this portfolio REGISTERED (recorded) at or after `since_ms`: the policy actually used and the leverage chosen (to verify an activation receipt and to audit the ceiling)."""
    with closing(_open(paths.fusion_db)) as db:
        return [dict(r) for r in db.execute("SELECT decision_id,policy_id,slot,decided_ms,action,leverage,margin_usd FROM fusion_decisions WHERE portfolio_id=? AND registered_ms>=? ORDER BY registered_ms LIMIT ?",
                                            (portfolio_id, since_ms, limit))]


@guarded
def request_state(paths, request_id):
    """What Fusion's receiver recorded about a request (its own append-only ledger). None when it has not seen it."""
    with closing(_open(paths.fusion_db)) as db:
        try:
            r = db.execute("SELECT state,reason,at_ms FROM fusion_promotion_requests WHERE request_id=? ORDER BY event_id DESC LIMIT 1", (request_id,)).fetchone()
        except sqlite3.Error:
            return None                                          # an older Fusion without the receiver: reported by the caller as an unavailable receiver
        return dict(r) if r else None


@guarded
def receiver_available(paths):
    with closing(_open(paths.fusion_db)) as db:
        return bool(db.execute("SELECT 1 FROM sqlite_master WHERE name='fusion_promotion_requests'").fetchone())


def reports(paths):
    """The independent evaluator's latest stored comparison per (window, subject, versus)."""
    try:
        ev = _open(paths.evaluator_db)
    except FusionUnavailable:
        return {}
    out = {}
    with closing(ev):
        try:
            for r in ev.execute("SELECT * FROM ev_reports r WHERE at_ms=(SELECT max(at_ms) FROM ev_reports)"):
                out[(r["window"], r["subject"], r["versus"])] = dict(at_ms=r["at_ms"], conclusion=r["conclusion"], body=json.loads(r["body"]))
        except sqlite3.Error:
            pass
    return out


@guarded
def candidate_events(paths, candidate_id):
    with closing(_open(paths.fusion_db)) as db:
        return [dict(r) | dict(body=json.loads(r["body"])) for r in db.execute("SELECT stage,verdict,evidence_class,body,at_ms FROM fusion_candidate_events WHERE candidate_id=? ORDER BY event_id", (candidate_id,))]


def proposals(paths):
    """Latest state of every correction proposal Fusion has judged: {proposal_id: dict(state, reason, body)}."""
    out = {}
    with closing(_open(paths.fusion_db)) as db:
        try:
            for r in db.execute("SELECT proposal_id,state,reason,body,at_ms FROM fusion_proposal_events ORDER BY event_id"):
                out[r["proposal_id"]] = dict(state=r["state"], reason=r["reason"], body=json.loads(r["body"]) if r["body"] else {}, at_ms=r["at_ms"])
        except sqlite3.Error:
            pass
    return out


@guarded
def promotion_baseline(paths, subject_portfolio):
    """How many matched decisions the independent evaluator had counted when Fusion promoted this challenger (the PROMOTED review Fusion wrote). Post-promotion evidence is whatever accumulates beyond it."""
    with closing(_open(paths.fusion_db)) as db:
        r = db.execute("SELECT body,at_ms FROM fusion_reviews WHERE subject=? AND conclusion='PROMOTED' ORDER BY review_id DESC LIMIT 1", (subject_portfolio,)).fetchone()
        if not r:
            return None
        b = json.loads(r["body"])
        return dict(matched=int(b.get("matched") or 0), at_ms=r["at_ms"])
