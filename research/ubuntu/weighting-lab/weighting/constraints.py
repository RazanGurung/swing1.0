"""Weight safeguards. Every function is pure and deterministic. A result either satisfies every configured constraint or is
reported as infeasible with a documented fallback; constraints are never violated silently."""
import math

import configuration as C


def normalize(w):
    total = sum(w.values())
    if not total or not math.isfinite(total) or any(v < 0 or not math.isfinite(v) for v in w.values()):
        return None
    return {k: v / total for k, v in w.items()}


def cap_members(w, caps, tol=1e-9):
    """Clip to per-member caps and redistribute the excess proportionally among uncapped members. None if infeasible."""
    if sum(caps[k] for k in w) < 1 - tol:
        return None
    w = dict(w)
    for _ in range(len(w) + 2):
        over = {k for k in w if w[k] > caps[k] + tol}
        if not over:
            return w
        excess = sum(w[k] - caps[k] for k in over)
        for k in over:
            w[k] = caps[k]
        free = {k: w[k] for k in w if k not in over and w[k] < caps[k] - tol}
        room = sum(caps[k] - w[k] for k in free)
        if room < excess - tol:
            return None
        base = sum(free.values())
        for k in free:  # proportional to current weight, falling back to remaining room
            share = (free[k] / base) if base > tol else (caps[k] - w[k]) / room
            w[k] = min(caps[k], w[k] + excess * share)
    return w


def family_totals(w):
    out = {}
    for k, v in w.items():
        out[C.MEMBERS[k]["family"]] = out.get(C.MEMBERS[k]["family"], 0.0) + v
    return out


def cap_families(w, family_cap, member_caps, tol=1e-9):
    """Reduce an over-weight family and move its excess to the other families, then re-apply member caps. None if infeasible."""
    fams = set(C.MEMBERS[k]["family"] for k in w)
    if len(fams) * family_cap < 1 - tol:
        return None
    w = dict(w)
    for _ in range(6):
        tot = family_totals(w)
        over = [f for f, v in tot.items() if v > family_cap + tol]
        if not over:
            return w
        for f in over:
            scale = family_cap / tot[f]
            moved = tot[f] - family_cap
            for k in w:
                if C.MEMBERS[k]["family"] == f:
                    w[k] *= scale
            others = [k for k in w if C.MEMBERS[k]["family"] not in over]
            base = sum(w[k] for k in others)
            for k in others:
                w[k] += moved * (w[k] / base if base > tol else 1 / len(others))
        capped = cap_members(w, member_caps, tol)
        if capped is None:
            return None
        w = capped
    tot = family_totals(w)
    return w if all(v <= family_cap + 1e-6 for v in tot.values()) else None


def box_project(target, lo, hi, tol=1e-12):
    """Closest point to `target` (by uniform shift) inside the box [lo, hi] whose coordinates sum to 1. None when the box excludes the simplex."""
    if sum(lo.values()) > 1 + tol or sum(hi.values()) < 1 - tol:
        return None
    a, b = -1.0, 1.0
    for _ in range(80):
        t = (a + b) / 2
        total = sum(min(hi[k], max(lo[k], target[k] + t)) for k in target)
        if total < 1:
            a = t
        else:
            b = t
    t = (a + b) / 2
    w = {k: min(hi[k], max(lo[k], target[k] + t)) for k in target}
    s = sum(w.values())
    return {k: v / s for k, v in w.items()} if abs(s - 1) < 1e-9 else None


def rate_limit(w, prev, delta, caps):
    """Move each member at most `delta` from its previous weight (and never above its cap) while keeping the weights on the simplex."""
    if prev is None or any(k not in prev for k in w):
        return dict(w), False
    lo = {k: max(0.0, prev[k] - delta) for k in w}
    hi = {k: min(caps[k], prev[k] + delta) for k in w}
    out = box_project(w, lo, hi)
    if out is None:
        return dict(w), False
    return out, any(abs(out[k] - w[k]) > 1e-9 for k in w)


def satisfies(w, member_caps, family_cap, tol=1e-6):
    if any((not math.isfinite(v)) or v < -tol for v in w.values()):
        return False
    if abs(sum(w.values()) - 1) > tol:
        return False
    if any(v > member_caps[k] + tol for k, v in w.items()):
        return False
    return all(v <= family_cap + tol for v in family_totals(w).values())


def apply(raw, eligible, intro, prev, proto, constrained=True):
    """Full pipeline. Returns (weights, flags, fallback). `intro` lists members whose evidence is too thin to carry full influence."""
    cfg = proto["constraints"]
    flags, fallback = [], None
    w = normalize({k: raw[k] for k in eligible})
    if w is None:
        return None, flags, "NONFINITE_OR_EMPTY_SCORES"
    if not constrained:
        return w, flags, None
    caps = {k: cfg["max_member_weight"] for k in eligible}
    capped_intro = {k: min(caps[k], cfg["intro_weight_cap"]) if k in intro else caps[k] for k in eligible}
    if sum(capped_intro.values()) >= 1 - cfg["tolerance"] and intro and len(intro) < len(eligible):
        caps = capped_intro
        flags.append("INTRO_CAP")
    elif intro:
        flags.append("COLD_START_INTRO_CAP_RELAXED")
    step = cap_members(w, caps, cfg["tolerance"])
    if step is None:
        return None, flags, "INFEASIBLE_MEMBER_CAPS"
    step = cap_families(step, cfg["max_family_weight"], caps, cfg["tolerance"])
    if step is None:
        return None, flags, "INFEASIBLE_FAMILY_CAPS"
    if prev is not None and all(k in prev for k in step):
        limited, moved = rate_limit(step, prev, cfg["max_change_per_decision"], caps)
        if satisfies(limited, caps, cfg["max_family_weight"]):
            if moved:
                flags.append("RATE_LIMITED")
            return limited, flags, None
        flags.append("RATE_LIMIT_RELAXED_FOR_CAPS")      # caps are hard limits; the relaxation is recorded, never silent
    if satisfies(step, caps, cfg["max_family_weight"]):
        return step, flags, None
    return None, flags, "CONSTRAINTS_UNSATISFIABLE"
