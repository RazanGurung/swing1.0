"""Behavioural-effect gate. Uses Fusion's OWN decision-path analysis (never a simplified substitute) over Fusion's recorded decisions. A candidate that changes no decision cannot have an economic
effect, so it must not consume expensive simulation; and a change that clears one condition while another still fails is a DEPENDENT failure, not a reason to keep lowering the same threshold."""
import json
from collections import Counter

from .reuse import Unavailable

CHANGING = ("DECISION_EFFECT_CONFIRMED", "DOWNSTREAM_CONSTRAINT_UNKNOWN")


def _decision(d):
    d = dict(d)
    if isinstance(d.get("stages"), str):
        d["stages"] = json.loads(d["stages"])
    return d


def effect(kit, changes, decisions, limit=2000):
    """changes: {param: [current, proposed]}. Returns the aggregate effect over `decisions` plus the remaining binding conditions. Raises Unavailable when Fusion's code is not loadable."""
    c = kit.correction
    proto = kit.fusion_protocol()
    bounds = kit.tunable_bounds()
    unknown = sorted(k for k in changes if k not in bounds)
    if unknown:
        raise Unavailable("the loaded Fusion cannot review " + ", ".join(unknown))
    by, blockers, ev_after, examples = Counter(), Counter(), [], []
    newly_accepted = newly_rejected = changed = 0
    for d in decisions[:limit]:
        d = _decision(d)
        r = c.decision_path(d, changes, proto)
        cls = r["classification"]
        by[cls] += 1
        if cls in CHANGING:
            changed += 1
            if r.get("effect") == "ADDS_EXPOSURE":
                newly_accepted += 1
            elif r.get("effect") == "REMOVES_EXPOSURE":
                newly_rejected += 1
        for cond in r.get("after", []):
            if cond.get("passes") is False:
                blockers[cond["name"]] += 1
                if cond["name"] == "EXPECTED_VALUE_POSITIVE" and cond.get("value") is not None:
                    ev_after.append(cond["value"])
        if len(examples) < 6 and cls not in CHANGING:
            examples.append(dict(decision_id=d.get("decision_id"), classification=cls, first_blocker=r.get("first_blocker"), explanation=r.get("explanation")))
    n = sum(by.values())
    return dict(evaluated=n, changed=changed, newly_accepted=newly_accepted, newly_rejected=newly_rejected, by_classification=dict(by), remaining_blockers=dict(blockers),
                insufficient=by.get("INSUFFICIENT_REPLAY_EVIDENCE", 0), ev_after=dict(n=len(ev_after), mean=(sum(ev_after) / len(ev_after) if ev_after else None), max=(max(ev_after) if ev_after else None)),
                examples=examples, changes={k: list(v) for k, v in changes.items()})


def dependent_failure(eff):
    """The audited pattern: the change clears the threshold it names yet no decision changes because another condition keeps failing. Returns the binding condition name or None."""
    if eff["evaluated"] == 0 or eff["changed"] > 0:
        return None
    if not eff["remaining_blockers"]:
        return None
    name, n = max(eff["remaining_blockers"].items(), key=lambda kv: (kv[1], kv[0]))
    return name if n >= max(1, eff["evaluated"] // 4) else None
