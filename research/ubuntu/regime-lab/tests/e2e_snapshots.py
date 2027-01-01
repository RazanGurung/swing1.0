"""Real MRI snapshots for end-to-end tests of the sibling engines.

The sibling labs cannot share an interpreter with MRI (each has its own top-level `configuration` module), so the real MRI engine is run HERE, on a
synthetic candle store, once per four-hour step, and the `labels.json` it genuinely published at that step is saved under the time it was published.
A driver process for a sibling engine then emulates the observer timer: before each of its own runs it places the newest snapshot published at or
before its (fake) clock into the directory the sibling reads. Nothing is mocked on either side: MRI classifies real (synthetic) candles and the sibling
engine reads the same file it would read on the server.
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import sources as S  # noqa: E402
from engine import Engine  # noqa: E402
from synth import B, make_bars  # noqa: E402
from test_engine import candle_rows  # noqa: E402

CLOSE_DELAY = 120_000
HALF_HOUR = 1_800_000
# A market that keeps changing character, so every class and several transitions occur.
SEGMENTS = [(160, 0.0035, 0.006), (110, -0.0035, 0.012), (140, 0.0, 0.004), (120, 0.004, 0.009), (150, -0.004, 0.015), (200, 0.0, 0.006), (160, 0.003, 0.008)]


def grid_time(slot):
    """The moment after the candle that opened at `slot` has closed and been observed: when MRI's observer would publish its label."""
    return (slot + 1) * B + HALF_HOUR


def synthetic_regimes(n):
    out, left = [], n
    while left > 0:
        for seg in SEGMENTS:
            take = min(seg[0], left)
            out.append((take,) + seg[1:])
            left -= take
            if left <= 0:
                break
    return out


def build(out_dir, first_slot, last_slot, history=480, seed=11):
    """Publish with the real MRI engine at grid_time(s) for every slot in [first_slot, last_slot]; return {grid_time: path of that labels.json}."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="mri-e2e-"))
    home = tmp / "home"
    store = home / "jev-lab" / "research" / "storage" / "jev_market.db"
    store.parent.mkdir(parents=True)
    start_slot = first_slot - history
    n = last_slot - start_slot + 3
    btc = make_bars(n, seed=seed, start=start_slot * B, delay_ms=CLOSE_DELAY, regimes=synthetic_regimes(n))
    eth = make_bars(n, seed=seed + 1, start=start_slot * B, delay_ms=CLOSE_DELAY, price=50, regimes=synthetic_regimes(n))
    S.make_test_store(str(store), candle_rows("BTC", btc) + candle_rows("ETH", eth))
    index = {}
    for s in range(first_slot, last_slot + 1):
        t = grid_time(s)
        eng = Engine(home / "regime-lab", home, clock=lambda t=t: t)     # one engine per timer tick, exactly as the service runs
        try:
            eng.tick("light")
            src = eng.paths.publish / "labels.json"
            if src.exists():
                dst = out / f"{t}.json"
                shutil.copyfile(src, dst)
                index[t] = str(dst)
        finally:
            eng.db.close()
    (out / "index.json").write_text(json.dumps(sorted(index)), encoding="utf-8")
    shutil.rmtree(tmp, ignore_errors=True)
    return index


if __name__ == "__main__":
    first, last, target = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
    idx = build(target, first, last)
    print(json.dumps(dict(snapshots=len(idx))))
