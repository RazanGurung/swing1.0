"""Independent evaluation. This module never produces a weight; it only compares recorded shadow decisions with what Central actually
recorded, after outcomes settle. Success criteria come from the frozen protocol and the hypothesis registered before testing."""
import json

import configuration as C
from stats import block_bootstrap, brier, digest, ece, flat_mean, group_blocks, logloss, mean, sign_flip_p

Q = "SELECT s.asset, s.slot, s.p_combined p, s.action, o.central_p ip, o.central_decision idec, o.y y FROM shadow_decisions s " \
    "JOIN observations o ON o.asset=s.asset AND o.slot=s.slot WHERE s.policy_id=? AND o.y IS NOT NULL AND s.p_combined IS NOT NULL ORDER BY s.slot, s.asset"


def paired_rows(db, policy_id):
    return [dict(r) for r in db.execute(Q, (policy_id,)).fetchall()]


def other_rows(db, policy_id, other_id):
    """Rows for policy_id with the comparator's probability aligned slot by slot. other_id == 'incumbent' uses what Central recorded."""
    if other_id == "incumbent":
        return paired_rows(db, policy_id), "ip"
    base = {(r["asset"], r["slot"]): r for r in paired_rows(db, other_id)}
    rows = []
    for r in paired_rows(db, policy_id):
        o = base.get((r["asset"], r["slot"]))
        if o:
            rows.append({**r, "cp": o["p"]})
    return rows, "cp"


def compare(rows, key, proto):
    """Paired comparison statistics. Positive gain means the policy forecast better (lower Brier) than the comparator."""
    if not rows:
        return dict(n=0, status="INSUFFICIENT_EVIDENCE")
    diffs = [brier(r[key], r["y"]) - brier(r["p"], r["y"]) for r in rows]
    blocks = group_blocks(list(zip(rows, diffs)), lambda t: t[0]["slot"], proto["review"]["block_slots"])
    dblocks = [[d for _, d in b] for b in blocks]
    ps, ips, ys = [r["p"] for r in rows], [r[key] for r in rows], [r["y"] for r in rows]
    out = dict(n=len(rows), blocks=len(dblocks), gain=mean(diffs), brier_policy=mean(brier(p, y) for p, y in zip(ps, ys)), brier_comparator=mean(brier(p, y) for p, y in zip(ips, ys)),
               logloss_gain=mean(logloss(i, y) - logloss(p, y) for p, i, y in zip(ps, ips, ys)),
               ece_policy=ece(ps, ys) if len(rows) >= proto["reliability"]["calibration_min_settled"] else None,
               ece_comparator=ece(ips, ys) if len(rows) >= proto["reliability"]["calibration_min_settled"] else None)
    ci = block_bootstrap(dblocks, flat_mean, proto["review"]["bootstrap_resamples"], "ci:" + digest(len(rows)))
    out["ci"] = list(ci) if ci else None
    means = [sum(b) / len(b) for b in dblocks]
    out["p_value"] = sign_flip_p(means, "sf:" + digest(len(rows))) if dblocks else None                    # evidence the policy is better
    out["p_value_worse"] = sign_flip_p([-m for m in means], "sw:" + digest(len(rows))) if dblocks else None  # evidence the policy is worse
    called = [r for r in rows if r["action"] in ("long", "short")]
    out["policy_calls"] = len(called)
    out["directional_accuracy"] = mean(1.0 if (r["action"] == "long") == bool(r["y"]) else 0.0 for r in called) if called else None
    return out


def coverage(rows, incumbent_key="idec"):
    inc = sum(1 for r in rows if r.get(incumbent_key) in ("long", "short"))
    pol = sum(1 for r in rows if r["action"] in ("long", "short"))
    return dict(policy_calls=pol, incumbent_calls=inc, ratio=(pol / inc) if inc else None)


def window_of(rows, proto):
    """First complete block after the policy's first registration, for exactly `min_blocks` consecutive blocks (fixed in advance)."""
    r = proto["review"]
    if not rows:
        return None
    first = min(x["slot"] for x in rows)
    b0 = first // r["block_slots"] + 1
    return b0, b0 + r["min_blocks"]


def review(db, now, proto, policy_id, family_size):
    """Returns dict(verdict, final, summary, ...). `final` means a fixed prospective window completed and the result is recorded."""
    r = proto["review"]
    rows = paired_rows(db, policy_id)
    win = window_of(rows, proto)
    base = dict(policy_id=policy_id, family_size=family_size)
    if not rows:
        return dict(base, verdict=C.V_INSUFFICIENT, final=False, summary=dict(n=0), reason="no settled shadow decisions yet")
    b0, b1 = win
    inside = [x for x in rows if b0 <= x["slot"] // r["block_slots"] < b1]
    counts = {}
    for x in inside:
        counts[x["slot"] // r["block_slots"]] = counts.get(x["slot"] // r["block_slots"], 0) + 1
    complete = len(counts) == r["min_blocks"] and all(c >= r["min_labels_per_block"] for c in counts.values()) and \
        max(x["slot"] for x in rows) >= b1 * r["block_slots"] + 4
    scope = inside if complete else rows
    scope_slots = {x["slot"] for x in scope}
    inc = [x for x in rows if x["slot"] in scope_slots]
    summary = compare(inc, "ip", proto)
    summary["blocks_complete"] = sum(1 for c in counts.values() if c >= r["min_labels_per_block"])
    summary["blocks_required"] = r["min_blocks"]
    summary["window"] = dict(first_block=b0, end_block=b1, block_slots=r["block_slots"])
    cov = coverage(inc)
    summary["coverage"] = cov
    eq_rows, _ = other_rows(db, policy_id, "equal_family@1")
    summary["vs_equal_family"] = compare([x for x in eq_rows if x["slot"] in scope_slots], "cp", proto) if eq_rows else dict(n=0, status="INSUFFICIENT_EVIDENCE")
    summary["financial"] = dict(status="SUPPLEMENTARY", detail="Net paper performance is reported separately (netpaper.json) using Central's own execution mechanics; it never changes this verdict.")
    if not complete:
        return dict(base, verdict=C.V_SHADOW, final=False, summary=summary,
                    reason=f"fixed window incomplete: {summary['blocks_complete']} of {r['min_blocks']} blocks; interim figures are not a verdict")
    alpha = r["alpha"] / max(1, family_size)
    gain, ci, p = summary["gain"], summary["ci"], summary["p_value"]
    p_worse = summary["p_value_worse"]
    protected = []
    if cov["ratio"] is not None and cov["ratio"] < r["min_coverage_vs_incumbent"]:
        protected.append(f"coverage ratio {cov['ratio']:.2f} below {r['min_coverage_vs_incumbent']}")
    if summary["logloss_gain"] is not None and summary["logloss_gain"] < -r["max_logloss_worsening"]:
        protected.append(f"log loss worsened by {-summary['logloss_gain']:.4f}")
    if summary["ece_policy"] is not None and summary["ece_comparator"] is not None and summary["ece_policy"] - summary["ece_comparator"] > r["max_ece_worsening"]:
        protected.append("calibration worsened beyond the protocol limit")
    eqg = summary["vs_equal_family"].get("gain") if isinstance(summary["vs_equal_family"], dict) else None
    summary["protected_failures"] = protected
    summary["alpha_adjusted"] = alpha
    if ci is None or gain is None:
        return dict(base, verdict=C.V_INCONCLUSIVE, final=True, summary=summary, reason="gain could not be estimated with an interval")
    if gain <= -r["margin"] and ci[1] < 0 and p_worse < alpha:
        return dict(base, verdict=C.V_DEGRADED, final=True, summary=summary, reason="significantly worse than the incumbent")
    if gain >= r["margin"] and ci[0] > 0 and p < alpha:
        if protected:
            return dict(base, verdict=C.V_REJECTED, final=True, summary=summary, reason="improved Brier score but failed protected metrics: " + "; ".join(protected))
        if eqg is not None and eqg <= 0:
            return dict(base, verdict=C.V_REJECTED, final=True, summary=summary, reason="did not beat the equal-family benchmark")
        return dict(base, verdict=C.V_ACCEPTED, final=True, summary=summary, reason="statistically supported improvement over the incumbent with protected metrics intact")
    return dict(base, verdict=C.V_NONE, final=True, summary=summary, reason="no measurable improvement under the frozen criteria")
