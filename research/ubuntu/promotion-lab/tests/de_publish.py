"""Runs Decision Evaluation's OWN scheduled entry point (`engine.py --mode learn`) in its own process, as the timer does on the server, over a synthetic decision population with one planted weakness that no
template names. Decision Evaluation and the controller keep separate module namespaces in production (separate processes); a test that wants both must do the same.
usage: python de_publish.py <decision-evaluation dir> <home> <root> [seed]"""
import json
import random
import sys
from pathlib import Path

de, home, root = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
seed = int(sys.argv[4]) if len(sys.argv) > 4 else 3
sys.path.insert(0, str(de))
sys.path.insert(0, str(de / "tests"))
import database as D  # noqa: E402
import engine as E  # noqa: E402
from test_discovery import SLOT_MS, T0, world  # noqa: E402
from test_discovery_flow import fill  # noqa: E402

eng = E.Engine(root, home)
rows = world(n=1500, seed=seed)
rnd = random.Random(seed + 100)
for r in rows:                                                    # the planted weakness: forecasts that point up on ETH were abstained from although acting on them would have paid
    if r["asset"] == "ETH" and r["p_fused"] > 0.5 and r["action"] == "NO_TRADE":
        r["alt_net_usd"] = (rnd.gauss(0, 0.03) + 0.06) * 500
fill(eng, rows)
sys.exit(E.main(["--root", str(root), "--home", str(home), "--mode", "learn", "--trigger", "manual"]))
