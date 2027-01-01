"""Recurring pattern memory: success patterns, weakness patterns, and abstention patterns (missed profits, protective rules, excessive conservatism).

One pattern = one (kind, key). Its evidence is counted per INDEPENDENT opportunity (a slot and asset decided by several portfolios counts once). A single observation is an observation;
a pattern needs `min_independent` independent opportunities; a "validated finding" needs the skill assessment to say so. Nothing is promoted because a trade made money."""
import json
from collections import defaultdict

import database as D
import skill
from configuration import B, canonical, digest

WEEK = 7 * 24 * 3600 * 1000
PREFERRED = ("fusion-primary", "central")
STATES = ("OBSERVATION", "RECURRING", "CANDIDATE_EXPLANATION", "VALIDATED", "RETAINED", "RETIRED")


def latest_rows(eng):
    """Evaluated reviews (latest revision each) joined with their source facts and first-stop condition."""
    return [dict(r) for r in eng.db.execute("""
        SELECT r.review_id,r.source_engine,r.portfolio_id,r.policy_id,r.asset,r.slot,r.target_ms,r.action,r.side,r.leverage,r.margin_usd,r.regime,r.first_reason,r.provenance,
               e.rev,e.financial_outcome,e.alt_outcome,e.realized_net_usd,e.alt_net_usd,e.quality,e.root_causes,e.evidence_provenance,e.alt_mae_usd,
               (SELECT condition FROM abstention_conditions c WHERE c.review_id=r.review_id AND c.role='FIRST_STOP') AS first_stop
        FROM decision_reviews r JOIN decision_evaluations e ON e.review_id=r.review_id
        JOIN (SELECT review_id, max(rev) m FROM decision_evaluations GROUP BY review_id) x ON x.review_id=e.review_id AND x.m=e.rev
        ORDER BY r.target_ms, r.asset""")]


def _independent(rows):
    """One row per (engine, asset, slot): the primary portfolio's if present, else the first."""
    best = {}
    for r in rows:
        k = (r["source_engine"], r["asset"], r["slot"])
        rank = PREFERRED.index(r["portfolio_id"]) if r["portfolio_id"] in PREFERRED else len(PREFERRED)
        if k not in best or rank < best[k][0]:
            best[k] = (rank, r)
    return sorted((v[1] for v in best.values()), key=lambda r: (r["target_ms"], r["asset"]))


def _weeks(rows):
    t = [r["target_ms"] for r in rows if r["evidence_provenance"] == "PROSPECTIVE_SHADOW"]
    return (max(t) - min(t)) / WEEK if len(t) > 1 else 0.0


def _groups(rows, key_fn):
    g = defaultdict(list)
    for r in rows:
        for k in key_fn(r):
            g[k].append(r)
    return g


def candidates(eng, rows):
    """(kind, key, context, rows, value_fn, sign) for every group that could become a pattern."""
    out = []
    ev = [r for r in rows if r["financial_outcome"] != "UNRESOLVED"]
    # abstentions grouped by the first condition that stopped them (+ asset, + regime)
    ab = [r for r in ev if r["action"] == "NO_TRADE" and r["alt_net_usd"] is not None and r["alt_outcome"] in ("MISSED_PROFIT", "AVOIDED_LOSS", "FINANCIALLY_NEUTRAL")]
    for k, g in _groups(ab, lambda r: [(r["source_engine"], r["first_stop"] or "UNKNOWN", "ALL"), (r["source_engine"], r["first_stop"] or "UNKNOWN", r["asset"]),
                                       (r["source_engine"], r["first_stop"] or "UNKNOWN", "regime=" + (r["regime"] or "unknown"))]).items():
        out.append(("ABSTENTION", f"{k[0]}|{k[1]}|{k[2]}", k, g, lambda r: r["alt_net_usd"]))
    # executed decisions: losses by root cause, successes by context
    tr = [r for r in ev if r["action"] == "TRADE" and r["realized_net_usd"] is not None]
    wk = [r for r in tr if r["financial_outcome"] == "LOSS"]
    for k, g in _groups(wk, lambda r: [(r["source_engine"], c["cause"], r["asset"]) for c in json.loads(r["root_causes"]) if c["cause"] != "UNEXPLAINED"] or [(r["source_engine"], "UNEXPLAINED", r["asset"])]).items():
        out.append(("WEAKNESS", f"{k[0]}|{k[1]}|{k[2]}", k, g, lambda r: r["realized_net_usd"]))
    sc = [r for r in tr if r["financial_outcome"] == "PROFIT" and r["quality"] in ("SUPPORTED_BY_AVAILABLE_EVIDENCE",)]
    for k, g in _groups(sc, lambda r: [(r["source_engine"], "ALL", r["asset"]), (r["source_engine"], "regime=" + (r["regime"] or "unknown"), r["asset"])]).items():
        out.append(("SUCCESS", f"{k[0]}|{k[1]}|{k[2]}", k, g, lambda r: r["realized_net_usd"]))
    return out


def state_for(n_ind, conclusion, prev, proto):
    pcs = proto["patterns"]
    if prev in ("RETAINED", "VALIDATED") and conclusion in ("DETERIORATING", "NO_DEMONSTRATED_ADVANTAGE"):
        return "RETIRED"
    if conclusion == "INDEPENDENTLY_VALIDATED":
        return "RETAINED" if prev in ("VALIDATED", "RETAINED") else "VALIDATED"
    if prev == "CANDIDATE_EXPLANATION" and n_ind >= pcs["min_independent"]:
        return "CANDIDATE_EXPLANATION"
    return "RECURRING" if n_ind >= pcs["min_independent"] else "OBSERVATION"


def upsert(eng, now, kind, key, ctx, group, value_fn, proto):
    ind = _independent(group)
    values = [value_fn(r) for r in ind]
    n_ind = len(ind)
    flags = [r["evidence_provenance"] == "PROSPECTIVE_SHADOW" for r in ind]
    fam = 1
    a = skill.assess(values, prospective_flags=flags, weeks_prospective=_weeks(ind), proto=proto, family_size=fam, recent=True)
    pid = "P-" + digest((kind, key), 16)
    prev = eng.db.execute("SELECT state,occurrence_count,independent_count,conclusion,first_ms,experiment_id,body FROM patterns WHERE pattern_id=?", (pid,)).fetchone()
    state = state_for(n_ind, a["conclusion"], prev["state"] if prev else None, proto)
    if kind == "SUCCESS" and state in ("VALIDATED", "RETAINED") and a["n_prospective"] < proto["skill"]["min_matched_for_conclusion"]:
        state = "RECURRING"
    impact = round(sum(values), 4)
    liq = sum(1 for r in ind if r.get("alt_mae_usd") is not None and False)
    body = dict(kind=kind, context=ctx, assessment=a, values_recent=[round(v, 3) for v in values[-10:]], provenance_mix=dict(prospective=sum(flags), reconstructed=len(flags) - sum(flags)),
                interpretation={"ABSTENTION": "mean_alt_net > 0: the abstentions forwent profit; < 0: they protected capital", "WEAKNESS": "losing trades associated with this cause", "SUCCESS": "profitable supported trades; not evidence of skill until validated"}[kind])
    engine, a1, a2 = ctx
    asset = a2 if a2 in ("BTC", "ETH") else None
    context = None if a2 in ("ALL", "BTC", "ETH") else a2
    if kind != "ABSTENTION" and a1.startswith("regime="):
        context = a1
    pol = ",".join(sorted({r["policy_id"] for r in ind if r["policy_id"]}))[:120]
    changed = (prev is None or prev["state"] != state or prev["independent_count"] != n_ind or prev["conclusion"] != a["conclusion"])
    first = prev["first_ms"] if prev else now
    if prev is None:
        eng.db.execute("INSERT INTO patterns VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (pid, kind, engine, asset, context, pol, key, state, len(group), n_ind, impact, None, a["conclusion"], "MIXED" if len(set(flags)) > 1 else "PROSPECTIVE" if flags and flags[0] else "RECONSTRUCTED",
                        first, now, None, None, None, None, canonical(body)))
    else:
        eng.db.execute("UPDATE patterns SET state=?,occurrence_count=?,independent_count=?,impact_usd=?,conclusion=?,last_ms=?,policy_version=?,body=? WHERE pattern_id=?",
                       (state, len(group), n_ind, impact, a["conclusion"], now, pol, canonical(body), pid))
    if changed:
        eng.db.execute("INSERT INTO pattern_events(pattern_id,at_ms,state,occurrence_count,independent_count,impact_usd,conclusion,note) VALUES(?,?,?,?,?,?,?,?)",
                       (pid, now, state, len(group), n_ind, impact, a["conclusion"], a["reason"][:200]))
    for r in group:
        eng.db.execute("INSERT OR IGNORE INTO pattern_members VALUES(?,?)", (pid, r["review_id"]))
    return pid, state, a


def conservatism(eng, now, rows, proto):
    """Is the system becoming systematically inactive? Reported as a descriptive signal for investigation; it never forces a trade."""
    p = proto["patterns"]
    out = []
    for engine in {r["source_engine"] for r in rows}:
        ind = _independent([r for r in rows if r["source_engine"] == engine])
        # decisions of this engine, chronological, including those not yet evaluated, for the run length
        allr = eng.db.execute("SELECT action,first_reason,target_ms,asset FROM decision_reviews WHERE source_engine=? AND portfolio_id IN ('fusion-primary','central') ORDER BY target_ms,asset", (engine,)).fetchall()
        run, best, reason_run, best_reason = 0, 0, None, None
        for r in allr:
            if r["action"] == "NO_TRADE":
                run += 1
                if run > best:
                    best, best_reason = run, r["first_reason"]
            else:
                run = 0
        n = len(allr)
        rate = (sum(1 for r in allr if r["action"] == "NO_TRADE") / n) if n else None
        sig = bool(n >= p["conservatism_min_n"] and ((rate or 0) >= p["conservatism_rate"] or best >= p["conservatism_run_length"]))
        reasons = defaultdict(int)
        for r in allr:
            if r["action"] == "NO_TRADE":
                reasons[r["first_reason"]] += 1
        out.append(dict(engine=engine, decisions=n, abstention_rate=None if rate is None else round(rate, 4), longest_rejection_run=best, run_reason=best_reason,
                        dominant_reason=max(reasons, key=reasons.get) if reasons else None, signal=sig,
                        note="a descriptive signal for investigation; abstention may be correct, and the engine never forces activity"))
    return out


def mark_recurring(eng, now):
    """Executed decisions that are members of a recurring weakness get a new evaluation revision with quality RECURRING_WEAKNESS (the original revision stays)."""
    n = 0
    rows = eng.db.execute("""SELECT DISTINCT m.review_id FROM pattern_members m JOIN patterns p ON p.pattern_id=m.pattern_id JOIN decision_reviews r ON r.review_id=m.review_id
                             WHERE p.kind='WEAKNESS' AND p.state IN ('RECURRING','CANDIDATE_EXPLANATION','VALIDATED','RETAINED') AND r.action='TRADE'""").fetchall()
    for (rid,) in rows:
        e = eng.db.execute("SELECT * FROM decision_evaluations WHERE review_id=? ORDER BY rev DESC LIMIT 1", (rid,)).fetchone()
        if e is None or e["quality"] in ("RECURRING_WEAKNESS", "PROCESS_VIOLATION"):
            continue
        rev = e["rev"] + 1
        eng.db.execute("""INSERT INTO decision_evaluations SELECT review_id,?,?,financial_outcome,alt_outcome,realized_net_usd,alt_name,alt_net_usd,alt_margin_usd,alt_evidence,alt_mae_usd,hindsight_cell,
                          hindsight_net_usd,'RECURRING_WEAKNESS','INVESTIGATE_CORRECTION',root_causes,supporting,limitations,evidence_provenance FROM decision_evaluations WHERE review_id=? AND rev=?""", (rev, now, rid, e["rev"]))
        eng.db.execute("UPDATE review_status SET rev=? WHERE review_id=?", (rev, rid))
        n += 1
    return n


def run(eng, now):
    proto = eng.proto
    rows = latest_rows(eng)
    made = []
    with D.tx(eng.db):
        for kind, key, ctx, group, fn in candidates(eng, rows):
            n_ind = len(_independent(group))
            if n_ind < 2 and not eng.db.execute("SELECT 1 FROM patterns WHERE kind=? AND key=?", (kind, key)).fetchone():
                continue        # one observation is not recorded as a pattern; it stays in its decision review
            made.append(upsert(eng, now, kind, key, ctx, group, fn, proto))
        marked = mark_recurring(eng, now)
    cons = conservatism(eng, now, rows, proto)
    eng.set_meta("conservatism", canonical(cons))
    return dict(patterns=len(made), recurring_marked=marked, conservatism=cons)
