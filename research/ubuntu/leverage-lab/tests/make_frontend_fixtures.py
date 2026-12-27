"""Regenerates the dashboard test fixtures from the real engine on SYNTHETIC data (never production data).

    python -B tests/make_frontend_fixtures.py <output directory>

It builds a synthetic home with real Fusion decisions, runs observer, settlement, learning and evaluator, then copies the snapshot documents the dashboard reads.
"""
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import common as C  # noqa: E402
from common import after_horizon, decision_time, engine  # noqa: E402


def main(out):
    tmp = C.copy_home(3)
    try:
        e = engine(tmp, decision_time())
        e.set_meta("epoch_ms", 0)
        e.tick("observer")
        later = after_horizon()
        for _ in range(4):
            engine(tmp, later).tick("settlement")
        engine(tmp, later + 600_000).tick("learning")
        engine(tmp, later + 1_200_000).tick("evaluator")
        src = engine(tmp, later + 1_300_000).paths.publish
        out = Path(out)
        if out.exists():
            shutil.rmtree(out)
        (out / "opportunities").mkdir(parents=True)
        (out / "replay").mkdir(parents=True)
        for p in sorted(src.glob("*.json")):
            shutil.copy(p, out / p.name)
        opps = json.loads((src / "opportunities.json").read_text())["data"]["items"]
        pick = next((o for o in opps if o["provenance"] == "PROSPECTIVE_SHADOW" and o["original_action"] == "TRADE"), opps[0])
        shutil.copy(src / "opportunities" / f"{pick['id']}.json", out / "opportunities" / f"{pick['id']}.json")
        if (src / "replay" / f"{pick['id']}.json").exists():
            shutil.copy(src / "replay" / f"{pick['id']}.json", out / "replay" / f"{pick['id']}.json")
        print("fixtures written to", out, "opportunity", pick["id"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main(sys.argv[1])
