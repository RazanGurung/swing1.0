"""Command line: `python -m replaylab <task>`. Tasks are bounded and safe to repeat; nothing here activates anything, restarts a service or touches a production database.

  inventory   audit the canonical stores (read-only) and record one immutable coverage run
  run         replay decision slots into an isolated experiment
  publish     write the read-only summary for the dashboard/API
"""
import argparse
import json
import sys
import time
from pathlib import Path

from . import config as C
from . import coverage as COV
from . import db as DB
from . import publish as PUB
from . import sources as S

LAB = Path(__file__).resolve().parent.parent


def _setup(args):
    paths = C.Paths(args.root or LAB, args.home)
    paths.ensure()
    db = DB.open_db(paths.db)
    DB.migrate(db, int(time.time() * 1000))
    return paths, db


def main(argv=None):
    ap = argparse.ArgumentParser(prog="replaylab")
    ap.add_argument("task", choices=["inventory", "run", "publish"])
    ap.add_argument("--root")
    ap.add_argument("--home")
    ap.add_argument("--id")
    ap.add_argument("--first-slot", type=int)
    ap.add_argument("--last-slot", type=int)
    ap.add_argument("--max-events", type=int, default=200_000)
    args = ap.parse_args(argv)
    proto, sha = C.load_protocol()
    paths, db = _setup(args)
    now = int(time.time() * 1000)
    sources = S.Sources(paths)
    if args.task == "inventory":
        out = COV.run(sources, db, now, protocol=proto)
        print(json.dumps(dict(run_id=out["run_id"], duplicate=out["duplicate"], totals=out["summary"]["totals"]), sort_keys=True))
        return 0
    if args.task == "publish":
        doc = PUB.build(db, proto, sha, now, sources.status())
        print(json.dumps(PUB.write(doc, paths.publish), sort_keys=True))
        return 0
    if not (args.id and args.first_slot is not None and args.last_slot is not None):
        ap.error("run needs --id, --first-slot and --last-slot")
    from . import fusionkit as FK
    from . import members as M
    from . import runner as RN
    kit = FK.load(FK.locate(paths.home, paths.home))
    provider = M.MemberProvider(M.Reused(paths.trackb_ml_dir, paths.trackb_structure_dir))
    sources.candles.pin()
    exp = RN.Experiment(paths, sources, proto, sha, kit, db, args.id, paths.experiments / args.id, provider)
    out = exp.run(args.first_slot, args.last_slot, budget_events=args.max_events)
    print(json.dumps(dict(finished=out["finished"], chain=out["chain"], stats=out["stats"], summary=exp.summary()), sort_keys=True, default=str))
    return 0 if out["finished"] else 3


if __name__ == "__main__":
    sys.exit(main())
