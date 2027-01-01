"""Deterministic synthetic 4h candle series for tests (no randomness outside a seeded generator)."""
import math
import random

B = 14_400_000
T0 = 1_600_000_000_000 // B * B


def make_bars(n, drift=0.0, vol=0.01, seed=1, start=T0, price=100.0, regimes=None, delay_ms=60_000, volume=1000.0):
    """regimes: optional list of (n_bars, drift, vol) segments overriding the scalars."""
    rnd = random.Random(seed)
    segs = regimes or [(n, drift, vol)]
    bars, px, i = [], price, 0
    for count, d, v in segs:
        for _ in range(count):
            r = d + v * rnd.gauss(0, 1)
            o = px
            c = px * math.exp(r)
            h = max(o, c) * (1 + abs(rnd.gauss(0, v / 4)))
            l = min(o, c) * (1 - abs(rnd.gauss(0, v / 4)))
            t = start + i * B
            bars.append(dict(open_ms=t, open=o, high=h, low=l, close=c, volume=volume * (1 + 0.2 * rnd.random()), observed_ms=t + B + delay_ms))
            px, i = c, i + 1
    return bars
