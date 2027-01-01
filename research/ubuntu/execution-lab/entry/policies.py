"""Entry policies: given Central's opportunity, decide WHEN (or whether) to enter. Pure and causal.

A policy is registered with its parameters before the outcome exists. Waiting policies are resolved by scanning observed marks forward from Central's entry
time and stopping at the first trigger, so a delayed entry can never benefit from information after its own trigger. Every waiting policy expires; none
waits indefinitely, none chooses a historical low/high, and none averages down. Signal-triggered entries execute one latency interval after the signal."""
from dataclasses import dataclass

NOT_YET, PLANNED, EXPIRED, SKIPPED = "WAITING", "PLANNED", "EXPIRED", "SKIPPED"
BPS = 1e-4


@dataclass(frozen=True)
class Plan:
    status: str
    tranches: tuple = ()
    reason: str = ""
    expires_ms: int = None
    quality: str = "UNCERTAIN"


def _marks(market, opp, t0, t1):
    return market.marks(opp["asset"], t0, t1)


def classify_entry(side, ref_px, now_px, spread_bps=None, capacity_ok=True, late_bps=60.0):
    """Entry quality at the moment of entry, from information known then: moved-with-trade distance since Central's reference, spread and capacity."""
    if not capacity_ok:
        return "LOW_LIQUIDITY"
    if spread_bps is not None and spread_bps > 10:
        return "EXCESSIVE_SPREAD"
    move = side * (now_px / ref_px - 1.0) / BPS
    if move > late_bps:
        return "LATE_ENTRY"
    if move > 15:
        return "EXPENSIVE_ENTRY"
    if move < -5:
        return "FAVOURABLE_ENTRY"
    return "ACCEPTABLE_ENTRY"


class Entry:
    action = "ENTER_NOW"
    kind = "immediate"

    def __init__(self, proto, **params):
        self.lib, self.params, self.latency = proto["entry_library"], params, proto["execution"]["latency_ms"]

    def describe(self):
        return dict(kind=self.kind, action=self.action, **self.params)

    def reference(self, market, opp):
        m = market.mark_at(opp["asset"], opp["entry_at_ms"])
        return m[1] if m else opp["entry_px"]

    def resolve(self, opp, market, now_ms):
        raise NotImplementedError

    def _planned(self, opp, t, fraction=1.0, quality="ACCEPTABLE_ENTRY", reason=""):
        return Plan(PLANNED, ({"t_ms": int(t), "fraction": fraction},), reason, quality=quality)


class Immediate(Entry):
    def resolve(self, opp, market, now_ms):
        return self._planned(opp, opp["entry_at_ms"], reason="enter at Central's own entry time")


class Delay(Entry):
    kind = "delay"
    action = "ENTER_NOW"          # the action is a fixed, pre-registered delay with the original exit deadline

    def __init__(self, proto, delay_ms):
        super().__init__(proto, delay_ms=delay_ms)
        self.delay = delay_ms

    def resolve(self, opp, market, now_ms):
        t = opp["entry_at_ms"] + self.delay
        if t >= opp["horizon_ms"] - 3_600_000:
            return Plan(EXPIRED, (), "delayed entry would leave less than one hour of the original horizon", expires_ms=t)
        return self._planned(opp, t, reason=f"fixed {self.delay // 60000} min delay, original exit deadline kept")


class SignalEntry(Entry):
    """Scans marks after Central's entry time for the first causal trigger within a window; expires otherwise."""
    window_key = "confirm_window_ms"

    def window(self):
        return self.lib[self.window_key]

    def trigger(self, ctx):
        raise NotImplementedError

    def prepare(self, opp, market, ref):
        return {}

    def resolve(self, opp, market, now_ms):
        t0 = opp["entry_at_ms"]
        end = min(t0 + self.window(), opp["horizon_ms"] - 3_600_000)
        ref = self.reference(market, opp)
        state = self.prepare(opp, market, ref)
        prev = None
        for t, mark, _ in _marks(market, opp, t0, min(end, now_ms)):
            ctx = dict(t=t, mark=mark, ref=ref, side=opp["side"], prev=prev, state=state, move_bps=opp["side"] * (mark / ref - 1.0) / BPS, market=market, opp=opp)
            prev = mark
            if self.trigger(ctx):
                return self._planned(opp, t + self.latency, quality=classify_entry(opp["side"], ref, mark, late_bps=self.lib["late_entry_max_move_bps"]),
                                     reason=f"{self.kind} signal at {t}")
        if now_ms < end:
            return Plan(NOT_YET, (), "waiting for the signal", expires_ms=end)
        return Plan(EXPIRED, (), f"{self.kind} signal did not occur before expiry; no chase", expires_ms=end)


class Confirmation(SignalEntry):
    kind, action, window_key = "confirm", "WAIT_FOR_CONFIRMATION", "confirm_window_ms"

    def trigger(self, c):
        return c["move_bps"] >= self.lib["confirm_bps"]


class Pullback(SignalEntry):
    kind, action, window_key = "pullback", "WAIT_FOR_PULLBACK", "pullback_window_ms"

    def trigger(self, c):
        return c["move_bps"] <= -self.lib["pullback_bps"]


class Breakout(SignalEntry):
    kind, action, window_key = "breakout", "WAIT_FOR_BREAKOUT", "breakout_window_ms"

    def prepare(self, opp, market, ref):
        rows = market.marks(opp["asset"], opp["entry_at_ms"] - self.lib["breakout_lookback_ms"], opp["entry_at_ms"])       # known at the decision
        px = [m for _, m, _ in rows] or [ref]
        return dict(level=max(px) if opp["side"] == 1 else min(px))

    def trigger(self, c):
        lv = c["state"]["level"]
        return c["mark"] > lv if c["side"] == 1 else c["mark"] < lv


class Retest(SignalEntry):
    """Breakout first, then a return to within retest_bps of the broken level; enters on the retest, never chases the breakout."""
    kind, action, window_key = "retest", "WAIT_FOR_RETEST", "breakout_window_ms"

    def prepare(self, opp, market, ref):
        d = Breakout.prepare(self, opp, market, ref)
        d["broken"] = False
        return d

    def trigger(self, c):
        s, lv = c["state"], c["state"]["level"]
        if not s["broken"]:
            s["broken"] = c["mark"] > lv if c["side"] == 1 else c["mark"] < lv
            return False
        dist = c["side"] * (c["mark"] / lv - 1.0) / BPS
        return 0 <= dist <= self.lib["retest_bps"]


class VolStabilization(SignalEntry):
    kind, action, window_key = "stabilize", "WAIT_FOR_VOLATILITY_STABILIZATION", "stabilize_window_ms"

    def prepare(self, opp, market, ref):
        return dict(buf=[(t, m) for t, m, _ in market.marks(opp["asset"], opp["entry_at_ms"] - self.lib["stabilize_lookback_ms"], opp["entry_at_ms"])])

    def trigger(self, c):
        buf = c["state"]["buf"]
        buf.append((c["t"], c["mark"]))
        lo = c["t"] - self.lib["stabilize_lookback_ms"]
        while buf and buf[0][0] < lo:
            buf.pop(0)
        px = [m for _, m in buf]
        return len(px) >= 10 and (max(px) - min(px)) / min(px) / BPS <= self.lib["stabilize_range_bps"]


class BetterLiquidity(SignalEntry):
    kind, action, window_key = "liquidity", "WAIT_FOR_BETTER_LIQUIDITY", "liquidity_window_ms"

    def trigger(self, c):
        if (c["t"] // 1000) % 60:
            return False                                  # test the book once a minute at most
        q = c["market"].quote(c["opp"]["asset"], c["t"])
        return bool(q) and (q["ask"] - q["bid"]) / q["bid"] / BPS <= self.lib["liquidity_spread_bps"]


class Reduced(Entry):
    kind, action = "reduced", "REDUCE_INITIAL_POSITION"

    def resolve(self, opp, market, now_ms):
        return self._planned(opp, opp["entry_at_ms"], fraction=self.lib["reduced_fraction"], reason="reduced initial position, no later additions")


class Staged(Entry):
    """A first stage at Central's entry and a second only if the trade is not losing at that time (no averaging down, no martingale)."""
    kind, action = "staged", "STAGED_ENTRY"

    def resolve(self, opp, market, now_ms):
        f1 = self.lib["staged_first_fraction"]
        t1 = opp["entry_at_ms"]
        t2 = t1 + self.lib["staged_second_delay_ms"]
        stages = [{"t_ms": t1, "fraction": f1}]
        if now_ms < t2:
            return Plan(NOT_YET if now_ms < t2 else PLANNED, tuple(stages), "second stage not yet due", expires_ms=t2)
        ref = self.reference(market, opp)
        m = market.mark_at(opp["asset"], t2)
        if m and opp["side"] * (m[1] / ref - 1.0) >= 0:
            stages.append({"t_ms": t2 + self.latency, "fraction": round(1.0 - f1, 10)})
            why = "second stage added because the trade was not losing"
        else:
            why = "second stage cancelled: the trade was losing (no averaging down)"
        return Plan(PLANNED, tuple(stages), why, expires_ms=t2)


class Skip(Entry):
    kind, action = "skip", "SKIP_TRADE"

    def resolve(self, opp, market, now_ms):
        return Plan(SKIPPED, (), "policy abstains", quality="UNCERTAIN")


def make(cfg, proto):
    k = cfg["kind"]
    lib = proto["entry_library"]
    if k == "immediate":
        return Immediate(proto)
    if k == "delay":
        if cfg["delay_ms"] not in lib["delays_ms"]:
            raise ValueError("delay is not in the approved library")
        return Delay(proto, cfg["delay_ms"])
    table = dict(confirm=Confirmation, pullback=Pullback, breakout=Breakout, retest=Retest, stabilize=VolStabilization, liquidity=BetterLiquidity,
                 reduced=Reduced, staged=Staged, skip=Skip)
    if k not in table:
        raise ValueError(f"unknown entry kind {k!r}")
    return table[k](proto)
