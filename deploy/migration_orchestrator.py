#!/usr/bin/env python3
"""Explicit, non-mutating-by-default coordinator for the V3 database upgrade path. RC2.

WRITTEN, NOT RUN: the testing and deployment freeze is in force when this file is authored. It has never been executed, compiled or tested.

    inventory | plan | preflight                       read-only (inventory also discovers aliases of production files under the correction sandbox)
    backup --out DIR                                   SQLite online backup + backup receipt (identity, versions, checksum, integrity, row counts)
    rehearse --copies DIR                              migrates restored COPIES only; writes rehearsal-receipt.json bound to the release and the exact migration definitions
    apply --authorize <exact revision> --backup-receipt F --rehearsal-receipt F
    verify [--rehearsal-receipt F] [--backup-receipt F]
    recover [--clear --authorize <revision>]           inspects, and only if every database is consistent clears, an interrupted migration
    rollback-plan

Hard rules (refusals, not warnings):
  * `apply` takes, in this order: the exclusive coordinator lock; the existing launch locks of every affected engine (and of the correction sandbox for shared files) and HOLDS THEM until it exits, so no launcher can start a
    writer in the middle of the migration (a process check alone proves nothing about the next second); then it re-reads every database identity, verifies the receipts against the CURRENT schemas, takes a FINAL consistent backup under
    those locks, journals, migrates through the owning component's own `migrate`, and verifies the result against the rehearsed schema. Any refusal leaves production untouched; a failure leaves an in-progress marker that blocks a blind retry.
  * Release integrity: a clean Git checkout at exactly --authorize, or a packaged artifact whose every file matches its manifest. An approximate or modified source is refused.
  * Nothing is rolled back automatically. Unknown versions, downgrades, gaps, shared files, missing or unreadable files and unregistered databases are refused.
The registry is the static release definition; production versions come from the files. The supplied production versions are Codex's observations and are not verified until Codex runs this on Ubuntu."""
import argparse
import hashlib
import glob
import json
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import time
from contextlib import contextmanager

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
# Databases that are protected and backed up but have NO registered migration. Read from source (research/ubuntu/fusion-lab/evaluator.py): evaluator.db holds two tables (ev_reports, ev_runs) created with
# CREATE TABLE IF NOT EXISTS by Fusion's evaluator, which is its only writer (it runs under the fusion launch lock). It has no version table and no schema change in this release, so no schema version is
# invented for it. Its reports are append-only by UNIQUE(at_ms, subject, versus, window). The correction sandbox references the same production file read-only. Class: NO_SCHEMA_CHANGE + backup required.
PROTECTED = {
    "fusion-evaluator": dict(path="fusion-lab/state/evaluator.db", owner="fusion-lab", klass="NO_SCHEMA_CHANGE", lock="fusion", tables=["ev_reports", "ev_runs"]),
}
# Paths above are the filenames read from each engine's configuration (state/<name>.db under --root); the layout is REQUIRES_UBUNTU_VERIFICATION. A path that does not exist is reported MISSING and refused, never guessed. Fusion's evaluator.db is in PROTECTED above: backed up, no schema change.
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


def gather_protected(root):
    out = {}
    for name, e in PROTECTED.items():
        p = os.path.join(root, e["path"])
        ident = identity(p)
        out[name] = dict(component=name, path=p, owner=e["owner"], exists=ident is not None, identity=ident, version="NO_SCHEMA_VERSION", klass=e["klass"])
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


# ---------------------------------------------------------------- RC2 safeguards -------------------------------------------------------------------------------------------------------------

# module files whose digests define "the exact migration definitions" (relative to research/ubuntu)
MIGRATION_FILES = {
    "fusion": ["fusion-lab/database.py"], "decision-evaluation": ["decision-evaluation/database.py"], "rehabilitation": ["rehabilitation-lab/database.py"],
    "promotion": ["promotion-lab/promotionlab/db.py"], "promotion-sandbox": ["promotion-lab/promotionlab/db.py"], "leverage": ["leverage-lab/database.py"],
}
# rollback classification by reading the migration code (MIGRATION_REGISTER.md / ROLLBACK_COMPATIBILITY_MATRIX.md); never verified by execution
ROLLBACK_CLASS = {"fusion": "CODE_ROLLBACK_COMPATIBLE_UNVERIFIED", "decision-evaluation": "CODE_ROLLBACK_COMPATIBLE_UNVERIFIED", "rehabilitation": "REQUIRES_DATABASE_RESTORE",
                  "promotion": "REQUIRES_MANUAL_RECONCILIATION", "promotion-sandbox": "REQUIRES_MANUAL_RECONCILIATION", "leverage": "CODE_ROLLBACK_COMPATIBLE_UNVERIFIED"}
# Versioned lock contract. Every lock is the file the production launcher itself flocks; the coordinator takes the same lock, so the launcher's own `flock -n` fails while it is held.
# Confirmed by Codex against the Ubuntu filesystem (2027-01-01): the correction sandbox lock is correction-shadow-f43e4ce/own.lock (its `run` script: `exec 8>own.lock; flock -n 8 || exit 0`),
# not a locks/ directory. `launcher` is the file whose text must name the lock, which ties the lock to its owner before it is trusted.
LOCK_CONTRACT = dict(version=1, locks={
    "fusion": dict(path="fusion-lab/locks/launch.lock", launcher="fusion-lab/launch.sh", needle="launch.lock", owner="fusion-lab"),
    "decision-evaluation": dict(path="decision-evaluation/locks/launch.lock", launcher="decision-evaluation/launch.sh", needle="launch.lock", owner="decision-evaluation"),
    "rehabilitation": dict(path="rehabilitation-lab/locks/launch.lock", launcher="rehabilitation-lab/launch.sh", needle="launch.lock", owner="rehabilitation-lab"),
    "promotion": dict(path="promotion-lab/locks/launch.lock", launcher="promotion-lab/launch.sh", needle="launch.lock", owner="promotion-lab"),
    "leverage": dict(path="leverage-lab/locks/launch.lock", launcher="leverage-lab/launch.sh", needle="launch.lock", owner="leverage-lab"),
    "correction-sandbox": dict(path="correction-shadow-f43e4ce/own.lock", launcher="correction-shadow-f43e4ce/run", needle="own.lock", owner="correction-shadow-f43e4ce"),
})
SANDBOX_DIR = "correction-shadow-f43e4ce"
# The sandbox's own tick is the only writer of promotion-sandbox. Its `run` script grants the shared production directories read-only (landlock), so it does not write fusion/rehabilitation/leverage;
# its lock is still held whenever one of those is migrated or aliased, so no sandbox reader opens a database mid-migration.
SANDBOX_SHARED = {"fusion", "rehabilitation", "leverage"}
COMPONENT_LOCKS = {"fusion": ["fusion"], "decision-evaluation": ["decision-evaluation"], "rehabilitation": ["rehabilitation"], "promotion": ["promotion"], "leverage": ["leverage"],
                   "promotion-sandbox": ["correction-sandbox"]}
ENGINE_LOCKS = {k: v["path"] for k, v in LOCK_CONTRACT["locks"].items() if k != "correction-sandbox"}   # retained name for callers and documents


def resolve_locks(root, components):
    """Deterministically ordered, verified lock files for the components about to migrate. Refuses (changing nothing) when a lock is absent, aliased, or not named by its launcher.
    Never creates a lock file: creating one would look like isolation without excluding the real writer."""
    keys = set()
    for n in components:
        keys.update(COMPONENT_LOCKS.get(n, []))
        if n in SANDBOX_SHARED:
            keys.add("correction-sandbox")
    out = []
    for k in sorted(keys):
        d = LOCK_CONTRACT["locks"][k]
        p = os.path.join(root, d["path"])
        if os.path.islink(p):
            raise SystemExit("refusing: lock %s (%s) is a symbolic link, so it may not be the launcher's lock" % (d["path"], k))
        if not os.path.isfile(p):
            raise SystemExit("refusing: lock %s for %s does not exist; it is not created here. Blocking component: %s (REQUIRES_UBUNTU_VERIFICATION)" % (d["path"], k, d["owner"]))
        if os.stat(p).st_nlink != 1:
            raise SystemExit("refusing: lock %s has extra hard links (alias); blocking component: %s" % (d["path"], d["owner"]))
        try:
            launcher_text = open(os.path.join(root, d["launcher"]), encoding="utf-8", errors="replace").read()
        except OSError:
            raise SystemExit("refusing: launcher %s of %s is missing, so the owner of %s is not established" % (d["launcher"], d["owner"], d["path"]))
        if d["needle"] not in launcher_text:
            raise SystemExit("refusing: launcher %s does not name %s; the lock owner is not established" % (d["launcher"], d["path"]))
        out.append(p)
    return out


STATE_DEFAULT = "jev-lab/releases/migration"


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def digest_json(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def ro(path):
    return sqlite3.connect("file:" + os.path.realpath(path).replace("\\", "/") + "?mode=ro", uri=True, timeout=5.0)


def schema_info(path):
    """Schema fingerprint (tables, indexes, triggers with their SQL), table row counts and integrity, read-only."""
    db = ro(path)
    try:
        objs = [list(r) for r in db.execute("SELECT type,name,tbl_name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name")]
        tables = [o[1] for o in objs if o[0] == "table"]
        counts = {t: db.execute('SELECT count(*) FROM "%s"' % t.replace('"', '""')).fetchone()[0] for t in tables}
        integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
        fk = db.execute("PRAGMA foreign_key_check").fetchall()
        return dict(fingerprint=digest_json(objs), tables=tables, triggers=[o[1] for o in objs if o[0] == "trigger"], indexes=[o[1] for o in objs if o[0] == "index"],
                    counts=counts, integrity=integrity, foreign_key_violations=len(fk))
    finally:
        db.close()


def migration_digests(src_root):
    base = os.path.join(src_root, "research", "ubuntu")
    return {c: digest_json([sha_file(os.path.join(base, f)) for f in files]) for c, files in MIGRATION_FILES.items()}


def release_integrity(src_root, authorize):
    """Returns (revision, mode). A clean Git checkout at exactly the authorised revision, or a packaged artifact whose every file matches its own manifest. Anything else is refused."""
    if not authorize or not re.fullmatch(r"[0-9a-f]{40}", authorize):
        raise SystemExit("refusing: --authorize must be the exact 40-hex release revision")
    if os.path.isdir(os.path.join(src_root, ".git")):
        rev = subprocess.run(["git", "-C", src_root, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", src_root, "status", "--porcelain", "--untracked-files=no"], capture_output=True, text=True).stdout.strip()
        if rev != authorize:
            raise SystemExit("refusing: the checkout is at %s, not the authorised %s" % (rev[:12], authorize[:12]))
        if dirty:
            raise SystemExit("refusing: the checkout has uncommitted modifications; the code that would run is not the approved release")
        return rev, "git"
    mpath = os.path.join(src_root, "manifest", "build-manifest.json")
    if not os.path.isfile(mpath):
        raise SystemExit("refusing: neither a Git checkout nor a packaged release (no manifest/build-manifest.json)")
    m = json.load(open(mpath, encoding="utf-8"))
    if m.get("revision") != authorize:
        raise SystemExit("refusing: the package is revision %s, not the authorised %s" % (str(m.get("revision"))[:12], authorize[:12]))
    for rel, want in m["artifacts"].items():
        if rel.startswith(("research/", "migrations/", "deployment/")):
            p = os.path.join(src_root, rel)
            if not os.path.isfile(p) or sha_file(p) != want["sha256"]:
                raise SystemExit("refusing: %s differs from the package manifest (stale or modified script)" % rel)
    return m["revision"], "package"


def discover_aliases(root, rows):
    """Databases under the correction sandbox that resolve to a registered production file (symlink, hard link, same device and inode)."""
    prod = {r["identity"][:2]: n for n, r in rows.items() if r.get("identity") and n != "promotion-sandbox"}
    found = []
    base = os.path.join(root, SANDBOX_DIR)
    for dirpath, dirs, files in os.walk(base):
        if dirpath[len(base):].count(os.sep) > 7:
            dirs[:] = []
            continue
        for f in files:
            if f.endswith((".db", ".sqlite", ".sqlite3")):
                ident = identity(os.path.join(dirpath, f))
                if ident and ident[:2] in prod:
                    found.append(dict(path=os.path.join(dirpath, f), resolves_to=ident[2], shared_with=prod[ident[:2]], kind="SHARED_WITH_PRODUCTION"))
    return found


@contextmanager
def exclusive(paths):
    """Holds a non-blocking exclusive flock on each existing file until the block ends. A missing or busy lock is a refusal (no isolation evidence)."""
    import fcntl
    fds = []
    try:
        for p in sorted(set(paths)):
            if not os.path.isfile(p):
                raise SystemExit("refusing: lock %s does not exist, so writer isolation cannot be established (REQUIRES_UBUNTU_VERIFICATION)" % p)
            fd = os.open(p, os.O_RDONLY)
            fds.append(fd)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise SystemExit("refusing: %s is held: an engine tick is running; retry after it ends" % p)
        yield
    finally:
        for fd in fds:
            os.close(fd)


def journal(state, row):
    os.makedirs(state, exist_ok=True)
    line = (json.dumps(dict(row, at=now_iso()), sort_keys=True, default=str, separators=(",", ":")) + "\n").encode()
    fd = os.open(os.path.join(state, "migration-journal.jsonl"), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o640)
    try:
        os.write(fd, line)
        os.fsync(fd)
    finally:
        os.close(fd)


def write_receipt(path, body):
    body = dict(body)
    body["receipt_digest"] = digest_json(body)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(body, f, indent=2, sort_keys=True, default=str)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return body


def load_receipt(path, kind):
    r = json.load(open(path, encoding="utf-8"))
    d = r.pop("receipt_digest", None)
    if d != digest_json(r) or r.get("receipt") != kind:
        raise SystemExit("refusing: %s is not an intact %s receipt" % (path, kind))
    return r


def plan_digest(revision, steps, mdig):
    return digest_json(dict(revision=revision, steps=[(s["component"], s["from_version"], s["to_version"]) for s in sorted(steps, key=lambda x: x["component"])], migrations={s["component"]: mdig.get(s["component"]) for s in steps}))


def snapshot(rows, out, revision, pdigest):
    """SQLite online backup of every existing registered database + a receipt with everything a restore or a preservation check needs."""
    if os.path.exists(out) and os.listdir(out):
        raise SystemExit("refusing: the backup directory must be new and empty")
    os.makedirs(out, exist_ok=True)
    items = {}
    for name, r in rows.items():
        if not r["exists"]:
            continue
        dst = os.path.join(out, name + ".sqlite")
        src = ro(r["path"])
        try:
            dest = sqlite3.connect(dst)
            try:
                src.backup(dest)                   # consistent with WAL; a raw copy of a live file is never used
            finally:
                dest.close()
        finally:
            src.close()
        info = schema_info(dst)
        if info["integrity"] != "ok" or info["foreign_key_violations"]:
            raise SystemExit("refusing: the backup of %s failed its integrity check" % name)
        items[name] = dict(original_path=r["path"], resolved_path=r["identity"][2], device=r["identity"][0], inode=r["identity"][1], source_version=r.get("version"),
                           backup_file=dst, backup_sha256=sha_file(dst), backup_size=os.path.getsize(dst), integrity=info["integrity"], schema_fingerprint=info["fingerprint"], row_counts=info["counts"])
    return write_receipt(os.path.join(out, "backup-receipt.json"), dict(receipt="backup", revision=revision, plan_digest=pdigest, taken_utc=now_iso(), items=items))


def run_migration(name, e, path, src_root, state, revision, from_version, target):
    """One authorised step. The session file is bound to the database's resolved path, its current and target versions and the release revision, expires in 15 minutes,
    and is removed in `finally`, so a failed step leaves no authorisation behind."""
    import json as _json
    token = secrets.token_hex(16)
    sess = os.path.join(state, "session-%s.token" % token[:8])
    fd = os.open(sess, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        _json.dump(dict(token=token, db=os.path.realpath(path), from_version=from_version, target=target, revision=revision, component=name, expires=time.time() + 900), f)
    env = dict(os.environ, JEV_MIGRATION_SESSION=token, JEV_MIGRATION_SESSION_FILE=sess)
    try:
        return apply_one(name, e, path, src_root, env)
    finally:
        try:
            os.unlink(sess)
        except OSError:
            pass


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


def apply_one(name, e, path, src_root, env):
    mod = os.path.join(src_root, "research", "ubuntu", e["module"])
    return subprocess.run([sys.executable, "-I", "-c", _SNIPPET.format(mod=mod, kind=e["kind"], path=path)], capture_output=True, text=True, timeout=600, env=env)


def cmd_rehearse(a, rows, src_root, state):
    if not a.copies or not a.authorize:
        raise SystemExit("--copies and --authorize are required")
    revision, mode = release_integrity(src_root, a.authorize)
    if problems(rows):
        raise SystemExit("resolve production inventory problems before rehearsal")
    prod = {(r["identity"][0], r["identity"][1]) for r in rows.values() if r["identity"]}
    steps = plan(rows)
    mdig = migration_digests(src_root)
    comps, seen = {}, set()
    with lock_file(os.path.join(state, "migration.lock")):
        for name, e in REGISTRY.items():
            if e["kind"] == "none":
                continue
            c = os.path.join(a.copies, name + ".sqlite")
            ident = identity(c)
            if ident is None or os.stat(c).st_nlink != 1 or os.path.islink(c):
                raise SystemExit("missing or linked rehearsal copy: " + name)
            if ident[:2] in prod or ident[:2] in seen:
                raise SystemExit("refusing: the rehearsal copy of %s shares a file with production or another copy" % name)
            seen.add(ident[:2])
            if version(c, e["mech"]) != rows[name]["version"]:
                raise SystemExit("wrong baseline for " + name)
            before = schema_info(c)
            st = next((x for x in steps if x["component"] == name), dict(from_version=rows[name]["version"], to_version=e["target"]))   # a component already at target has nothing pending
            res = run_migration(name, e, c, src_root, state, revision, st["from_version"], st["to_version"])
            after = schema_info(c)
            pres = {t: before["counts"][t] == after["counts"].get(t) for t in before["tables"]}
            ok = res.returncode == 0 and version(c, e["mech"]) == e["target"] and after["integrity"] == "ok" and not after["foreign_key_violations"] and all(pres.values())
            comps[name] = dict(baseline_version=rows[name]["version"], baseline_fingerprint=before["fingerprint"], result_version=version(c, e["mech"]), result_fingerprint=after["fingerprint"],
                               result_tables=after["tables"], result_triggers=after["triggers"], preserved_row_counts=pres, integrity=after["integrity"], succeeded=ok,
                               rollback_classification=ROLLBACK_CLASS.get(name, "UNKNOWN"), error=None if res.returncode == 0 else res.stderr[-400:])
            print(name, "rehearsal", "ok" if ok else "FAILED")
    rec = write_receipt(os.path.join(a.copies, "rehearsal-receipt.json"), dict(receipt="rehearsal", revision=revision, mode=mode, plan_digest=plan_digest(revision, steps, mdig), migrations=mdig, components=comps, created_utc=now_iso()))
    return 0 if all(c["succeeded"] for c in comps.values()) else 3


@contextmanager
def lock_file(path):
    import fcntl
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o640)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("refusing: another migration coordinator holds %s" % path)
        os.ftruncate(fd, 0)
        os.write(fd, json.dumps(dict(pid=os.getpid(), started=now_iso())).encode())
        yield
    finally:
        os.close(fd)


def cmd_apply(a, rows, src_root, state):
    if not (a.authorize and a.backup_receipt and a.rehearsal_receipt):
        raise SystemExit("--authorize, --backup-receipt and --rehearsal-receipt are mandatory")
    revision, mode = release_integrity(src_root, a.authorize)
    marker = os.path.join(state, "in-progress.json")
    mdig = migration_digests(src_root)
    with lock_file(os.path.join(state, "migration.lock")):
        if os.path.exists(marker):
            raise SystemExit("refusing: an earlier migration was interrupted (%s). Run `recover` first." % marker)
        selected = set(a.only.split(",")) if a.only else None
        pending0 = [s["component"] for s in plan(rows) if not selected or s["component"] in selected]
        locks = resolve_locks(a.root, pending0)
        with exclusive(locks):
            rows = gather(a.root, a.extra)                       # re-read every identity and version UNDER the locks
            aliases = discover_aliases(a.root, rows)
            if any(r.get("shared_with") for r in rows.values()):
                raise SystemExit("remove shared aliases from the migration set")
            p = problems(rows, selected)
            if p:
                print(json.dumps(dict(refused=True, problems=p), indent=2))
                return 2
            steps = [s for s in plan(rows) if not selected or s["component"] in selected]
            bk, rh = load_receipt(a.backup_receipt, "backup"), load_receipt(a.rehearsal_receipt, "rehearsal")
            pdig = plan_digest(revision, steps, mdig)
            if rh["revision"] != revision or bk["revision"] != revision:
                raise SystemExit("refusing: a receipt belongs to another release revision")
            if rh["migrations"] != {k: v for k, v in mdig.items()} and any(rh["migrations"].get(s["component"]) != mdig.get(s["component"]) for s in steps):
                raise SystemExit("refusing: the migration definitions changed since the rehearsal")
            for s in steps:
                c = rh["components"].get(s["component"])
                cur = schema_info(s["path"])
                if not c or not c["succeeded"] or c["baseline_version"] != s["from_version"] or c["result_version"] != s["to_version"]:
                    raise SystemExit("refusing: no successful rehearsal of %s from %s to %s" % (s["component"], s["from_version"], s["to_version"]))
                if c["baseline_fingerprint"] != cur["fingerprint"]:
                    raise SystemExit("refusing: the schema of %s differs from the rehearsed baseline; rehearse again (new rows alone would not cause this)" % s["component"])
                b = bk["items"].get(s["component"])
                if not b or (b["device"], b["inode"]) != tuple(rows[s["component"]]["identity"][:2]):
                    raise SystemExit("refusing: the backup receipt does not match the current identity of " + s["component"])
            migration_id = "%s-%s" % (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), revision[:8])
            keep = {s["component"]: rows[s["component"]] for s in steps}
            if "fusion" in keep:                                  # Fusion is the only writer of evaluator.db and its lock is held: back it up consistently with the final Fusion backup
                keep.update(gather_protected(a.root))
            final = snapshot(keep, os.path.join(state, "final-backup-" + migration_id), revision, pdig)   # consistent, AFTER isolation
            with open(marker, "w") as f:
                json.dump(dict(migration_id=migration_id, revision=revision, steps=steps, final_backup=final["receipt_digest"], started=now_iso()), f)
            journal(state, dict(event="MIGRATION_START", migration_id=migration_id, revision=revision, mode=mode, backup_receipt=bk["receipt_digest"], rehearsal_receipt=rh["receipt_digest"], final_backup=final["receipt_digest"], aliases=aliases))
            for s in steps:
                name = s["component"]
                e = REGISTRY[name]
                journal(state, dict(event="START", migration_id=migration_id, component=name, database=s["path"], previous_version=s["from_version"], migration_digest=mdig.get(name)))
                res = run_migration(name, e, s["path"], src_root, state, revision, s["from_version"], s["to_version"])
                now_v = version(s["path"], e["mech"])
                info = schema_info(s["path"])
                ok = res.returncode == 0 and now_v == e["target"] and info["fingerprint"] == rh["components"][name]["result_fingerprint"] and info["integrity"] == "ok" and not info["foreign_key_violations"]
                journal(state, dict(event="COMPLETE" if ok else "FAILED", migration_id=migration_id, component=name, resulting_version=now_v, error=None if res.returncode == 0 else res.stderr[-400:], recovery_state="NONE" if ok else "RECOVERY_REQUIRED"))
                print(name, "applied and verified" if ok else "FAILED (no automatic rollback; run recover)")
                if not ok:
                    return 3                      # the marker stays: a blind retry is refused
            os.unlink(marker)
            receipt = write_receipt(os.path.join(state, "migration-receipt-%s.json" % migration_id), dict(receipt="migration", migration_id=migration_id, revision=revision, steps=steps, final_backup=final["receipt_digest"], completed_utc=now_iso()))
            journal(state, dict(event="MIGRATION_COMPLETE", migration_id=migration_id, receipt=receipt["receipt_digest"]))
            print("migration", migration_id, "complete")
    return 0


def cmd_recover(a, rows, src_root, state):
    marker = os.path.join(state, "in-progress.json")
    if not os.path.exists(marker):
        print(json.dumps(dict(interrupted=False)))
        return 0
    m = json.load(open(marker))
    report = {}
    for s in m["steps"]:
        r = rows.get(s["component"], {})
        v = r.get("version")
        info = schema_info(r["path"]) if r.get("exists") else None
        report[s["component"]] = dict(version=v, baseline=s["from_version"], target=s["to_version"], consistent=isinstance(v, int) and v in (s["from_version"], s["to_version"]) and bool(info) and info["integrity"] == "ok")
    print(json.dumps(dict(interrupted=True, migration_id=m["migration_id"], components=report, final_backup_receipt_digest=m["final_backup"]), indent=2, default=str))
    if a.clear:
        release_integrity(src_root, a.authorize)
        if not all(c["consistent"] for c in report.values()):
            raise SystemExit("refusing to clear: a database is neither at its baseline nor at its target, or fails integrity. Restore from the final backup or repair by hand.")
        os.unlink(marker)
        journal(state, dict(event="RECOVERED", migration_id=m["migration_id"], components=report))
        print("marker cleared; a later `apply` must repeat its receipt checks")
    return 0


def cmd_verify(a, rows, src_root, state):
    bad = list(problems(rows, None))
    rh = load_receipt(a.rehearsal_receipt, "rehearsal") if a.rehearsal_receipt else None
    bk = load_receipt(a.backup_receipt, "backup") if a.backup_receipt else None
    for n, r in rows.items():
        if not r["exists"] or r["target"] is None:
            continue
        if r.get("version") != r["target"]:
            bad.append((n, "NOT_AT_TARGET", r.get("version")))
            continue
        info = schema_info(r["path"])
        if info["integrity"] != "ok" or info["foreign_key_violations"]:
            bad.append((n, "INTEGRITY", info["integrity"]))
        if rh and n in rh["components"] and rh["components"][n]["result_fingerprint"] != info["fingerprint"]:
            bad.append((n, "SCHEMA_DIFFERS_FROM_REHEARSAL", ""))
        if bk and n in bk["items"]:
            for t, c in bk["items"][n]["row_counts"].items():
                if t in info["counts"] and info["counts"][t] < c:
                    bad.append((n, "ROW_LOSS", "%s %s -> %s" % (t, c, info["counts"][t])))
    print(json.dumps(dict(ok=not bad, problems=bad), indent=2, default=str))
    return 0 if not bad else 2


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["inventory", "plan", "preflight", "backup", "rehearse", "apply", "verify", "recover", "rollback-plan"])
    ap.add_argument("--root", required=True)
    ap.add_argument("--state-dir")
    ap.add_argument("--extra", action="append", help="name=path of an additional database whose identity must be compared")
    ap.add_argument("--out")
    ap.add_argument("--copies")
    ap.add_argument("--authorize")
    ap.add_argument("--backup-receipt")
    ap.add_argument("--rehearsal-receipt")
    ap.add_argument("--only")
    ap.add_argument("--clear", action="store_true")
    a = ap.parse_args(argv)
    src_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    state = a.state_dir or os.path.join(a.root, STATE_DEFAULT)
    rows = gather(a.root, a.extra)
    selected = set(a.only.split(",")) if a.only else None
    if selected and not selected.issubset(REGISTRY):
        raise SystemExit("unknown component")
    if a.command == "inventory":
        prot = gather_protected(a.root)
        print(json.dumps(dict(databases=rows, protected_no_migration=prot, aliases=discover_aliases(a.root, dict(rows, **prot))), indent=2, default=str))
    elif a.command == "plan":
        steps = plan(rows)
        print(json.dumps(dict(steps=steps, total_applications=sum(s["applications"] for s in steps), problems=problems(rows)), indent=2))
    elif a.command == "preflight":
        p = problems(rows, selected)
        print(json.dumps(dict(ok=not p, problems=p), indent=2))
        return 0 if not p else 2
    elif a.command == "backup":
        if not a.out or not a.authorize:
            raise SystemExit("--out and --authorize are required")
        revision, _ = release_integrity(src_root, a.authorize)
        if problems(rows):
            raise SystemExit("resolve database inventory before backup")
        every = dict(rows)
        every.update(gather_protected(a.root))                 # protected, no-migration databases are backed up in the same receipt
        print(json.dumps(snapshot(every, a.out, revision, plan_digest(revision, plan(rows), migration_digests(src_root))), indent=2, default=str))
    elif a.command == "rehearse":
        return cmd_rehearse(a, rows, src_root, state)
    elif a.command == "apply":
        return cmd_apply(a, rows, src_root, state)
    elif a.command == "recover":
        return cmd_recover(a, rows, src_root, state)
    elif a.command == "verify":
        return cmd_verify(a, rows, src_root, state)
    elif a.command == "rollback-plan":
        print(json.dumps(dict(note="restore only from a verified backup, with every writer of that database stopped and its launch lock held; records written after the backup are lost unless exported first. Classification comes from reading the code, not from execution. Nothing is restored by this tool.",
                              databases=[dict(component=n, classification=ROLLBACK_CLASS.get(n, "UNKNOWN"), version_now=r.get("version")) for n, r in rows.items() if r["exists"]]), indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
