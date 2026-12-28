"""Command line. Nothing here activates anything by itself: `tick` runs one bounded pass in the CURRENT mode, and the mode is OBSERVE_ONLY until a person changes it."""
import argparse
import json
import sys
from pathlib import Path

from .config import Paths
from .controller import Controller, ProtocolChanged


def main(argv=None):
    ap = argparse.ArgumentParser(prog="promotionlab", description="JEV promotion controller (paper research only)")
    ap.add_argument("--root", default=str(Path.home() / "promotion-lab"))
    ap.add_argument("--home", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("tick", help="one bounded pass in the current mode")
    sub.add_parser("status", help="print the mode, verdict and counters; changes nothing")
    m = sub.add_parser("set-mode", help="change the controller mode (a human action, recorded)")
    m.add_argument("mode")
    m.add_argument("--reason", required=True)
    m.add_argument("--actor", default="operator")
    m.add_argument("--track-a-verified", action="store_true", help="the Track A window is verified finished and its final report exists")
    m.add_argument("--deployment-verified", action="store_true", help="the deployment was independently verified")
    i = sub.add_parser("record-intervention", help="record a human or infrastructure change so it is never counted as autonomous learning")
    i.add_argument("origin")
    i.add_argument("description")
    i.add_argument("--ref")
    a = ap.parse_args(argv)
    try:
        ctl = Controller(a.root, a.home)
    except ProtocolChanged as e:
        print(json.dumps(dict(status="REFUSED", error=str(e))))
        return 3
    if a.cmd == "tick":
        out = ctl.tick()
        print(json.dumps(out, sort_keys=True, default=str))
        return 1 if out.get("error") else 0
    if a.cmd == "status":
        v = ctl.db.execute("SELECT verdict FROM pm_verdicts WHERE scope='OVERALL' ORDER BY verdict_id DESC LIMIT 1").fetchone()
        print(json.dumps(dict(mode=ctl.mode(), overall_verdict=v[0] if v else "NO_AUTONOMOUS_CHANGE", candidates=ctl.db.execute("SELECT count(*) FROM pm_candidates").fetchone()[0], protocol_sha=ctl.proto_sha)))
        return 0
    if a.cmd == "set-mode":
        try:
            print(json.dumps(dict(mode=ctl.set_mode(a.mode, a.actor, a.reason, a.track_a_verified, a.deployment_verified))))
            return 0
        except (PermissionError, ValueError) as e:
            print(json.dumps(dict(status="REFUSED", error=str(e))))
            return 2
    if a.cmd == "record-intervention":
        ctl.record_intervention(a.origin, a.description, a.ref)
        print(json.dumps(dict(recorded=True)))
        return 0
    return 64


if __name__ == "__main__":
    sys.exit(main())
