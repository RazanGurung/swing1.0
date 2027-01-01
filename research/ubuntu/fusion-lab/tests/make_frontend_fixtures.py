"""Regenerates the dashboard test fixtures from the real engine on SYNTHETIC data (never production data).

    python -B tests/make_frontend_fixtures.py <output directory>

It runs the same scenario as the published-snapshot tests, then copies the snapshot documents the dashboard reads.
"""
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import analysis as AN  # noqa: E402
import evaluator as EV  # noqa: E402
import publish as PUB  # noqa: E402
from common import B, H, SLOT, WorldCase, decision_time, engine  # noqa: E402
from test_engine import prime  # noqa: E402


class Gen(WorldCase):
    def runTest(self):  # pragma: no cover - never run as a test
        pass


def main(out):
    Gen.setUpClass()
    try:
        w, tmp = Gen.w, Gen.tmp
        prime(w)
        e = engine(tmp, decision_time()); e.set_meta("epoch_ms", 0); e.observe()
        t = (SLOT + 2) * B
        for at in (t + 8 * H + 900_000, t + 9 * H):
            engine(tmp, at).positions(at)
        w.central_order("BTC", t, 0.7, "closed", pnl=12.0, leverage=3)
        now = t + 10 * H
        e = engine(tmp, now)
        AN.run(e, now); EV.run(e, now); PUB.run(e, now)
        src = e.paths.publish
        out = Path(out)
        if out.exists():
            shutil.rmtree(out)
        (out / "decisions").mkdir(parents=True)
        (out / "trades").mkdir(parents=True)
        for p in sorted(src.glob("*.json")):
            shutil.copy(p, out / p.name)
        decisions = json.loads((src / "decisions.json").read_text())["data"]["items"]
        pick = next((d for d in decisions if d["action"] == "TRADE" and d["role"] == "PRIMARY"), decisions[0])
        shutil.copy(src / "decisions" / f"{pick['id']}.json", out / "decisions" / f"{pick['id']}.json")
        trades = sorted((src / "trades").glob("*.json"))
        if trades:
            shutil.copy(trades[0], out / "trades" / trades[0].name)
        print("wrote", len(list(out.rglob("*.json"))), "files to", out)
    finally:
        Gen.tearDownClass()


if __name__ == "__main__":
    main(sys.argv[1])
