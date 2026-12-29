"""Point-in-time market context and position-specific counterfactuals for study opportunities, resolved from the EXISTING candle archive through replay-lab's source adapter.

The study files carry no market data on purpose. An opportunity is (asset, decision slot); its candles are found in the archive by slot and asset and are never copied: they are read into memory for the
run and dropped. Three rules:
  * a feature uses only candles that were closed AND available (close + protocol delay) before the decision time recorded for that slot;
  * a missing candle yields a missing feature, never an interpolated one;
  * a counterfactual position (other side, leverage, margin) is settled by replay-lab's own candle-bounded simulator from the real bars, so liquidation and fees change the result non-proportionally; a
    result is an INTERVAL (conservative, optimistic), funding and the adaptive exit are reported as not observed, and nothing is ever obtained by scaling a recorded P&L.
Order books, intrabar marks and historical funding are genuinely not available at this level and stay unavailable."""
import math

SLOT_MS = 14_400_000
DECISION_LEAD_MS = 600_000       # Fusion records its decision ten minutes before the slot's target time
ENTRY_OFFSET_SLOTS = 2           # the entry bar opens two slots after the decision slot (verified on all 66 audited trades)
HORIZONS = (1, 2, 3, 6, 12, 18, 24, 42)          # bars of 4h: 4h, 8h, 12h, 1d, 2d, 3d, 4d, 7d


class Market:
    """`source` is anything with rows(asset, interval, start_ms, end_ms) -> dicts with open_ms, close_ms, o, h, l, c (replaylab.sources.CandleSource, or a stand-in in tests)."""

    def __init__(self, source, kit=None, delay_ms=1_800_000, interval="4h"):
        self.src, self.kit, self.delay, self.interval = source, kit, delay_ms, interval
        self._bars = {}

    def load(self, asset, first_slot, last_slot, history_slots=max(HORIZONS) + 2, horizon_slots=ENTRY_OFFSET_SLOTS + 3):
        lo, hi = (first_slot - history_slots) * SLOT_MS, (last_slot + horizon_slots) * SLOT_MS
        self._bars[asset] = {r["open_ms"]: r for r in self.src.rows(asset, self.interval, lo, hi)}
        return len(self._bars[asset])

    def digest(self, asset):
        import hashlib
        import json
        h = hashlib.sha256()
        for k in sorted(self._bars[asset]):
            r = self._bars[asset][k]
            h.update(json.dumps([r["open_ms"], r["close_ms"], r["o"], r["h"], r["l"], r["c"]]).encode())
        return h.hexdigest()

    def available_before(self, asset, decided_ms, n):
        """The last n bars whose close plus delay precedes the decision, oldest first; fewer than n (a gap or too little history) returns None."""
        bars = self._bars.get(asset, {})
        last_open = ((decided_ms - self.delay) // SLOT_MS) * SLOT_MS - SLOT_MS         # open of the newest bar that is surely closed and available
        out = []
        for k in range(n, 0, -1):
            b = bars.get(last_open - (k - 1) * SLOT_MS)
            if b is None or b["close_ms"] + 1 + self.delay > decided_ms:
                return None
            out.append(b)
        return out

    def features(self, asset, slot):
        decided = slot * SLOT_MS - DECISION_LEAD_MS
        need = max(HORIZONS) + 1
        bars = self.available_before(asset, decided, need)
        f = {}
        for h in HORIZONS:
            b = self.available_before(asset, decided, h + 1)
            f[f"ret_{h}"] = math.log(b[-1]["c"] / b[0]["c"]) if b and b[0]["c"] > 0 else None
        b = self.available_before(asset, decided, 13)
        if b:
            r = [math.log(y["c"] / x["c"]) for x, y in zip(b, b[1:])]
            f["vol_12"] = (sum(x * x for x in r) / len(r)) ** 0.5
        else:
            f["vol_12"] = None
        f["drawdown_42"] = (bars[-1]["c"] / max(x["h"] for x in bars) - 1) if bars else None
        f["rally_42"] = (bars[-1]["c"] / min(x["l"] for x in bars) - 1) if bars else None
        return f

    def horizon_bars(self, asset, slot, n=2):
        t0 = (slot + ENTRY_OFFSET_SLOTS) * SLOT_MS
        bars = [self._bars.get(asset, {}).get(t0 + k * SLOT_MS) for k in range(n)]
        return None if any(b is None for b in bars) else bars

    def settle(self, asset, slot, side, leverage, margin_usd=500.0, maximum=20, horizon_bars=2):
        """A counterfactual position on the real bars by replay-lab's simulator. UNRESOLVED when the bars are not all present."""
        if self.kit is None:
            raise RuntimeError("a Kit is needed to reach replay-lab's simulator")
        if leverage > 20:
            raise ValueError("leverage above the 20x ceiling is refused")
        bars = self.horizon_bars(asset, slot, horizon_bars)
        if bars is None:
            return dict(status="UNRESOLVED", flags=["HORIZON_BARS_NOT_IN_ARCHIVE"], conservative=None, optimistic=None)
        return self.kit.bounded.estimate(side, leverage, margin_usd, maximum, bars, self.kit.replay_protocol(), horizon_bars).to_dict()

    def verify_against_audit(self, audit_rows, tol=1e-6):
        """The entry open and exit close the audit recorded must equal the archive's bars; a mismatch means the archive generation, the slot mapping or the audit is not what it claims."""
        bad, n = [], 0
        for r in audit_rows:
            slot = int(r["Slot"])
            bars = self.horizon_bars("ETH", slot, 2)
            if bars is None:
                bad.append((slot, "bars missing"))
                continue
            n += 1
            if abs(bars[0]["o"] - float(r["Entry open"])) > tol * max(1, bars[0]["o"]) or abs(bars[-1]["c"] - float(r["Exit close"])) > tol * max(1, bars[-1]["c"]):
                bad.append((slot, "price differs"))
        return dict(checked=n, mismatches=bad, agrees=not bad)

    def attach(self, opps):
        """Adds `feat` to each opportunity (a copy). Features are None where history is missing; nothing is filled."""
        slots = {}
        for r in opps:
            slots.setdefault(r["asset"], []).append(r["slot"])
        for a, ss in slots.items():
            self.load(a, min(ss), max(ss))
        return [dict(r, feat=self.features(r["asset"], r["slot"])) for r in opps]
