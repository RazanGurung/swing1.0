"""Read-only evidence readers for Fusion, the leverage engine and Central. Every connection is `mode=ro` (or a bounded private copy); nothing here can write to a sibling engine.
A missing source returns an explicit unavailable marker with its reason, never an empty-but-healthy result."""
import json
import sqlite3

from configuration import B
from database import read_only


def _j(text, default=None):
    try:
        return json.loads(text) if text else default
    except ValueError:
        return default


class Unavailable(Exception):
    pass


# ---- Fusion -------------------------------------------------------------------------------------------------------------------------
def fusion_decisions_after(path, rowid, limit):
    """All Fusion portfolios' decisions registered after `rowid` (incremental scan; the decisions table has an implicit rowid)."""
    out = []
    try:
        with read_only(path) as db:
            for r in db.execute("SELECT rowid AS rid, * FROM fusion_decisions WHERE rowid>? ORDER BY rowid LIMIT ?", (rowid, limit)):
                d = dict(r)
                d["stages"] = _j(d.get("stages"), [])
                d["body"] = _j(d.get("body"), {})
                out.append(d)
    except (sqlite3.Error, OSError) as e:
        raise Unavailable(f"fusion database: {e}")
    return out


def fusion_policy_params(path, policy_id):
    try:
        with read_only(path) as db:
            r = db.execute("SELECT params FROM fusion_policies WHERE policy_id=?", (policy_id,)).fetchone()
            return _j(r[0], {}) if r else {}
    except (sqlite3.Error, OSError):
        return {}


def fusion_usage(path, decision_id):
    try:
        with read_only(path) as db:
            return [dict(r) for r in db.execute("SELECT engine,status,used,fallback,influence FROM fusion_engine_usage WHERE decision_id=?", (decision_id,))]
    except (sqlite3.Error, OSError):
        return []


def fusion_result(path, decision_id):
    """Realised outcome of an executed Fusion decision, with the attribution if one exists. None = the position has no result row yet."""
    try:
        with read_only(path) as db:
            r = db.execute("""SELECT p.position_id,p.leverage,p.margin_usd,p.risk_budget_usd,x.status,x.net_pnl_usd,x.fees_usd,x.funding_usd,x.slippage_usd,x.mfe_usd,x.mae_usd,x.liquidated,x.evidence,x.exit_reason
                              FROM fusion_positions p LEFT JOIN fusion_position_results x ON x.position_id=p.position_id WHERE p.decision_id=?""", (decision_id,)).fetchone()
            if not r:
                return dict(position=False)
            d = dict(r)
            a = db.execute("SELECT body FROM fusion_attributions WHERE position_id=?", (d["position_id"],)).fetchone()
            d["attribution"] = _j(a[0], {}) if a else None
            d["position"] = True
            d["has_result"] = d["status"] is not None
            return d
    except (sqlite3.Error, OSError) as e:
        raise Unavailable(f"fusion database: {e}")


def fusion_counterfactual(path, decision_id):
    try:
        with read_only(path) as db:
            r = db.execute("SELECT net_pnl_usd,evidence,body FROM fusion_counterfactuals WHERE decision_id=? AND kind='NO_TRADE_ALT' ORDER BY leverage LIMIT 1", (decision_id,)).fetchone()
            return dict(r) if r else None
    except (sqlite3.Error, OSError):
        return None


def fusion_cf_attempts(path, decision_id):
    try:
        with read_only(path) as db:
            return db.execute("SELECT count(*) FROM fusion_counterfactuals WHERE decision_id=? AND kind LIKE 'NO_TRADE_ALT%'", (decision_id,)).fetchone()[0]
    except (sqlite3.Error, OSError):
        return 0


def fusion_reports(path):
    """Latest independent comparison per (subject, versus, window) from Fusion's own evaluator database."""
    try:
        with read_only(path) as db:
            rows = db.execute("""SELECT r.subject,r.versus,r.window,r.conclusion,r.body,r.at_ms FROM ev_reports r JOIN (SELECT subject,versus,window,max(report_id) m FROM ev_reports GROUP BY 1,2,3) x
                                 ON x.m=r.report_id""").fetchall()
            return [dict(r, body=_j(r["body"], {})) for r in rows]
    except (sqlite3.Error, OSError):
        return None


def fusion_learning(path):
    """Fusion's own learning artefacts, for the improvement chain: policies, candidates, their events and the mistakes it recorded."""
    out = dict(policy_events=[], candidates=[], candidate_events=[], mistakes=0, available=True)
    try:
        with read_only(path) as db:
            out["policy_events"] = [dict(r) for r in db.execute("SELECT event_id,policy_id,at_ms,event,detail FROM fusion_policy_events ORDER BY event_id")]
            out["candidates"] = [dict(r) for r in db.execute("SELECT candidate_id,policy_id,parent_policy,mutation,hypothesis,created_ms,stage,status,portfolio_id FROM fusion_candidates")]
            out["candidate_events"] = [dict(r) for r in db.execute("SELECT event_id,candidate_id,at_ms,stage,verdict,evidence_class,body FROM fusion_candidate_events ORDER BY event_id")]
            out["mistakes"] = db.execute("SELECT count(*) FROM fusion_mistakes").fetchone()[0]
            out["runs"] = [dict(r) for r in db.execute("SELECT started_ms,software,status,mode FROM engine_runs ORDER BY run_id DESC LIMIT 200")]
    except (sqlite3.Error, OSError):
        out["available"] = False
    return out


def fusion_correction(path):
    """Fusion's correction records (proposal events, challenger origins, per-decision effect counts), read-only. Older Fusion databases without these tables report `supported: False`."""
    out = dict(available=True, supported=False, proposal_events=[], origins=[], effects=[], candidates={}, candidate_events={})
    try:
        with read_only(path) as db:
            have = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "fusion_proposal_events" not in have:
                return out
            out["supported"] = True
            out["proposal_events"] = [dict(r) for r in db.execute("SELECT event_id,proposal_id,state,at_ms,reason,source_ref FROM fusion_proposal_events ORDER BY event_id")]
            out["origins"] = [dict(r) for r in db.execute("SELECT candidate_id,origin,proposal_id,at_ms FROM fusion_candidate_origin")]
            out["effects"] = [dict(r) for r in db.execute("SELECT change_digest,classification,count(*) n FROM fusion_decision_effects GROUP BY change_digest,classification")]
            for r in db.execute("SELECT candidate_id,status,stage,mutation FROM fusion_candidates"):
                out["candidates"][r["candidate_id"]] = dict(r)
            for r in db.execute("SELECT event_id,candidate_id,at_ms,stage,verdict,evidence_class FROM fusion_candidate_events ORDER BY event_id"):
                out["candidate_events"].setdefault(r["candidate_id"], []).append(dict(r))
    except (sqlite3.Error, OSError):
        out["available"] = False
    return out


def fusion_task(path, task):
    try:
        with read_only(path) as db:
            r = db.execute("SELECT last_finished_ms,last_status,detail,last_success_ms,completed_runs FROM task_state WHERE task=?", (task,)).fetchone()
            return dict(r) if r else None
    except (sqlite3.Error, OSError):
        return None


def fusion_latest_ms(path):
    try:
        with read_only(path) as db:
            r = db.execute("SELECT max(registered_ms) FROM fusion_decisions").fetchone()
            return r[0]
    except (sqlite3.Error, OSError):
        return None


# ---- leverage engine -----------------------------------------------------------------------------------------------------------------
def leverage_opportunity(path, asset, slot):
    """The leverage engine's registered opportunity for (asset, slot) with every scenario and its settled result. Returns None when no opportunity is registered
    (a coverage gap to be reported), raises Unavailable when the engine's database cannot be read at all."""
    try:
        with read_only(path) as db:
            o = db.execute("SELECT * FROM leverage_opportunities WHERE asset=? AND slot=? ORDER BY registered_ms DESC LIMIT 1", (asset, slot)).fetchone()
            if not o:
                return None
            opp = dict(o)
            scen = []
            for s in db.execute("""SELECT s.scenario_id,s.side,s.relation,s.leverage,s.margin_usd,s.feasible,s.infeasible_reason,r.status,r.evidence,r.net_pnl_usd,r.liquidated,r.mae_usd,r.mfe_usd,r.flags,
                                          q.state AS qstate,q.reason AS qreason
                                   FROM leverage_scenario_specs s LEFT JOIN leverage_scenario_results r ON r.scenario_id=s.scenario_id LEFT JOIN leverage_settlement_queue q ON q.scenario_id=s.scenario_id
                                   WHERE s.opportunity_id=?""", (opp["opportunity_id"],)):
                scen.append(dict(s))
            opp["scenarios"] = scen
            return opp
    except (sqlite3.Error, OSError) as e:
        raise Unavailable(f"leverage database: {e}")


def leverage_learning(path):
    out = dict(available=True, evaluations=[], promotions=[], rollbacks=[], challengers=[], runs=[])
    try:
        with read_only(path) as db:
            out["evaluations"] = [dict(r) for r in db.execute("""SELECT e.* FROM leverage_evaluations e JOIN (SELECT subject,versus,window,max(rowid) m FROM leverage_evaluations GROUP BY 1,2,3) x ON x.m=e.rowid""")] \
                if _has(db, "leverage_evaluations") else []
            out["promotions"] = [dict(r) for r in db.execute("SELECT * FROM leverage_promotions")] if _has(db, "leverage_promotions") else []
            out["rollbacks"] = [dict(r) for r in db.execute("SELECT * FROM leverage_rollbacks")] if _has(db, "leverage_rollbacks") else []
            out["challengers"] = [dict(r) for r in db.execute("SELECT * FROM leverage_challengers")] if _has(db, "leverage_challengers") else []
            out["runs"] = [dict(r) for r in db.execute("SELECT started_ms,software,status,mode,trigger_source FROM leverage_engine_runs ORDER BY run_id DESC LIMIT 200")]
    except (sqlite3.Error, OSError):
        out["available"] = False
    return out


def _has(db, table):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def leverage_latest_ms(path):
    try:
        with read_only(path) as db:
            return db.execute("SELECT max(registered_ms) FROM leverage_opportunities").fetchone()[0]
    except (sqlite3.Error, OSError):
        return None


# ---- Central -------------------------------------------------------------------------------------------------------------------------
def central_decisions_after(path, rowid, limit):
    out = []
    try:
        with read_only(path) as db:
            for r in db.execute("SELECT rowid AS rid,c,i,at,body,y FROM decisions WHERE rowid>? ORDER BY rowid LIMIT ?", (rowid, limit)):
                d = _j(r["body"], {})
                out.append(dict(rid=r["rid"], asset=r["c"], slot=r["i"], at_ms=r["at"], p=d.get("p"), decision=d.get("decision"), y=r["y"], knowledge=d.get("knowledge")))
    except (sqlite3.Error, OSError) as e:
        raise Unavailable(f"central ledger: {e}")
    return out


CENTRAL_LIVE_STATES = frozenset({"pending", "open", "closed"})


def central_order(path, asset, target_ms):
    try:
        with read_only(path) as db:
            r = db.execute("select status,pnl,entry from orders where model='Central' and coin=? and start=?", (asset, target_ms)).fetchone()
            if not r:
                return None
            ent = _j(r[2], {}) or {}
            # Central's orders.status is 'pending', 'open' or 'closed', or a terminal reason the order was never entered ('already exposed', 'loss limit', 'missed entry window', 'within neutral band', ...).
            # A never-entered order will not close, so it must not be waited for: it is reported as not_entered_reason.
            never = None if r[0] in CENTRAL_LIVE_STATES else r[0]
            return dict(status=r[0], pnl=r[1] if r[0] == "closed" else None, leverage=ent.get("leverage"), margin=ent.get("margin"), not_entered_reason=never)
    except (sqlite3.Error, OSError):
        return None


def slot_target_ms(slot):
    return (slot + 2) * B


def fusion_stage_data(path, decision_ids):
    """The recorded EXPECTED_VALUE and NO_TRADE_ASSESSMENT stage data of the given decisions, read in one pass (threshold replay)."""
    out = {}
    ids = list(decision_ids)
    try:
        with read_only(path) as db:
            for i in range(0, len(ids), 400):
                chunk = ids[i:i + 400]
                q = ",".join("?" * len(chunk))
                for r in db.execute(f"SELECT d.decision_id,d.stages,d.action,d.no_trade_reason,d.policy_id,p.params FROM fusion_decisions d JOIN fusion_policies p ON p.policy_id=d.policy_id WHERE d.decision_id IN ({q})", chunk):
                    st = {s["stage"]: s for s in (_j(r["stages"], []) or [])}
                    out[r["decision_id"]] = dict(ev=st.get("EXPECTED_VALUE"), kn=st.get("KNOWLEDGE_CHECK"), action=r["action"], reason=r["no_trade_reason"], params=_j(r["params"], {}))
    except (sqlite3.Error, OSError) as e:
        raise Unavailable(f"fusion database: {e}")
    return out
