"""Research memory: every terminal review leaves a finding, and generation consults it so an unchanged failed approach is not repeated."""
import configuration as C
from stats import digest


def finding_for(item, review):
    s = review["summary"]
    gain = s.get("gain")
    text = (f"{item['id']}: paired Brier gain versus the incumbent {gain:+.5f} (95% CI {s['ci'][0]:+.5f} to {s['ci'][1]:+.5f}) over {s['n']} settled decisions"
            if gain is not None and s.get("ci") else f"{item['id']}: no estimable gain")
    return text + f"; verdict {review['verdict']}"


def record(db, now, policy_id, kind, config_hash, verdict, evidence_n, conclusion):
    status = {C.V_ACCEPTED: "SUPPORTED_IMPROVEMENT", C.V_DEGRADED: "CONFIRMED_HARMFUL", C.V_NONE: "CONFIRMED_NO_BENEFIT", C.V_REJECTED: "CONFIRMED_NO_BENEFIT"}.get(verdict, "INCONCLUSIVE")
    mid = "M-" + digest([policy_id, verdict])[:12]
    db.execute("INSERT OR IGNORE INTO research_memory(memory_id,kind,asset,finding,config_hash,outcome,evidence_n,conclusion,status,policy_id,created_ms) "
               "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (mid, kind, None, conclusion, config_hash, verdict, evidence_n, conclusion, status, policy_id, now))
    return mid


def consult(db, kind, settled_now, grow=1.5, extra=120):
    """True when generating another `kind` policy is allowed. Blocked after repeated confirmed failures unless evidence has grown."""
    rows = db.execute("SELECT evidence_n,status FROM research_memory WHERE kind=? AND status IN ('CONFIRMED_NO_BENEFIT','CONFIRMED_HARMFUL') ORDER BY created_ms DESC", (kind,)).fetchall()
    if len(rows) < 3:
        return True, None
    last_n = max(r[0] for r in rows)
    if settled_now >= last_n * grow and settled_now >= last_n + extra:
        return True, "evidence grew since the last confirmed failures"
    return False, f"{len(rows)} confirmed failures of this approach; waiting for materially more evidence ({last_n} -> {int(last_n * grow)})"
