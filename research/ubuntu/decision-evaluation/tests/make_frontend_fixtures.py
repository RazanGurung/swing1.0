"""Regenerates the dashboard test fixtures from the real engine on SYNTHETIC data (never production data).

    python -B tests/make_frontend_fixtures.py <output directory>

It builds a synthetic home with Fusion-, leverage- and Central-shaped databases (the real schemas), runs the evaluate and learn tasks, then copies the documents the dashboard reads.
"""
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import common as C  # noqa: E402

REASONS = ["EDGE_DOES_NOT_COVER_COSTS"] * 5 + ["EDGE_BELOW_MINIMUM"] * 3 + ["KNOWLEDGE_VETO", "NO_DIRECTION"]


def build(w, n=24):
    for i in range(n):
        slot = C.SLOT + i
        asset = "BTC" if i % 2 else "ETH"
        if i % 6 == 5:                                           # an accepted trade
            did = w.fusion_decision(asset, slot, action="TRADE", p=0.6, uncertainty=0.9 if i % 12 == 5 else 0.3)
            w.fusion_position(did, 11.5 if i % 4 == 1 else -7.25, mae=-30.0 if i % 12 == 5 else -5.0)
            w.leverage_opportunity(asset, slot, side=1, nets={1: 4.0, 3: 9.0})
            continue
        reason = REASONS[i % len(REASONS)]
        veto = reason == "KNOWLEDGE_VETO"
        w.fusion_decision(asset, slot, p=0.52 if reason != "NO_DIRECTION" else 0.5, reason=reason, ev_unit=0.0006 if reason == "EDGE_BELOW_MINIMUM" else -0.0004, veto=veto, funding_known=i % 5 != 0)
        net = [6.0, -4.0, 0.3, 9.0, None, -2.5, 0.0][i % 7]
        w.leverage_opportunity(asset, slot, side=1, nets={1: net, 3: (net * 3 if net is not None else None)}, opposite_nets={1: -net if net else 0.0})
    w.central_decision("BTC", C.SLOT, decision="weak consensus")
    w.central_decision("ETH", C.SLOT + 2, decision="long", order=dict(pnl=3.4))


def main(out):
    w = C.World()
    try:
        build(w)
        now = C.matured(C.SLOT + 23) + 6 * 3600_000
        for k, mode in enumerate(("evaluate", "evaluate", "learn", "learn")):
            e = C.E.Engine(w.root, w.home, clock=lambda k=k: now + k * 600_000)
            e.tick(mode)
            e.db.close()
        src = w.home / "jev-lab" / "research" / "runtime" / "decision-evaluation"
        out = Path(out)
        if out.exists():
            shutil.rmtree(out)
        (out / "detail").mkdir(parents=True)
        for p in sorted(src.glob("*.json")):
            shutil.copy(p, out / p.name)
        details = sorted((src / "detail").glob("*.json"))
        for p in details[:40]:
            shutil.copy(p, out / "detail" / p.name)
        print("fixtures written to", out, "details", min(len(details), 40))
    finally:
        w.cleanup()


if __name__ == "__main__":
    main(sys.argv[1])
