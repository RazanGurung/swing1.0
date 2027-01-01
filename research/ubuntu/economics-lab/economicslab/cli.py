import argparse
import json
import sys

from .engine import Engine


def main(argv=None):
    ap = argparse.ArgumentParser(prog="economicslab")
    ap.add_argument("--root", required=True)
    ap.add_argument("--home", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("tick")
    sub.add_parser("status")
    m = sub.add_parser("set-mode")
    m.add_argument("mode")
    m.add_argument("--reason", required=True)
    m.add_argument("--track-a-verified", action="store_true")
    m.add_argument("--deployment-verified", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "set-mode":
        raise RuntimeError("Ubuntu observe-only release")
    eng = Engine(a.root, a.home)
    if eng.mode() != "OBSERVE_ONLY":
        raise RuntimeError("Ubuntu observe-only release")
    if a.cmd == "tick":
        r = eng.tick()
    elif a.cmd == "status":
        r = dict(mode=eng.mode())
    else:
        r = dict(mode=eng.set_mode(a.mode, "operator", a.reason, a.track_a_verified, a.deployment_verified))
    print(json.dumps(r, sort_keys=True, default=str))
    return 0 if r.get("status", "OK") == "OK" else 1


if __name__ == "__main__":
    sys.exit(main())
