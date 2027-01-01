#!/usr/bin/env python3
"""Explicit, non-mutating-by-default coordinator for the V3 database upgrade path.

WRITTEN, NOT RUN: the testing and deployment freeze is in force when this file is authored. It has never been executed, compiled or tested.

    python3 -I deploy/migration_orchestrator.py inventory      --root "$HOME"
    python3 -I deploy/migration_orchestrator.py plan           --root "$HOME"
    python3 -I deploy/migration_orchestrator.py preflight      --root "$HOME"
    python3 -I deploy/migration_orchestrator.py backup         --root "$HOME" --out <new empty directory>
    python3 -I deploy/migration_orchestrator.py rehearse       --root "$HOME" --copies <directory holding the restored backups>
    python3 -I deploy/migration_orchestrator.py apply          --root "$HOME" --authorize <exact release revision> [--only fusion,...]
    python3 -I deploy/migration_orchestrator.py verify         --root "$HOME"
    python3 -I deploy/migration_orchestrator.py rollback-plan  --root "$HOME"

Design rules (each is a refusal, not a warning):
  * Backup creates snapshots. Rehearsal modifies restored copies. Apply changes registered databases. `apply` also needs --authorize <revision> equal to the revision the
    orchestrator is running from, and a clean preflight, or it does nothing.
  * The orchestrator does not invent a migration mechanism. `apply` hands the database to the OWNING component's own `migrate` function, in a separate `python3 -I` process per database,
    so the same code path, the same append-only triggers and the same transaction boundaries are used as at engine start. It never edits SQL itself.
  * Unknown versions, downgrades, schema divergence, a shared underlying file, a missing file, a database that is not in the registry are all refused.
  * Two paths that resolve to the same file (symbolic link, hard link, same device and inode) are ONE database and are migrated at most once, and only through the owning writer.
  * Nothing is rolled back automatically. `rollback-plan` only states what restoring would and would not lose.
The registry below is the static release definition; production versions are read from the files. The production versions named in the release documents were supplied by Codex and are not
verified by this tool until it is run on Ubuntu by Codex."""
import argparse
import re
import json
import os
import sqlite3
import subprocess
import sys
import time

# component -> (relative database path under --root, version mechanism, target version, owner/writer, module directory under research/ubuntu, import line to obtain migrate)
# `target` is the highest migration the release source defines (read from each database module's MIGRATIONS).
REGISTRY = {
    "fusion": dict(path="fusion-lab/state/fusion.db", mech="schema_migrations", target=8, owner="fusion-lab", module="fusion-lab", kind="fusion"),
    "decision-evaluation": dict(path="decision-evaluation/state/evaluation.db", mech="schema_migrations", target=4, owner="decision-evaluation", module="decision-evaluation", kind="de"),
    "rehabilitation": dict(path="rehabilitation-lab/state/rehabilitation.db", mech="user_version", target=4, owner="rehabilitation-lab", module="rehabilitation-lab", kind="rehab"),
    "promotion-sandbox": dict(path="correction-shadow-f43e4ce/sandbox/promotion-lab/state/promotion.db", mech="schema_migrations", target=8, owner="promotion-lab", module="promotion-lab", kind="promotion"),
    "promotion": dict(path="promotion-lab/state/promotion.db", mech="schema_migrations", target=8, owner="promotion-lab", module="promotion-lab", kind="promotion"),
    "leverage": dict(path="leverage-lab/state/leverage.db", mech="schema_migrations", target=2, owner="leverage-lab", module="leverage-lab", kind="leverage"),
    "weighting": dict(path="weighting-lab/state/weighting.db", mech="user_version", target=2, owner="weighting-lab", module="weighting-lab", kind="none"),
    "risk": dict(path="risk-lab/state/risk.db", mech="user_version", target=1, owner="risk-lab", module="risk-lab", kind="none"),
    "execution": dict(path="execution-lab/state/execution.db", mech="user_version", target=1, owner="execution-lab", module="execution-lab", kind="none"),
    "regime": dict(path="regime-lab/state/regime.db", mech="schema_migrations", target=1, owner="regime-lab", module="regime-lab", kind="none"),
    "replay": dict(path="replay-lab/state/replay.db", mech="schema_migrations", target=1, owner="replay-lab", module="replay-lab", kind="none"),
    "economics": dict(path="economics-lab/state/economics.db", mech="eco_meta", target=1, owner="economics-lab", module="economics-lab", kind="none"),
}
# Paths above are the filenames read from each engine's configuration (state/<name>.db under --root) and the layout is REQUIRES_UBUNTU_VERIFICATION. Fusion's own evaluator.db is NOT in this registry: its schema owner is not established by source reading. The release documents never treat a guessed path as fact: a path that does not exist is reported MISSING and refused.
# Extra databases (for example the autonomous-correction sandbox copies) are passed with --extra name=path so their identity can be compared with production.


def identity(path):
    """(device, inode, resolved path) of the underlying file; None when it does not exist. Symbolic links resolve, hard links share the inode."""
    real = os.path.realpath(path)
    try:
        st = os.stat(real)
    except OSError:
        return None
    return st.st_dev, st.st_ino, real


def version(path, mech):
    """Read-only version of a database. Opened with mode=ro so nothing is created or written."""
    uri = "file:" + os.path.realpath(path).replace("\\", "/") + "?mode=ro"
    db = sqlite3.connect(uri, uri=True, timeout=1.0)
    try:
        if mech == "eco_meta":
            row = db.execute("SELECT value FROM eco_meta WHERE key='schema_version'").fetchone()
            return int(row[0]) if row and str(row[0]).isdigit() else "UNREADABLE"
        if mech == "user_version":
            return db.execute("PRAGMA user_version").fetchone()[0]
        have = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'").fetchone()
        if not have:
            return 0
        rows = sorted(r[0] for r in db.execute("SELECT version FROM schema_migrations"))
        if rows != list(range(1, len(rows) + 1)):
            return ("GAP", rows)               # applied set with a hole: schema divergence, never guessed at
        return len(rows)
    finally:
        db.close()


def gather(root, extra):
    out, seen = {}, {}
    entries = dict(REGISTRY)
    for item in extra or []:
        name, _, p = item.partition("=")
        if name in entries or not p or not re.fullmatch(r"[A-Za-z0-9_-]+", name):
            raise SystemExit("invalid or duplicate extra database name")
        entries[name] = dict(path=p, mech="schema_migrations", target=None, owner="extra", module=None, kind="none", absolute=True)
    for name, e in entries.items():
        p = e["path"] if e.get("absolute") else os.path.join(root, e["path"])
        ident = identity(p)
        row = dict(component=name, path=p, owner=e["owner"], mech=e["mech"], target=e["target"], exists=ident is not None, identity=ident)
        if ident:
            try:
                row["version"] = version(p, e["mech"])
            except sqlite3.Error as err:
                row["version"] = "UNREADABLE"
                row["error"] = str(err)
            key = (ident[0], ident[1])
            if key in seen:
                row["shared_with"] = seen[key]
                out[seen[key]]["shared_with"] = name
            else:
                seen[key] = name
        out[name] = row
    return out


def problems(rows, selected=None):
    """Every refusal, with the component that caused it. An empty list is the only state in which apply may proceed."""
    out = []
    for name, r in rows.items():
        if selected and name not in selected:
            continue
        if not r["exists"]:
            out.append((name, "MISSING", "database file not found at the expected path: REQUIRES_UBUNTU_VERIFICATION"))
            continue
        v, t = r.get("version"), r["target"]
        if v == "UNREADABLE":
            out.append((name, "UNREADABLE", r.get("error", "")))
        elif isinstance(v, tuple):
            out.append((name, "SCHEMA_DIVERGENCE", f"applied migrations are not contiguous: {v[1]}"))
        elif t is None:
            out.append((name, "NOT_IN_REGISTRY", "target version unknown; refused rather than guessed"))
        elif v < 1 or (v != t and REGISTRY[name]["kind"] == "none"):
            out.append((name, "UNSUPPORTED_VERSION", str(v)))
        elif v > t:
            out.append((name, "DOWNGRADE_REFUSED", f"database is at {v}, this release defines {t}"))
        if r.get("shared_with"):
            out.append((name, "SHARED_UNDERLYING_FILE", f"same file as {r['shared_with']}: migrate it once, only through its owning writer"))
    return out


def plan(rows):
    steps = []
    for name, r in rows.items():
        v, t = r.get("version"), r["target"]
        if r["exists"] and isinstance(v, int) and isinstance(t, int) and v < t:
            steps.append(dict(component=name, owner=r["owner"], from_version=v, to_version=t, applications=t - v, path=r["path"]))
    return steps


def backup(rows, out):
    if os.path.exists(out) and os.listdir(out):
        raise SystemExit("refusing: the backup directory must be new and empty")
    os.makedirs(out, exist_ok=True)
    manifest = {}
    for name, r in rows.items():
        if not r["exists"]:
            continue
        dst = os.path.join(out, name + ".sqlite")
        src = sqlite3.connect("file:" + os.path.realpath(r["path"]).replace("\\", "/") + "?mode=ro", uri=True, timeout=5.0)
        try:
            dest = sqlite3.connect(dst)
            try:
                src.backup(dest)                   # SQLite online backup: consistent with WAL; a raw file copy is never used
            finally:
                dest.close()
        finally:
            src.close()
        manifest[name] = dict(file=dst, version=r.get("version"), taken_at=int(time.time()))
    with open(os.path.join(out, "backup-manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, default=str)
    return manifest


_SNIPPET = """
import sys
sys.path.insert(0, {mod!r})
kind, path = {kind!r}, {path!r}
import time
now = int(time.time() * 1000)
if kind == 'promotion':
    from promotionlab import db as M
    db = M.open_db(path); M.migrate(db, now)
elif kind == 'rehab':
    import database as M
    db = M.open_engine_db(path)
else:
    import database as M
    db = M.open_db(path); M.migrate(db, now)
print('ok')
"""


def apply_one(name, e, path, src_root):
    mod = os.path.join(src_root, "research", "ubuntu", e["module"])
    code = _SNIPPET.format(mod=mod, kind=e["kind"], path=path)
    return subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=600)


def revision(src_root):
    return subprocess.run(["git", "-C", src_root, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["inventory", "plan", "preflight", "backup", "rehearse", "apply", "verify", "rollback-plan"])
    ap.add_argument("--root", required=True)
    ap.add_argument("--extra", action="append", help="name=path of an additional database whose identity must be compared (for example a sandbox copy)")
    ap.add_argument("--out")
    ap.add_argument("--copies")
    ap.add_argument("--authorize")
    ap.add_argument("--only")
    a = ap.parse_args(argv)
    src_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    rows = gather(a.root, a.extra)
    selected = set(a.only.split(",")) if a.only else None
    if selected and not selected.issubset(REGISTRY):
        raise SystemExit("unknown component")
    if a.command == "inventory":
        print(json.dumps(rows, indent=2, default=str))
    elif a.command == "plan":
        steps = plan(rows)
        print(json.dumps(dict(steps=steps, total_applications=sum(s["applications"] for s in steps), problems=problems(rows)), indent=2))
    elif a.command == "preflight":
        p = problems(rows, selected)
        print(json.dumps(dict(ok=not p, problems=p), indent=2))
        return 0 if not p else 2
    elif a.command == "backup":
        if not a.out:
            raise SystemExit("--out is required")
        if problems(rows):
            raise SystemExit("resolve database inventory before backup")
        print(json.dumps(backup(rows, a.out), indent=2, default=str))
    elif a.command == "rehearse":
        if not a.copies:
            raise SystemExit("--copies is required")
        prod = {(r["identity"][0], r["identity"][1]) for r in rows.values() if r["identity"]}
        if problems(rows):
            raise SystemExit("resolve production inventory problems before rehearsal")
        copies = {}
        for name, e in REGISTRY.items():
            if e["kind"] == "none":
                continue
            c = os.path.join(a.copies, name + ".sqlite")
            ident = identity(c)
            if ident is None or os.stat(c).st_nlink != 1 or os.path.islink(c):
                raise SystemExit(f"missing or linked rehearsal copy: {name}")
            if (ident[0], ident[1]) in prod:
                raise SystemExit(f"refusing: the rehearsal copy of {name} is the production file (same device and inode)")
            if ident[:2] in copies or version(c, e["mech"]) != rows[name]["version"]:
                raise SystemExit(f"duplicate or wrong baseline: {name}")
            copies[ident[:2]] = (name, e, c)
        for name, e, c in copies.values():
            res = apply_one(name, e, c, src_root)
            if res.returncode or version(c, e["mech"]) != e["target"]:
                return 3
            print(name, "rehearsal", "ok" if res.returncode == 0 else "FAILED: " + res.stderr[-400:])
    elif a.command == "apply":
        if any(r.get("shared_with") for r in rows.values()):
            raise SystemExit("remove shared aliases from the migration set")
        if a.authorize != revision(src_root) or not a.authorize:
            raise SystemExit("refusing: --authorize must equal the exact revision this orchestrator runs from")
        p = problems(rows, selected)
        if p:
            print(json.dumps(dict(refused=True, problems=p), indent=2))
            return 2
        for step in plan(rows):
            if selected and step["component"] not in selected:
                continue
            e = REGISTRY[step["component"]]
            if e["kind"] == "none":
                print(step["component"], "no orchestrated migration: its own engine start applies it; not touched here")
                continue
            res = apply_one(step["component"], e, step["path"], src_root)
            print(step["component"], "applied" if res.returncode == 0 else "FAILED (no automatic rollback): " + res.stderr[-400:])
            if res.returncode != 0 or version(step["path"], e["mech"]) != e["target"]:
                return 3                          # stop at the first failure; later databases are untouched
    elif a.command == "verify":
        bad = problems(rows, selected) + [(n, r.get("version"), r["target"]) for n, r in rows.items() if r["exists"] and r["target"] is not None and r.get("version") != r["target"]]
        print(json.dumps(dict(ok=not bad, not_at_target=bad), indent=2, default=str))
        return 0 if not bad else 2
    elif a.command == "rollback-plan":
        print(json.dumps(dict(note="restore only from a verified backup, with every writer of that database stopped; records written after the backup are lost unless exported first. Nothing is restored by this tool.",
                              databases=[dict(component=n, restore_from="backup-manifest.json", version_now=r.get("version")) for n, r in rows.items() if r["exists"]]), indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
