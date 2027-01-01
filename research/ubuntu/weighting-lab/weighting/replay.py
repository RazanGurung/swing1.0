"""Chronological walk-forward replay (historical reconstruction). For each evaluated opportunity the policy sees only outcomes already
scored at that opportunity's decision time, uses the model versions recorded then, and is scored afterwards. The result is labelled
HISTORICAL_RECONSTRUCTION and is never mixed with prospective shadow evidence."""
import time

import configuration as C
from evaluation import review
from weighting import ensemble


def replay(observations, policy_cfg, proto, max_points=250, deadline=None, history_cap=1500, ext=None):
    """observations: [{asset, slot, at, inputs, y, scored}] for one or both assets. Returns rows compatible with evaluation.review.compare."""
    out = []
    by_asset = {}
    for o in observations:
        by_asset.setdefault(o["asset"], []).append(o)
    prev = {}
    for asset, obs in by_asset.items():
        obs = sorted(obs, key=lambda o: o["slot"])
        settled = [o for o in obs if o["y"] is not None]
        min_hist = proto["replay"]["min_history_slots"]
        points = [o for o in settled if sum(1 for s in settled if s["slot"] < o["slot"]) >= min_hist][-max_points:]
        for o in points:
            if deadline is not None and time.monotonic() > deadline:
                return out, "TIME_BUDGET_EXHAUSTED"
            # information available when Central decided: scored by then, slot finished at least four slots earlier
            hist = [h for h in reversed(settled) if h["scored"] is not None and h["scored"] <= o["at"] and h["slot"] + 4 <= o["at"] // C.B][:history_cap]
            d = ensemble.decide(policy_cfg, dict(asset=asset, slot=o["slot"], at=o["at"], inputs=o["inputs"], history=hist, proto=proto, ext=ext, regime=o.get("regime"), prev=prev.get(asset)))
            if d["p_combined"] is None:
                continue
            prev[asset] = d["weights"]
            out.append(dict(asset=asset, slot=o["slot"], p=d["p_combined"], action=d["action"], ip=o["central_p"], idec=o.get("central_decision"), y=o["y"]))
    return out, "COMPLETE"


def summarize(rows, proto):
    if not rows:
        return dict(n=0, status="INSUFFICIENT_EVIDENCE")
    s = review.compare(rows, "ip", proto)
    s["coverage"] = review.coverage(rows)
    s["provenance"] = "HISTORICAL_RECONSTRUCTION"
    s["note"] = "walk-forward over Central's recorded history; not prospective evidence"
    return s
