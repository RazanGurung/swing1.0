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
    st = sub.add_parser("study", help="read a recorded historical study read-only, diagnose it and plan follow-ups; a dry run unless --apply")
    st.add_argument("kind", choices=["intelligence-v2", "campaign-v1"])
    st.add_argument("directory")
    st.add_argument("--sealed-from", type=int, default=123894, help="first slot of the protected holdout; any row at or after it stops ingestion")
    st.add_argument("--apply", action="store_true", help="record the study, findings and lineage in the controller database (never publishes anything)")
    rc = sub.add_parser("reconcile", help="rediscover the failure patterns of one asset from a study's primary rows and compare with an independent audit CSV (read-only, writes nothing)")
    rc.add_argument("directory")
    rc.add_argument("--audit-csv", required=True)
    rc.add_argument("--asset", default="ETH")
    rc.add_argument("--sealed-from", type=int, default=123894)
    dr = sub.add_parser("directional", help="resolve a study's opportunities against the existing candle archive (read-only) and look for directional bias, mean-reversion over-expectation and missed trend continuation")
    dr.add_argument("directory")
    dr.add_argument("--history-dir", required=True, help="the existing jev-lab/history directory (never copied)")
    dr.add_argument("--lab-dir", default=None)
    dr.add_argument("--asset", default="ETH")
    dr.add_argument("--sealed-from", type=int, default=123894)
    dr.add_argument("--describe", action="append", default=[], help="feature:op:value, a descriptive count for a condition someone else proposed (never a discovery)")
    dr.add_argument("--audit-csv", default=None, help="verify the archive's entry and exit prices against an audit")
    ig = sub.add_parser("integrity", help="audit the evidence of every component: duplicated, inflated, conflicting or overlapping records, empty examples reported as usable, redundant revisions. READ-ONLY: it writes nothing unless --apply, and then only this lab's own append-only integrity tables")
    ig.add_argument("--apply", action="store_true", help="record the census and advance the investigations in the controller database (never touches another engine)")
    a = ap.parse_args(argv)
    if a.cmd == "reconcile":                                  # needs no controller and no database: it reads two inputs and prints
        from .evolution import episodes as EP, reconcile as RC, studies as SU
        try:
            rep = RC.reconcile(SU.IntelligenceV2(a.directory, sealed_from=a.sealed_from).opportunities(), EP.AuditCsv(a.audit_csv), a.asset)
        except (SU.StudyRejected, OSError, KeyError, ValueError) as e:
            print(json.dumps(dict(status="REFUSED", error=str(e))))
            return 2
        print(json.dumps(rep, sort_keys=True, default=str))
        return 0 if rep["all_agree"] else 1
    if a.cmd == "directional":
        from .evolution import directional as DR, marketcontext as MC, studies as SU
        from .evolution.followup import kit_for
        from .evolution.reuse import Kit, Unavailable
        try:
            opps = [r for r in SU.IntelligenceV2(a.directory, sealed_from=a.sealed_from).opportunities() if r["asset"] == a.asset]
            kit = Kit()
            mk = MC.Market(kit.sources.CandleSource(a.history_dir, lab_dir=a.lab_dir), kit)
            with_feat = mk.attach(opps)
            out = dict(asset=a.asset, opportunities=len(opps), with_features=sum(1 for r in with_feat if all(v is not None for v in r["feat"].values())), candle_digest=mk.digest(a.asset),
                       scan=DR.scan(with_feat, asset=a.asset), described=[DR.describe_condition(with_feat, *(d.split(":")[0], d.split(":")[1], float(d.split(":")[2])), asset=a.asset) for d in a.describe])
            if a.audit_csv:
                from .evolution import episodes as EP
                out["archive_vs_audit"] = mk.verify_against_audit(EP.AuditCsv(a.audit_csv).rows)
        except (SU.StudyRejected, Unavailable, OSError, ValueError, KeyError) as e:
            print(json.dumps(dict(status="REFUSED", error=str(e))))
            return 2
        print(json.dumps(out, sort_keys=True, default=str))
        return 0
    if a.cmd == "integrity" and not a.apply:                  # a dry run builds no controller and opens the controller database read-only (or an empty in-memory copy of the schema)
        import sqlite3
        import time

        from . import db as DB
        from .evolution import integrity as INTEG
        paths = Paths(a.root, a.home)
        now = int(time.time() * 1000)
        if paths.db.is_file():
            db = DB.open_db(paths.db, readonly=True)
            have = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        else:
            have = set()
        if "ev_integrity_findings" not in have or "ev_study_population" not in have:     # not migrated yet: audit against an empty schema, change nothing
            db = sqlite3.connect(":memory:", isolation_level=None)
            db.row_factory = sqlite3.Row
            DB.migrate(db, now)
        print(json.dumps(dict(INTEG.audit(paths, db, now), writes="none"), sort_keys=True, default=str))
        return 0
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
    if a.cmd == "study":
        import time

        from .evolution import studies as SU, studyloop as SL
        from .evolution.followup import kit_for
        try:
            study = (SU.IntelligenceV2 if a.kind == "intelligence-v2" else SU.CampaignV1)(a.directory, sealed_from=a.sealed_from)
            rep = SL.run(ctl.db, int(time.time() * 1000), study, kit_for(ctl.paths), dry_run=not a.apply, mode=ctl.mode())
        except (SU.StudyRejected, SU.StudyChanged, SU.StudyPoolingRefused, OSError, ValueError) as e:
            print(json.dumps(dict(status="REFUSED", error=str(e))))
            return 2
        print(json.dumps(rep, sort_keys=True, default=str))
        return 0
    if a.cmd == "integrity":
        from .evolution import integrity as INTEG
        print(json.dumps(INTEG.run(ctl, ctl.mode()), sort_keys=True, default=str))
        return 0
    if a.cmd == "record-intervention":
        ctl.record_intervention(a.origin, a.description, a.ref)
        print(json.dumps(dict(recorded=True)))
        return 0
    return 64


if __name__ == "__main__":
    sys.exit(main())
