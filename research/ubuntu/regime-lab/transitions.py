"""Transition intelligence over a confirmed regime series (pure functions; no I/O, no clock).

A forecast issued at bar i uses only episodes that were already COMPLETE and confirmed by bar i. Confirmation timestamps are never moved earlier:
a transition carries both the bar where the raw label first changed and the later bar where it was confirmed, so detection delay is measurable."""
import math
from collections import defaultdict

from stats import mean

UNKNOWN = "unknown"


def episodes(rows, unknown=UNKNOWN):
    """Maximal runs of one confirmed regime. rows: classification dicts of ONE asset/algorithm sorted by open_ms."""
    out, cur = [], None
    for i, r in enumerate(rows):
        reg = r["confirmed_regime"]
        if cur and cur["regime"] == reg and r["open_ms"] - rows[i - 1]["open_ms"] == 14_400_000:
            cur["end_i"], cur["end_open_ms"], cur["bars"] = i, r["open_ms"], cur["bars"] + 1
        else:
            if cur:
                out.append(cur)
            cur = dict(regime=reg, start_i=i, end_i=i, start_open_ms=r["open_ms"], end_open_ms=r["open_ms"], bars=1)
    if cur:
        out.append(cur)
    for k, e in enumerate(out):
        e["complete"] = k < len(out) - 1
        e["known_at_i"] = out[k + 1]["start_i"] if k < len(out) - 1 else None   # the episode is known to have ended when the next regime is confirmed
    return out


def _kinds(frm, to, rows, i, shock_lookback=3):
    kinds = []
    sec = rows[i].get("secondary") or {}
    if UNKNOWN in (frm, to):
        return ["data_gap" if to == UNKNOWN else "recovery_from_data_gap"]
    fd, fv = frm.split("_")
    td, tv = to.split("_")
    if fd == "sideways" and td in ("bullish", "bearish"):
        kinds.append("emerging_trend")
        if any((rows[j].get("secondary") or {}).get("breakout") for j in range(max(0, i - 2), i + 1)):
            kinds.append("breakout_formation")
    if fd in ("bullish", "bearish") and td == "sideways":
        kinds.append("trend_weakening")
        if sec.get("consolidation"):
            kinds.append("return_to_consolidation")
    if {fd, td} == {"bullish", "bearish"}:
        kinds.append("trend_reversal")
    order = {"low": 0, "normal": 1, "high": 2}
    if order[tv] > order[fv]:
        kinds.append("volatility_expansion")
    if order[tv] < order[fv]:
        kinds.append("volatility_contraction")
    if any((rows[j].get("secondary") or {}).get("abnormal_move") for j in range(max(0, i - shock_lookback + 1), i + 1)):
        kinds.append("sudden_market_shock")
    return kinds or ["regime_change"]


def transitions(rows, false_within):
    """Confirmed regime changes. Each: from/to, kinds, raw_first index (where the raw label first changed), delay in bars, reverted flag (None until resolved)."""
    out = []
    for i in range(1, len(rows)):
        frm, to = rows[i - 1]["confirmed_regime"], rows[i]["confirmed_regime"]
        if frm == to:
            continue
        j = i
        while j > 0 and rows[j - 1]["raw_regime"] == to and rows[j - 1]["open_ms"] == rows[j]["open_ms"] - 14_400_000:
            j -= 1
        reverted = None
        horizon = [rows[k] for k in range(i + 1, min(len(rows), i + 1 + false_within))]
        if any(r["confirmed_regime"] == frm for r in horizon):
            reverted = 1
        elif len(horizon) >= false_within:
            reverted = 0
        resolved_open = None
        if reverted == 1:
            resolved_open = next(r["open_ms"] for r in horizon if r["confirmed_regime"] == frm)
        elif reverted == 0:
            resolved_open = horizon[-1]["open_ms"]
        out.append(dict(i=i, confirmed_open_ms=rows[i]["open_ms"], from_regime=frm, to_regime=to, kinds=_kinds(frm, to, rows, i),
                        raw_first_open_ms=rows[j]["open_ms"], delay_bars=i - j, available_ms=rows[i]["classification_available_ms"],
                        reverted=reverted, resolved_open_ms=resolved_open))
    return out


def duration_stats(eps, asset_regimes=None):
    """Per regime: completed-episode duration distribution. Unknown is excluded."""
    by = defaultdict(list)
    for e in eps:
        if e["complete"] and e["regime"] != UNKNOWN:
            by[e["regime"]].append(e["bars"])
    out = {}
    for reg, d in by.items():
        d = sorted(d)
        n = len(d)
        q = lambda p: d[min(n - 1, int(p * (n - 1) + 0.5))]
        out[reg] = dict(n=n, mean=mean(d), median=q(0.5), p25=q(0.25), p75=q(0.75), p90=q(0.9), max=d[-1], min=d[0])
    return out


def transition_matrix(trs):
    """Counts and probabilities of the next confirmed regime, conditional on leaving a regime (data gaps excluded)."""
    counts = defaultdict(lambda: defaultdict(int))
    for t in trs:
        if UNKNOWN in (t["from_regime"], t["to_regime"]):
            continue
        counts[t["from_regime"]][t["to_regime"]] += 1
    out = {}
    for f, row in counts.items():
        tot = sum(row.values())
        out[f] = dict(n=tot, next={k: dict(count=v, probability=v / tot) for k, v in sorted(row.items())})
    return out


def hazard(durations_by_regime, regime, age, horizon, params):
    """P(the confirmed regime changes within `horizon` more bars | it has lasted `age` bars), from episodes completed before now.
    Empirical conditional frequency, shrunk toward the pooled hazard of all regimes with strength prior_strength; falls back to a constant-hazard
    estimate with insufficient episodes; returns (p, method, n) or None when nothing is estimable."""
    m = params["prior_strength"]
    pooled = [d for ds in durations_by_regime.values() for d in ds]
    if len(pooled) < params["min_durations_for_hazard"]:
        if len(pooled) < 5:
            return None
        md = sum(pooled) / len(pooled)
        return 1 - (1 - 1 / md) ** horizon, "constant_hazard_pooled", len(pooled)
    def cond(ds):
        risk = [d for d in ds if d > age]
        if not risk:
            return None, 0
        return sum(1 for d in risk if d <= age + horizon) / len(risk), len(risk)
    p_pool, n_pool = cond(pooled)
    own = durations_by_regime.get(regime, [])
    p_own, n_own = cond(own)
    if p_pool is None:
        p_pool = 1.0 if age >= max(pooled) else 0.5
        method = "age_beyond_all_episodes"
    if p_own is None:
        return min(1.0, max(0.0, p_pool)), "pooled_hazard", n_pool
    p = (n_own * p_own + m * p_pool) / (n_own + m)
    return min(1.0, max(0.0, p)), "shrunk_regime_hazard", n_own


def issue_forecasts(rows, eps, horizons, params, start_i=0):
    """For every bar with a known confirmed regime: forecasts per horizon using episodes known (ended and confirmed) by that bar. Returns dict keyed (i, horizon)."""
    out = {}
    done = []                               # episodes already complete and known at the moment of bar i, in order
    ptr = 0
    known = sorted((e for e in eps if e["complete"] and e["regime"] != UNKNOWN), key=lambda e: e["known_at_i"])
    by = defaultdict(list)
    for i, r in enumerate(rows):
        while ptr < len(known) and known[ptr]["known_at_i"] <= i:
            by[known[ptr]["regime"]].append(known[ptr]["bars"])
            ptr += 1
        reg = r["confirmed_regime"]
        age = r.get("bars_in_confirmed_regime")
        if i < start_i or reg == UNKNOWN or not age:
            continue
        for h in horizons:
            res = hazard(by, reg, age, h, params)
            if res:
                out[(i, h)] = dict(p=res[0], method=res[1], n=res[2], regime=reg)
    return out


def resolve_forecast(rows, i, h):
    """Outcome of a forecast issued at row i: 1 if the confirmed regime differs at any of the next h bars, 0 if it held, None while unresolved."""
    if i + h >= len(rows):
        return None
    cur = rows[i]["confirmed_regime"]
    for k in range(1, h + 1):
        if rows[i + k]["open_ms"] != rows[i]["open_ms"] + k * 14_400_000:
            return 1                         # a missing bar ends the regime (it becomes explicit unknown)
        if rows[i + k]["confirmed_regime"] != cur:
            return 1
    return 0


def calibration(pairs, bins=5):
    """pairs: [(p, y)] -> Brier, log loss, Brier skill against the constant base rate of the SAME pairs' causal prefix, reliability table."""
    if not pairs:
        return None
    n = len(pairs)
    brier = sum((p - y) ** 2 for p, y in pairs) / n
    ll = sum(-(y * math.log(min(1 - 1e-9, max(1e-9, p))) + (1 - y) * math.log(min(1 - 1e-9, max(1e-9, 1 - p)))) for p, y in pairs) / n
    base, ref, seen_y = 0.5, 0.0, 0
    for k, (p, y) in enumerate(pairs):
        b = (seen_y + 0.5) / (k + 1.0) if k else 0.5           # causal base rate: only earlier outcomes
        ref += (b - y) ** 2
        seen_y += y
    ref /= n
    table = []
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        sel = [(p, y) for p, y in pairs if lo <= p < hi or (b == bins - 1 and p == 1.0)]
        if sel:
            table.append(dict(bin=[lo, hi], n=len(sel), mean_forecast=mean(p for p, _ in sel), observed=mean(y for _, y in sel)))
    return dict(n=n, brier=brier, log_loss=ll, brier_reference=ref, brier_skill=(1 - brier / ref) if ref > 0 else None, reliability=table)
