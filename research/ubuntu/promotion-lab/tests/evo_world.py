"""A synthetic historical world for the autonomous cycle: candle drift per asset and per window, and a stand-in member provider that gives each asset a fixed probability. SYNTHETIC: it exercises the
real replay engine, the real Fusion pipeline and the real controller, and says nothing about markets or skill."""
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
UBUNTU = HERE.parents[1]
for p in (str(UBUNTU / "replay-lab" / "tests"), str(UBUNTU / "replay-lab")):
    if p not in sys.path:
        sys.path.insert(0, p)
import synth  # noqa: E402,F401  (replay-lab/tests)
from replaylab import config as RC, members as RM  # noqa: E402

B = synth.B
FIRST = synth.EPOCH_4H // B


class Planted:
    """TEST DOUBLE for the member provider: every member of an asset carries one probability."""

    def __init__(self, p_by_asset):
        self.p = p_by_asset

    def forecast(self, pit, asset, slot):
        bars = pit.candles(asset, "4h")
        if not bars or bars[-1]["open_ms"] // B != slot:
            return dict(status="STALE_OR_MISSING_CANDLE", p=None, versions={})
        p = self.p[asset](slot) if callable(self.p[asset]) else self.p[asset]
        return dict(status="OK", p={m: p for m in RM.MEMBERS}, issued_ms=(slot + 1) * B + 1_800_000, versions={"double": "planted"})


def chain(asset, segments, seed, vol=0.004):
    """segments = [(bars, drift_per_bar)] chained so each starts at the previous close."""
    out, start, arg = [], synth.EPOCH_4H, 50_000.0
    for i, (n, drift) in enumerate(segments):
        rows = synth.candles(asset, "4h", start, n, seed=seed + i, price=arg, drift=drift, vol=vol)
        out += rows
        start = RC.next_open("4h", rows[-1][0])
        arg = rows[-1][5] * (1 if asset == "BTC" else 16)                       # synth.candles divides the non-BTC start price by 16
    return out


def home(eth_segments, btc_segments=None, **kw):
    btc = chain("BTC", btc_segments or [(700, 0.0)], 7, **kw)
    eth = chain("ETH", eth_segments, 11, **kw)
    return Path(synth.add_central(synth.build_home(hot={("BTC", "4h"): btc, ("ETH", "4h"): eth})))


class PlantedCandidates(Planted):
    """The same stand-in, but it also records the candidate sets in the shape of the real engines, so the seven forecast configurations can be built from it. SELECTED forecasts equal the raw ones here
    (the engines selected their challengers); the frequency baseline is 0.5."""

    def forecast(self, pit, asset, slot):
        out = super().forecast(pit, asset, slot)
        if out.get("p") is None:
            return out
        p = out["p"]["price"]
        ml = {"frequency": 0.5, "coin": 0.5, "price": p, "activity": p, "combined": p}
        st = {k: dict(candidates={"frequency": 0.5, "direction": p, "coin": 0.5, "simple": p, "detailed": p}, selected="direction") for k in ("structure", "levels", "volume_reference")}
        out["candidates"] = dict(ml=dict(candidates=ml, choice="combined"), structure=st)
        return out
