"""Builds a synthetic Ubuntu home with real Fusion output, by running the REAL Fusion engine (in this separate process, so its module names never clash with this lab's).

usage: python fusion_world.py <home_dir> <slots> [seed] [drift]
Writes the synthetic Central/feed/books/forecast databases (Fusion's own fixtures), then runs Fusion's observer once per decision time for `slots` consecutive forecast slots ending at 398.
Prints a JSON summary. Nothing here touches a real home directory."""
import json
import random
import sys
from pathlib import Path

LAB = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(LAB / "fusion-lab" / "tests"))
sys.path.insert(0, str(LAB / "fusion-lab"))
import common as C   # noqa: E402
import fixtures as F  # noqa: E402
import engine as FE  # noqa: E402

B, H = F.B, F.H


def main():
    home = Path(sys.argv[1])
    n = int(sys.argv[2])
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 7
    drift = float(sys.argv[4]) if len(sys.argv) > 4 else 0.0
    w = F.World(home, seed=seed, drift=drift, hist_ms=(4 * n + 24) * H, future_ms=14 * H)
    rnd = random.Random(seed)
    made = 0
    for k in range(n - 1, -1, -1):
        slot = C.SLOT - k
        now = B * (slot + 1) + 15 * 60_000
        up = rnd.random() < 0.55
        w.put_forecasts(slot, F.strong_probs(up, 0.62 + 0.12 * rnd.random()))
        w.all_engines(now, slot)
        eng = FE.Engine(home / "fusion-lab", home, clock=lambda now=now: now)
        eng.set_meta("epoch_ms", 0)
        out = eng.observe()
        made += 1 if out.get("status") == "OK" else 0
    print(json.dumps(dict(home=str(home), slots=n, made=made, target_last=(C.SLOT + 2) * B)))


if __name__ == "__main__":
    main()
