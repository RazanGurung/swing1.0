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


def pending_versions(db):
    return [(r["skill_id"], r["version"]) for r in db.execute("SELECT skill_id,version FROM brain_skill_versions")
            if BS.state_of(db, r["skill_id"], r["version"]) in ("PROPOSED", "INSUFFICIENT_EVIDENCE")]


def _meta(db, key, default=0):
    r = db.execute("SELECT value FROM fusion_meta WHERE key=?", (key,)).fetchone()
    return json.loads(r[0]) if r else default


def _set_meta(db, key, value):
    db.execute("INSERT INTO fusion_meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json.dumps(value)))


def run(db, portfolio_id, now, *, outcome_lookup=None, base_margin_usd=None, protocol=None, reflect_limit=50, min_new_observations=REDISCOVERY_MIN_NEW):
    own = not db.in_transaction
    if own:
        db.execute("BEGIN IMMEDIATE")
    try:
        out = _run(db, portfolio_id, now, outcome_lookup, base_margin_usd, protocol, reflect_limit, min_new_observations)
    except BaseException:
        if own:
            db.execute("ROLLBACK")
        raise
    if own:
        db.execute("COMMIT")
    return out


def _run(db, portfolio_id, now, outcome_lookup, base_margin_usd, protocol, reflect_limit, min_new):
    out = dict(reflection=BR.run(db, portfolio_id, now, limit=reflect_limit, outcome_lookup=outcome_lookup, base_margin_usd=base_margin_usd))
    out["validated"] = [list(v) for v in BS.validate(db, portfolio_id, now, protocol=protocol)]
    out["suspended"] = [list(v) for v in BS.monitor(db, portfolio_id, now, protocol=protocol)]
    if pending_versions(db):
        out["discovery"] = "SKIPPED_PENDING_VALIDATION"
        return out
    obs = BS.observations(db, portfolio_id)
    P = dict(BS.PROTOCOL, **(protocol or {}))
    if len(obs) < P["min_dev_n"] + P["min_rest_n"]:
        out["discovery"] = "SKIPPED_TOO_FEW_OBSERVATIONS"
        out["observations"] = len(obs)
        return out
    if len(obs) < _meta(db, LAST_KEY, 0) + min_new:
        out["discovery"] = "SKIPPED_NO_NEW_EVIDENCE"
        out["observations"] = len(obs)
        return out
    cut = max(o["target_ms"] for o in obs)
    d = BS.discover(db, portfolio_id, now, cut, protocol=protocol)
    out["discovery"] = dict(tested=d["tested"], proposed=[(p["skill_id"], p["version"]) for p in d["proposed"]], observations=d["observations"])
    if not d["proposed"]:
        out["refinement"] = [(p["skill_id"], p["version"]) for p in BS.refine(db, portfolio_id, now, cut, protocol=protocol)]
    _set_meta(db, LAST_KEY, len(obs))
    return out
