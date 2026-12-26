"""Deterministic drawdown protection. The state is a pure function of the equity history, so every state change can be explained and reproduced.

NORMAL -> CAUTION -> REDUCED_RISK -> DEFENSIVE -> CAPITAL_PRESERVATION on deeper drawdown (peak-to-current as a fraction of the equity peak);
recovery is gradual: after a deep state the account passes through RECOVERY (reduced exposure) and needs `recovery_min_opportunities` settled
opportunities with drawdown back under the CAUTION level before NORMAL. Every state only ever REDUCES exposure (multipliers <= 1, lower leverage
ceilings). There is no martingale, no averaging down and no limit expansion to chase a target."""
ORDER = ("NORMAL", "CAUTION", "REDUCED_RISK", "DEFENSIVE", "CAPITAL_PRESERVATION")
DEEP = ("DEFENSIVE", "CAPITAL_PRESERVATION")


def level_for(drawdown, enter):
    state = "NORMAL"
    for s in ORDER[1:]:
        if drawdown >= enter[s]:
            state = s
    return state


def next_state(prev, drawdown, settled_since_recovery, proto):
    """Return (state, reason). `prev` is the previous state (None at the start); `settled_since_recovery` counts opportunities settled while in RECOVERY."""
    d = proto["drawdown"]
    enter = d["enter"]
    exit_f = d["exit_fraction_of_entry"]
    target = level_for(drawdown, enter)
    prev = prev or "NORMAL"
    if prev == "RECOVERY":
        if target != "NORMAL" and ORDER.index(target) >= 1 and drawdown >= enter["CAUTION"]:
            return target, f"drawdown {drawdown:.2%} re-entered {target}"
        if settled_since_recovery >= d["recovery_min_opportunities"] and drawdown < enter["CAUTION"]:
            return "NORMAL", f"{settled_since_recovery} opportunities settled with drawdown {drawdown:.2%} below the caution level"
        return "RECOVERY", f"{settled_since_recovery}/{d['recovery_min_opportunities']} opportunities settled while recovering; drawdown {drawdown:.2%}"
    if target != "NORMAL" and ORDER.index(target) > ORDER.index(prev):
        return target, f"drawdown {drawdown:.2%} reached the {target} level ({enter[target]:.1%})"
    if prev == "NORMAL":
        return "NORMAL", "no restriction"
    # de-escalate only after drawdown has fallen well below the level that was entered (hysteresis)
    if drawdown < enter[prev] * exit_f:
        if prev in DEEP:
            return "RECOVERY", f"drawdown {drawdown:.2%} fell under {exit_f:.0%} of the {prev} level"
        lower = ORDER[ORDER.index(prev) - 1]
        return lower, f"drawdown {drawdown:.2%} fell under {exit_f:.0%} of the {prev} level"
    return prev, f"drawdown {drawdown:.2%} still above the exit level for {prev}"


def replay(equity_series, proto):
    """Replay a chronological list of (t_ms, equity) and return [(t_ms, state, drawdown, reason)] plus the final peak. Used by reports and tests."""
    peak = None
    state, recovering = None, 0
    out = []
    for t, eq in equity_series:
        peak = eq if peak is None else max(peak, eq)
        dd = 0.0 if not peak else max(0.0, (peak - eq) / peak)
        if state == "RECOVERY":
            recovering += 1
        state, reason = next_state(state, dd, recovering, proto)
        if state != "RECOVERY":
            recovering = 0
        out.append((t, state, dd, reason))
    return out, peak
