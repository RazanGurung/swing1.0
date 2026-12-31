"""The scheduled, bounded entry for the Central Brain's learning loop. It is called from the existing analysis task when `brain_learning_enabled` is set in fusion_meta (default: off); it
adds no scheduler and no daemon. Each call: reflect on newly resolved decisions (at most `reflect_limit`), record specialist outcomes, validate pending skills, monitor validated ones, and
only when nothing is pending and enough NEW evidence has arrived since the last mining pass, mine a new cohort on everything observed so far and try to refine validated skills. The next
cohort is therefore always validated on data that did not exist when it was discovered, and the miner is not re-run on almost the same data every tick. Everything it writes is append-only
and shadow-only, inside one transaction (the caller's if it has one)."""
import json

import brain_reflection as BR
import brain_skills as BS

LAST_KEY = "brain_last_discovery_observations"
REDISCOVERY_MIN_NEW = 100


def pending_versions(db, population="EXECUTED"):
    return [(r["skill_id"], r["version"]) for r in db.execute("SELECT skill_id,version,spec FROM brain_skill_versions")
            if BS.state_of(db, r["skill_id"], r["version"]) in ("PROPOSED", "INSUFFICIENT_EVIDENCE") and json.loads(r["spec"]).get("population", "EXECUTED") == population]


def _meta(db, key, default=0):
    r = db.execute("SELECT value FROM fusion_meta WHERE key=?", (key,)).fetchone()
    return json.loads(r[0]) if r else default


def _set_meta(db, key, value):
    db.execute("INSERT INTO fusion_meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json.dumps(value)))


def run(db, portfolio_id, now, *, outcome_lookup=None, base_margin_usd=None, protocol=None, reflect_limit=50, min_new_observations=REDISCOVERY_MIN_NEW, resolver=None):
    own = not db.in_transaction
    if own:
        db.execute("BEGIN IMMEDIATE")
    try:
        out = _run(db, portfolio_id, now, outcome_lookup, base_margin_usd, protocol, reflect_limit, min_new_observations, resolver)
    except BaseException:
        if own:
            db.execute("ROLLBACK")
        raise
    if own:
        db.execute("COMMIT")
    return out


def _run(db, portfolio_id, now, outcome_lookup, base_margin_usd, protocol, reflect_limit, min_new, resolver=None):
    out = dict(reflection=BR.run(db, portfolio_id, now, limit=reflect_limit, outcome_lookup=outcome_lookup, base_margin_usd=base_margin_usd, resolver=resolver))
    out["backlog"] = BR.backlog(db, portfolio_id, now)
    out["validated"] = [list(v) for v in BS.validate(db, portfolio_id, now, protocol=protocol)]
    out["suspended"] = [list(v) for v in BS.monitor(db, portfolio_id, now, protocol=protocol)]
    # the two populations are learned from independently: executed trades, and rejected opportunities with reliable counterfactuals. Neither needs the other to have any evidence at all.
    for pop in BS.POPULATIONS:
        out["discovery" if pop == "EXECUTED" else "discovery_abstained"] = _discover(db, portfolio_id, now, protocol, min_new, pop, out)
    return out


def _discover(db, portfolio_id, now, protocol, min_new, pop, out):
    if pending_versions(db, pop):
        return "SKIPPED_PENDING_VALIDATION"
    obs = BS.observations(db, portfolio_id, population=pop)
    P = dict(BS.PROTOCOL, **(protocol or {}))
    if len(obs) < P["min_dev_n"] + P["min_rest_n"]:
        return "SKIPPED_TOO_FEW_OBSERVATIONS"
    key = LAST_KEY if pop == "EXECUTED" else LAST_KEY + "_abstained"
    if len(obs) < _meta(db, key, 0) + min_new:
        return "SKIPPED_NO_NEW_EVIDENCE"
    cut = max(o["target_ms"] for o in obs)
    d = BS.discover(db, portfolio_id, now, cut, protocol=protocol, population=pop)
    res = dict(tested=d["tested"], proposed=[(p["skill_id"], p["version"]) for p in d["proposed"]], observations=d["observations"])
    if not d["proposed"]:
        out.setdefault("refinement", []).extend((p["skill_id"], p["version"]) for p in BS.refine(db, portfolio_id, now, cut, protocol=protocol) if p["spec"].get("population", "EXECUTED") == pop)
    _set_meta(db, key, len(obs))
    return res
