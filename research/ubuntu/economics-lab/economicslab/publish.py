"""Atomic, sectioned, read-only publication. Each section is written to a temporary file and renamed; the manifest (with sha256 of every section) is written last, so a reader that sees a manifest sees a complete set."""
import hashlib
import json
import os
import time

from . import db as DB


def _rows(db, sql, args=()):
    return [dict(r) for r in db.execute(sql, args)]


def _j(x):
    try:
        return json.loads(x) if isinstance(x, str) else x
    except ValueError:
        return x


def sections(eng):
    db, now = eng.db, eng.clock()
    opps = _rows(db, "SELECT * FROM eco_opportunities ORDER BY target_ms DESC LIMIT 500")
    est = {}
    for r in db.execute("SELECT opp_id,policy,body FROM eco_estimates"):
        est.setdefault(r["opp_id"], {})[r["policy"]] = _j(r["body"])
    outc = {r["opp_id"]: dict(r) for r in db.execute("SELECT * FROM eco_outcomes")}
    decisions = []
    for o in opps:
        oc = outc.get(o["opp_id"])
        decisions.append(dict(o, estimates=est.get(o["opp_id"], {}), outcome=(None if oc is None else dict(oc, flags=_j(oc["flags"]) if "flags" in oc else None, body=_j(oc.get("body"))))))
    cal = _rows(db, "SELECT * FROM eco_calibration ORDER BY model_id DESC LIMIT 20")
    for c in cal:
        c["params"], c["evidence"] = _j(c["params"]), _j(c["evidence"])
    patterns = _rows(db, "SELECT pattern,count(*) events,min(at_ms) first_ms,max(at_ms) latest_ms FROM eco_pattern_events GROUP BY pattern")
    cands = []
    for c in _rows(db, "SELECT * FROM eco_candidates ORDER BY created_ms DESC"):
        ev = _rows(db, "SELECT at_ms,state,reason FROM eco_candidate_events WHERE challenger_id=? ORDER BY event_id", (c["challenger_id"],))
        ex = _rows(db, "SELECT at_ms,kind,evidence_class,body FROM eco_experiments WHERE challenger_id=? ORDER BY exp_id", (c["challenger_id"],))
        for x in ex:
            x["body"] = _j(x["body"])
        cands.append(dict(challenger_id=c["challenger_id"], family=c["family"], created_ms=c["created_ms"], spec=_j(c["body"]), state=(ev[-1]["state"] if ev else None), events=ev, experiments=ex))
    n_out = db.execute("SELECT count(*), sum(complete) FROM eco_outcomes").fetchone()
    runs = _rows(db, "SELECT run_id,started_ms,finished_ms,mode,status FROM eco_runs ORDER BY run_id DESC LIMIT 20")
    inc = _rows(db, "SELECT at_ms,kind,ref,detail FROM eco_incidents ORDER BY incident_id DESC LIMIT 50")
    summary = dict(mode=eng.mode(), opportunities=len(opps), matured=n_out[0], complete=int(n_out[1] or 0), calibration=(cal[0] if cal else None), patterns=len(patterns), challengers=len(cands),
                   floors=dict(promotion_min_matched=eng.proto["evaluation"]["promotion_min_matched"], promotion_min_weeks=eng.proto["evaluation"]["promotion_min_weeks"]),
                   claims=dict(profitability_claimed=False, self_improvement_claimed=False, note="No profitability or improvement claim is made from observation, tests or backtests; only validated prospective evidence can support one."))
    return {"summary": summary, "health": dict(runs=runs, incidents=inc, mode_log=_rows(db, "SELECT * FROM eco_mode_log ORDER BY at_ms DESC LIMIT 20")),
            "decisions": decisions, "calibration": cal, "mistakes": dict(patterns=patterns), "challengers": cands,
            "provenance": dict(protocol_version=eng.proto["version"], protocol_sha256=eng.proto_sha, ev_version="economics@1", generated_ms=now)}


def publish(eng):
    out = eng.paths.publish
    out.mkdir(parents=True, exist_ok=True)
    secs, digests = sections(eng), {}
    for name, body in secs.items():
        data = json.dumps(dict(section=name, generated_ms=eng.clock(), body=body), sort_keys=True, indent=1, default=str).encode()
        tmp = out / f".{name}.tmp"
        tmp.write_bytes(data)
        os.replace(tmp, out / f"{name}.json")
        digests[name] = hashlib.sha256(data).hexdigest()
    man = json.dumps(dict(version=1, generated_ms=eng.clock(), mode=eng.mode(), sections=digests), sort_keys=True, indent=1).encode()
    tmp = out / ".manifest.tmp"
    tmp.write_bytes(man)
    os.replace(tmp, out / "manifest.json")
    return digests
