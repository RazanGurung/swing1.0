"""Atomic, sectioned, read-only publication. Each section is written to a temporary file and renamed; the manifest (with sha256 of every section) is written last, so a reader that sees a manifest sees a complete set."""
import hashlib
import json
import os
import time

from . import accounting as ACC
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
    est_rows = [dict(opp_id=d["opp_id"], asset=d["asset"], target_ms=d["target_ms"], incumbent=d["estimates"].get("incumbent"), economics=d["estimates"].get("economics_calibrated"),
                     realised_r_dir=(d["outcome"] or {}).get("r_dir")) for d in decisions if d["estimates"]]
    abst = [dict(opp_id=d["opp_id"], asset=d["asset"], target_ms=d["target_ms"], estimate=d["estimates"].get("incumbent"), outcome=d["outcome"]) for d in decisions if (d["estimates"].get("incumbent") or {}).get("ev_unit", 1) <= 0]
    acc_rows = [dict(r_dir=(d["outcome"] or {}).get("r_dir"), cost=(d["estimates"].get("incumbent") or {}).get("cost_used")) for d in decisions if (d["estimates"].get("incumbent") or {}).get("ev_unit", 1) <= 0]
    costs = _rows(db, "SELECT at_ms,status,n,body FROM eco_costs ORDER BY est_id DESC LIMIT 20")
    for c in costs:
        c["body"] = _j(c["body"])
    comparisons = _rows(db, "SELECT cmp_id,at_ms,subject,versus,evidence_class,matched,verdict,body FROM eco_comparisons ORDER BY cmp_id DESC LIMIT 200")
    for c in comparisons:
        c["body"] = _j(c["body"])
    actions = []
    for o in opps[:200]:
        r = db.execute("SELECT body FROM eco_actions WHERE opp_id=?", (o["opp_id"],)).fetchone()
        if r:
            b = _j(r["body"])
            actions.append(dict(opp_id=o["opp_id"], asset=o["asset"], target_ms=o["target_ms"], best=b["best"], no_trade=b["no_trade"], considered=b["considered"], any_positive_ev=b["any_positive_ev"],
                                fusion_action=b.get("fusion_action"), capital_usd=b.get("capital_usd"), capital_basis=b.get("capital_basis")))
    integration = dict(consumers=[dict(engine="fusion-lab", state="ECONOMICS_PARAMETERS_SUPPORTED_DEFAULT_OFF", note="economics@1 parameters exist in the Fusion EV stage; absent parameters reproduce the incumbent exactly"),
                                  dict(engine="promotion-lab", state="NO_ECONOMICS_RECEIVER", note="promotion protocol v1 refuses new rules; a v2 bundle schema is required before any canary or promotion"),
                                  dict(engine="paper-portfolios", state="NOT_ACTIVATED", note="the primary Fusion portfolio is never changed by this engine")],
                       modes=eng.proto["modes"], current_mode=eng.mode(), real_trading=False, max_leverage=20)
    return {"summary": summary, "health": dict(runs=runs, incidents=inc, mode_log=_rows(db, "SELECT * FROM eco_mode_log ORDER BY at_ms DESC LIMIT 20")),
            "decisions": dict(decisions=decisions), "expected_value": dict(rows=est_rows), "calibration": dict(models=cal), "abstentions": dict(rows=abst, accounting=ACC.missed_value(acc_rows)), "costs": dict(estimates=costs), "comparisons": dict(rows=comparisons), "actions": dict(rows=actions), "mistakes": dict(patterns=patterns),
            "challengers": dict(challengers=cands), "integration": integration,
            "provenance": dict(protocol_version=eng.proto["version"], protocol_sha256=eng.proto_sha, ev_version="economics@1", generated_ms=now)}


def publish(eng):
    from datetime import datetime, timezone
    out = eng.paths.publish
    out.mkdir(parents=True, exist_ok=True)
    secs, files = sections(eng), {}
    at = datetime.fromtimestamp(eng.clock() / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for name, body in secs.items():
        data = (json.dumps(dict(schema_version=1, generated_at=at, data=body), sort_keys=True, indent=1, default=str) + "\n").encode()
        tmp = out / f".{name}.tmp"
        tmp.write_bytes(data)
        os.replace(tmp, out / f"{name}.json")
        files[f"{name}.json"] = hashlib.sha256(data).hexdigest()
    man = (json.dumps(dict(schema_version=1, generated_at=at, data=dict(files=files, protocol_sha=eng.proto_sha, mode=eng.mode())), sort_keys=True) + "\n").encode()
    tmp = out / ".manifest.tmp"
    tmp.write_bytes(man)
    os.replace(tmp, out / "manifest.json")
    return files
