"""Exit rules (policies A-N). Each rule is a small, interpretable, deterministic object created fresh per position; it sees only `Ctx` (observations up
to `ctx.now`) and the optional causal `ctx.extras` supplied by the engine (volatility measured BEFORE entry, pre-entry swing levels, forecasts and regime
labels that were already published). Rules that need an optional input and do not receive it are DORMANT: they never fire and say so.

Safety properties (tested): a stop never widens; trailing protection only ratchets toward profit; no rule adds exposure; both-sides-in-one-gap events
are exited conservatively on the stop side and flagged ambiguous."""
from simulation.rules import Exit, Reduce

BPS = 1e-4
FEE_RT = 2 * 0.0005                      # round-trip fee fraction of notional (Central's own rate), used only for the risk-stop estimate


class Rule:
    kind = "base"
    dormant_reason = None

    def __init__(self, proto, **params):
        self.lib, self.params = proto["exit_library"], params
        self.dormant = False

    def describe(self):
        return dict(kind=self.kind, **self.params)

    def stop_level_pct(self):
        """Current protective stop relative to entry (negative = below a long's entry); None when the rule has no stop. For the dashboard."""
        return None

    def decide(self, ctx):
        return None

    @staticmethod
    def _both_in_gap(ctx, stop_pct, take_pct, side):
        """True when an unobserved gap lies between a mark on one side and a mark on the other so that both levels may have been touched."""
        if ctx.gap_ms <= 35_000 or ctx.prev_mark is None:
            return False
        a = ctx.side * (ctx.prev_mark / ctx.avg_entry - 1.0)
        b = ctx.pnl_pct
        lo, hi = min(a, b), max(a, b)
        return lo <= -stop_pct and hi >= take_pct


class CentralExit(Rule):
    """Policy A: Central's own rule: hold to the forecast horizon; exit early only if the estimated net loss reaches the trade's risk budget."""
    kind = "central"

    def decide(self, ctx):
        if ctx.risk_budget_usd:
            est_net = ctx.pnl_pct * ctx.notional_usd - FEE_RT * ctx.notional_usd
            if est_net <= -ctx.risk_budget_usd:
                return Exit("risk stop")
        return None


class FixedHold(Rule):
    kind = "fixed_hold"

    def __init__(self, proto, hold_ms):
        super().__init__(proto, hold_ms=hold_ms)
        self.hold = hold_ms

    def decide(self, ctx):
        return Exit(f"fixed hold {self.hold // 60000} min") if ctx.elapsed_ms >= self.hold else None


class StopTake(Rule):
    """Policies C/D/E/F: fixed or volatility-scaled stop and/or profit target. Distances are fixed at entry; the stop never moves."""
    kind = "stop_take"

    def __init__(self, proto, stop_bps=None, take_bps=None, vol_k_stop=None, vol_k_take=None):
        super().__init__(proto, stop_bps=stop_bps, take_bps=take_bps, vol_k_stop=vol_k_stop, vol_k_take=vol_k_take)
        self.stop_bps, self.take_bps, self.ks, self.kt = stop_bps, take_bps, vol_k_stop, vol_k_take
        self.stop = self.take = None

    def _levels(self, ctx):
        if self.stop is not None or self.take is not None:
            return
        vol = ctx.extras.get("vol_1h_pct")
        floor = self.lib["vol_floor_bps"] * BPS          # a volatility-scaled distance may never be tighter than the cost of the trade itself
        if self.ks is not None:
            self.stop = None if vol is None else max(self.ks * vol, floor)
        elif self.stop_bps is not None:
            self.stop = self.stop_bps * BPS
        if self.kt is not None:
            self.take = None if vol is None else max(self.kt * vol, floor)
        elif self.take_bps is not None:
            self.take = self.take_bps * BPS
        if (self.ks is not None or self.kt is not None) and vol is None:
            self.dormant, self.dormant_reason = True, "no pre-entry volatility measurement"
            self.stop = self.take = 0.0   # sentinel: dormant

    def stop_level_pct(self):
        return None if not self.stop else -self.stop

    def decide(self, ctx):
        self._levels(ctx)
        if self.dormant:
            return None
        stop, take = self.stop, self.take
        if stop and take and self._both_in_gap(ctx, stop, take, ctx.side):
            return Exit("stop (ambiguous order with target)", ambiguous=True)
        if stop and ctx.pnl_pct <= -stop:
            return Exit("stop-loss", ambiguous=ctx.gap_ms > 35_000)
        if take and ctx.pnl_pct >= take:
            return Exit("take-profit")
        return None


class Trailing(Rule):
    """Policy G: the stop starts `trail` below entry and only ratchets toward profit."""
    kind = "trailing"

    def __init__(self, proto, trail_bps):
        super().__init__(proto, trail_bps=trail_bps)
        self.trail = trail_bps * BPS
        self.level = -self.trail

    def stop_level_pct(self):
        return self.level

    def decide(self, ctx):
        self.level = max(self.level, ctx.mfe_pct - self.trail)        # never lowered
        return Exit("trailing stop", ambiguous=ctx.gap_ms > 35_000) if ctx.pnl_pct <= self.level else None


class Structure(Rule):
    """Policy H: exit when price breaks the pre-entry swing level against the trade and stays beyond it for two consecutive marks (a confirmed break)."""
    kind = "structure"

    def __init__(self, proto):
        super().__init__(proto)
        self.count = 0

    def decide(self, ctx):
        lvl = ctx.extras.get("swing_low" if ctx.side == 1 else "swing_high")
        if lvl is None:
            self.dormant, self.dormant_reason = True, "no pre-entry swing level"
            return None
        broken = ctx.mark < lvl if ctx.side == 1 else ctx.mark > lvl
        self.count = self.count + 1 if broken else 0
        return Exit("confirmed structure break") if self.count >= 2 else None


class Prediction(Rule):
    """Policy I: exit when a LATER Central forecast (published after entry) invalidates the original thesis. Dormant without later forecasts."""
    kind = "prediction"

    def decide(self, ctx):
        from attribution.thesis import status
        ups = [u for u in ctx.extras.get("later_predictions", []) if u["available_ms"] <= ctx.now]
        if not ctx.extras.get("original_p"):
            self.dormant, self.dormant_reason = True, "no original probability"
            return None
        if not ctx.extras.get("later_predictions"):
            self.dormant, self.dormant_reason = True, "no later forecast available"
            return None
        return Exit("thesis invalidated by a later forecast") if status(ctx.side, ctx.extras["original_p"], ups, ctx.now, ctx.now + ctx.remaining_ms) == "THESIS_INVALIDATED" else None


class RegimeTransition(Rule):
    """Policy J: exit when an already-published regime label for the asset changes from the entry label. Dormant without Market Regime Intelligence."""
    kind = "regime"

    def decide(self, ctx):
        labs = ctx.extras.get("regimes")
        if not labs:
            self.dormant, self.dormant_reason = True, "Market Regime Intelligence not available"
            return None
        known = [l for l in labs if l["available_ms"] <= ctx.now]
        entry = ctx.extras.get("entry_regime")
        if entry is None or not known:
            return None
        return Exit("regime transition") if known[-1]["regime"] != entry else None


class TimeDecay(Rule):
    """Policy K: after a share of the horizon has passed without progress, the remaining opportunity is treated as stale."""
    kind = "time_decay"

    def decide(self, ctx):
        total = ctx.elapsed_ms + ctx.remaining_ms
        if total > 0 and ctx.elapsed_ms / total >= self.lib["time_decay_after_fraction"] and ctx.pnl_pct < self.lib["time_decay_min_progress_bps"] * BPS:
            return Exit("time decay: no progress")
        return None


class PartialProfit(Rule):
    """Policy L: reduce once at a profit threshold, then protect the rest (optionally with a trailing stop). Never adds exposure."""
    kind = "partial"

    def __init__(self, proto, take_bps, fraction, then_trail_bps=None):
        super().__init__(proto, take_bps=take_bps, fraction=fraction, then_trail_bps=then_trail_bps)
        self.take, self.frac, self.trail = take_bps * BPS, fraction, (then_trail_bps * BPS if then_trail_bps else None)
        self.done = False
        self.level = None

    def stop_level_pct(self):
        return self.level

    def decide(self, ctx):
        if not self.done and ctx.pnl_pct >= self.take:
            self.done = True
            return Reduce(self.frac, "partial profit")
        if self.done and self.trail:
            self.level = max(self.level if self.level is not None else -1.0, ctx.mfe_pct - self.trail)
            if ctx.pnl_pct <= self.level:
                return Exit("trailing stop after partial profit")
        return None


class RiskBudget(Rule):
    """Policy M: exit when the loss reaches the position's own risk budget or the liquidation buffer is nearly consumed."""
    kind = "risk_budget"

    def decide(self, ctx):
        if ctx.risk_budget_usd and ctx.pnl_pct * ctx.notional_usd <= -ctx.risk_budget_usd:
            return Exit("risk budget reached")
        if ctx.liq_distance_pct < self.lib["risk_budget_liq_buffer"]:
            return Exit("liquidation buffer nearly consumed")
        return None


class Hybrid(Rule):
    """Policy N: an interpretable, bounded combination: risk budget + trailing stop + time decay. First condition met wins; none can widen another."""
    kind = "hybrid"

    def __init__(self, proto, trail_bps):
        super().__init__(proto, trail_bps=trail_bps)
        self.parts = [RiskBudget(proto), Trailing(proto, trail_bps), TimeDecay(proto)]

    def stop_level_pct(self):
        return self.parts[1].stop_level_pct()

    def decide(self, ctx):
        for p in self.parts:
            d = p.decide(ctx)
            if d:
                return d
        return None


def make(cfg, proto):
    k, lib = cfg["kind"], proto["exit_library"]
    if k == "central":
        return CentralExit(proto)
    if k == "fixed_hold":
        if cfg["hold_ms"] not in lib["fixed_hold_ms"]:
            raise ValueError("hold is not in the approved library")
        return FixedHold(proto, cfg["hold_ms"])
    if k == "stop_take":
        for key, allowed in (("stop_bps", lib["stop_bps"]), ("take_bps", lib["take_bps"])):
            if cfg.get(key) is not None and cfg[key] not in allowed:
                raise ValueError(f"{key} is not in the approved library")
        return StopTake(proto, cfg.get("stop_bps"), cfg.get("take_bps"), cfg.get("vol_k_stop"), cfg.get("vol_k_take"))
    if k == "trailing":
        if cfg["trail_bps"] not in lib["trail_bps"]:
            raise ValueError("trail is not in the approved library")
        return Trailing(proto, cfg["trail_bps"])
    if k == "partial":
        return PartialProfit(proto, lib["partial_take_bps"], lib["partial_fraction"], cfg.get("then_trail_bps"))
    if k == "hybrid":
        return Hybrid(proto, cfg["trail_bps"])
    table = dict(structure=Structure, prediction=Prediction, regime=RegimeTransition, time_decay=TimeDecay, risk_budget=RiskBudget)
    if k not in table:
        raise ValueError(f"unknown exit kind {k!r}")
    return table[k](proto)
