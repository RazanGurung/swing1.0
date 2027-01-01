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


# ---- recorded decisions and their settled outcomes (read-only), used by the closed-loop evolution package ---------------------------------------------------------------------------
@guarded
def decisions(paths, portfolio_id=None, limit=2000):
    """Fusion's recorded decisions (all stage data included), newest last, for the primary portfolio unless one is named. Rows are plain dicts; `stages` stays as stored."""
    with closing(_open(paths.fusion_db)) as db:
        if portfolio_id is None:
            r = db.execute("SELECT value FROM fusion_meta WHERE key='primary_portfolio_id'").fetchone()
            portfolio_id = json.loads(r[0]) if r else "fusion-primary"
        cols = "decision_id,portfolio_id,policy_id,asset,slot,target_ms,decided_ms,action,side,leverage,p_fused,uncertainty,ev_usd,score_usd,regime,regime_fallback,no_trade_reason,stages,provenance"
        return [dict(r) for r in db.execute(f"SELECT {cols} FROM fusion_decisions WHERE portfolio_id=? ORDER BY slot,asset LIMIT ?", (portfolio_id, limit))]


@guarded
def outcomes(paths, decision_ids=None):
    """Settled results per decision: executed positions and the shared simulator's counterfactuals for decisions Fusion did not take.
    {decision_id: dict(pnl, evidence, kind, flags)}. Anything unsettled is simply absent: no outcome is ever assumed."""
    out = {}
    with closing(_open(paths.fusion_db)) as db:
        try:
            for r in db.execute("SELECT p.decision_id, r.net_pnl_usd, r.evidence, r.flags FROM fusion_position_results r JOIN fusion_positions p ON p.position_id=r.position_id WHERE r.status='SETTLED'"):
                out[r["decision_id"]] = dict(pnl=r["net_pnl_usd"], evidence=r["evidence"], kind="TRADE", flags=_flags(r["flags"]))
            for r in db.execute("SELECT decision_id, kind, leverage, net_pnl_usd, evidence, body FROM fusion_counterfactuals WHERE kind LIKE 'NO_TRADE%' AND net_pnl_usd IS NOT NULL ORDER BY (leverage IS NULL), leverage"):
                out.setdefault(r["decision_id"], dict(pnl=r["net_pnl_usd"], evidence=r["evidence"], kind=r["kind"], flags=_flags(r["body"], key="flags")))
        except sqlite3.Error:
            pass
    return {k: v for k, v in out.items() if decision_ids is None or k in decision_ids}


def _flags(raw, key=None):
    try:
        v = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return []
    if key and isinstance(v, dict):
        v = v.get(key)
    return [x for x in (v or []) if isinstance(x, str)] if isinstance(v, list) else []
