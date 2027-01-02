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

Roots kept apart (never substituted for one another):
  SOURCE_ROOT / PACKAGE_ROOT   the candidate release (a Git checkout or an unpacked package): supplies migration code and the release identity. Its launch.sh files are NOT evidence of what is installed.
  INSTALLATION_ROOT (--root)   the service account's home: holds <engine>/current -> releases/<version>, locks/, state/. Launcher and lock resolution use only this root.
  REHEARSAL_ROOT (--copies)    restored COPIES of databases; never production.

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
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import contextmanager

# Where the coordinator keeps its own state (lock, in-progress marker, journal, authorisations, final backups) when --state-dir is not given: under the installation root, never inside an engine directory.
STATE_DEFAULT = "migration-state"

# component -> (relative database path under --root, version mechanism, target version, owner/writer, module directory under research/ubuntu, import line to obtain migrate)
# `target` is the highest migration the release source defines (read from each database module's MIGRATIONS).
# THE authoritative migration order (plan, rehearsal, apply, receipts, journal and recovery all follow it; REGISTRY lists the migrating components in exactly this order and the assertion below enforces it).
#   1. decision-evaluation, 2. leverage   independent of every other database and of each other (neither reads, and neither is read by, another migrated schema); any fixed order is safe, this one is kept.
#   3. rehabilitation                      before everything that reads specialist feedback (Promotion, Fusion).
#   4. promotion-sandbox                   the correction sandbox's copy of the Promotion database, migrated before production Promotion so a fault is met on the copy first.
#   5. promotion                           after Rehabilitation; Promotion reads Fusion and the others read-only and writes only its own database.
#   6. fusion                              last, so that everything it reads has reached its target before its own tables and switches exist.
MIGRATION_ORDER = ("decision-evaluation", "leverage", "rehabilitation", "promotion-sandbox", "promotion", "fusion")
REGISTRY = {
    "decision-evaluation": dict(path="decision-evaluation/state/evaluation.db", mech="schema_migrations", target=4, owner="decision-evaluation", module="decision-evaluation", kind="de"),
    "leverage": dict(path="leverage-lab/state/leverage.db", mech="schema_migrations", target=2, owner="leverage-lab", module="leverage-lab", kind="leverage"),
    "rehabilitation": dict(path="rehabilitation-lab/state/rehabilitation.db", mech="user_version", target=4, owner="rehabilitation-lab", module="rehabilitation-lab", kind="rehab"),
    "promotion-sandbox": dict(path="correction-shadow-f43e4ce/sandbox/promotion-lab/state/promotion.db", mech="schema_migrations", target=8, owner="promotion-lab", module="promotion-lab", kind="promotion"),
    "promotion": dict(path="promotion-lab/state/promotion.db", mech="schema_migrations", target=8, owner="promotion-lab", module="promotion-lab", kind="promotion"),
    "fusion": dict(path="fusion-lab/state/fusion.db", mech="schema_migrations", target=8, owner="fusion-lab", module="fusion-lab", kind="fusion"),
    "weighting": dict(path="weighting-lab/state/weighting.db", mech="user_version", target=2, owner="weighting-lab", module="weighting-lab", kind="none"),
    "risk": dict(path="risk-lab/state/risk.db", mech="user_version", target=1, owner="risk-lab", module="risk-lab", kind="none"),
    "execution": dict(path="execution-lab/state/execution.db", mech="user_version", target=1, owner="execution-lab", module="execution-lab", kind="none"),
    "regime": dict(path="regime-lab/state/regime.db", mech="schema_migrations", target=1, owner="regime-lab", module="regime-lab", kind="none"),
    "replay": dict(path="replay-lab/state/replay.db", mech="schema_migrations", target=1, owner="replay-lab", module="replay-lab", kind="none"),
    "economics": dict(path="economics-lab/state/economics.db", mech="eco_meta", target=1, owner="economics-lab", module="economics-lab", kind="none"),
}
assert [n for n, e in REGISTRY.items() if e["kind"] != "none"] == list(MIGRATION_ORDER), "REGISTRY must list the migrating components in MIGRATION_ORDER"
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
    rank = {n: i for i, n in enumerate(MIGRATION_ORDER)}
    return sorted(steps, key=lambda x: rank.get(x["component"], len(rank)))          # the one authoritative order, whatever order `rows` arrived in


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
LOCK_CONTRACT = dict(version=2, locks={
    "fusion": dict(path="fusion-lab/locks/launch.lock", launcher="fusion-lab/current/launch.sh", engine_dir="fusion-lab", release_pointer=True, lock_re=r"locks/launch\.lock", owner="fusion-lab"),
    "decision-evaluation": dict(path="decision-evaluation/locks/launch.lock", launcher="decision-evaluation/current/launch.sh", engine_dir="decision-evaluation", release_pointer=True, lock_re=r"locks/launch\.lock", owner="decision-evaluation"),
    "rehabilitation": dict(path="rehabilitation-lab/locks/launch.lock", launcher="rehabilitation-lab/current/launch.sh", engine_dir="rehabilitation-lab", release_pointer=True, lock_re=r"locks/launch\.lock", owner="rehabilitation-lab"),
    "promotion": dict(path="promotion-lab/locks/launch.lock", launcher="promotion-lab/current/launch.sh", engine_dir="promotion-lab", release_pointer=True, lock_re=r"locks/launch\.lock", owner="promotion-lab"),
    "leverage": dict(path="leverage-lab/locks/launch.lock", launcher="leverage-lab/current/launch.sh", engine_dir="leverage-lab", release_pointer=True, lock_re=r"locks/launch\.lock", owner="leverage-lab"),
    "correction-sandbox": dict(path="correction-shadow-f43e4ce/own.lock", launcher="correction-shadow-f43e4ce/run", engine_dir="correction-shadow-f43e4ce", release_pointer=False, lock_re=r"own\.lock", owner="correction-shadow-f43e4ce"),
})
# Ubuntu observations supplied by Codex (read-only, 2027-01-01): the five engine launchers are installed at <engine>/current/launch.sh (current -> releases/<version>); repository paths such as
# fusion-lab/launch.sh do not exist there. The launchers take the lock with `exec N>"$root/locks/launch.lock"` followed by `flock -n N` (fd 8; Rehabilitation fd 9); the sandbox `run` uses `exec 8>own.lock; flock -n 8`.
SANDBOX_DIR = "correction-shadow-f43e4ce"
# The sandbox's own tick is the only writer of promotion-sandbox. Its `run` script grants the shared production directories read-only (landlock), so it does not write fusion/rehabilitation/leverage;
# its lock is still held whenever one of those is migrated or aliased, so no sandbox reader opens a database mid-migration.
SANDBOX_SHARED = {"fusion", "rehabilitation", "leverage"}
COMPONENT_LOCKS = {"fusion": ["fusion"], "decision-evaluation": ["decision-evaluation"], "rehabilitation": ["rehabilitation"], "promotion": ["promotion"], "leverage": ["leverage"],
                   "promotion-sandbox": ["correction-sandbox"]}
ENGINE_LOCKS = {k: v["path"] for k, v in LOCK_CONTRACT["locks"].items() if k != "correction-sandbox"}   # retained name for callers and documents


def takes_lock(text, lock_re):
    """True only for the real acquisition pattern: `exec N>...<lock>` followed by `flock -n N` on the same descriptor, outside comments. A lock name in a comment or an echo proves nothing."""
    code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    for m in re.finditer(r'^\s*exec\s+(\d+)>\s*"?[^\s"]*?' + lock_re + r'"?\s*$', code, re.M):
        if re.search(r"^\s*flock\s+-n\s+" + m.group(1) + r"\b", code[m.end():], re.M):
            return True
    return False


def _within(child, parent):
    try:
        return os.path.commonpath([child, parent]) == parent and child != parent
    except ValueError:
        return False


def resolve_launcher(root, d):
    """Resolves the INSTALLED launcher under INSTALLATION_ROOT (never the repository copy). A `current` release pointer must be a symbolic link whose real target is a directory below
    <engine>/releases/; a missing, broken or escaping pointer is refused. Returns (real launcher path, identity dict)."""
    base = os.path.realpath(root)
    if d["release_pointer"]:
        cur = os.path.join(root, d["engine_dir"], "current")
        if not os.path.islink(cur):
            raise SystemExit("refusing: %s is not a release pointer (symbolic link); the installed launcher cannot be established (blocking component: %s)" % (os.path.join(d["engine_dir"], "current"), d["owner"]))
        target = os.path.realpath(cur)
        if not os.path.isdir(target):
            raise SystemExit("refusing: the release pointer of %s is broken" % d["owner"])
        releases = os.path.realpath(os.path.join(root, d["engine_dir"], "releases"))
        if not _within(target, releases):
            raise SystemExit("refusing: the release pointer of %s resolves outside %s/releases" % (d["owner"], d["engine_dir"]))
        launcher = os.path.join(target, "launch.sh")
        ident = dict(current_target=os.path.relpath(target, base))
    else:
        launcher = os.path.join(root, d["launcher"])
        if os.path.islink(launcher):
            raise SystemExit("refusing: launcher %s is a symbolic link" % d["launcher"])
        ident = dict(current_target=None)
    real = os.path.realpath(launcher)
    bound = os.path.realpath(os.path.join(root, d["engine_dir"]))
    if not os.path.isfile(real) or not _within(real, bound):
        raise SystemExit("refusing: the installed launcher %s of %s is missing or outside its installation (no fallback to the repository copy)" % (d["launcher"], d["owner"]))
    ident.update(launcher=os.path.relpath(real, base), launcher_sha256=sha_file(real))
    return real, ident


def resolve_locks(root, components):
    """Deterministically ordered, verified writer isolation for the components about to migrate. Each entry: {key, lock, identity}. Refuses (changing nothing) when a lock is absent, a symbolic link or
    hard-linked, when the installed launcher is missing or not reached through its release pointer, or when the launcher does not really acquire that lock. Never creates a lock file.
    A release-directory symlink (the `current` pointer) is legitimate; a lock-file symlink is not."""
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
        real, ident = resolve_launcher(root, d)
        text = read_text(real, errors="replace")
        if not takes_lock(text, d["lock_re"]):
            raise SystemExit("refusing: launcher %s of %s does not visibly acquire %s (exec N>lock followed by flock -n N); the lock owner is not established" % (d["launcher"], d["owner"], d["path"]))
        st = os.stat(p)
        ident.update(lock=d["path"], lock_device=st.st_dev, lock_inode=st.st_ino)
        out.append(dict(key=k, lock=p, identity=ident))
    return out


def assert_launchers_unchanged(root, components, before):
    """A release swap, a replaced launcher or a replaced lock file during the protected operation invalidates the isolation that was established."""
    now_ = resolve_locks(root, components)
    if [(x["key"], x["identity"]) for x in now_] != [(x["key"], x["identity"]) for x in before]:
        raise SystemExit("refusing: an installed launcher, release pointer or lock changed during the protected operation; isolation must be established again")



def read_text(path, **kw):
    with open(path, encoding=kw.pop("encoding", "utf-8"), **kw) as f:
        return f.read()


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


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


# Migration-bookkeeping tables: append-only by design. A migration is EXPECTED to add rows here and must never change or remove an earlier one.
METADATA_TABLES = {"schema_migrations", "eco_meta"}
# Declared, legitimate row additions to non-metadata tables, as {component: {table: max_added_rows}}. Empty by default: any other added row is reported, never silently accepted.
DECLARED_ADDITIONS = {}


def _bag(db, table, cols):
    q = '"%s"' % table.replace('"', '""')
    bag = {}
    for row in db.execute("SELECT %s FROM %s" % (",".join('"%s"' % c.replace('"', '""') for c in cols), q)):
        h = hashlib.sha256(json.dumps(list(row), default=repr, separators=(",", ":")).encode()).hexdigest()
        bag[h] = bag.get(h, 0) + 1
    return bag


def _columns(db, table):
    return [r[1] for r in db.execute('PRAGMA table_info("%s")' % table.replace('"', '""'))]


def table_checksum(bag):
    """One order-independent digest of a table's row multiset (the per-row digests, sorted, with multiplicities)."""
    return digest_json(sorted([h, n] for h, n in bag.items()))


def preservation_problems(component, before_path, after_path, declared=None, expected_versions=None, report=None):
    """Compares a database before and after migration, read-only. Research data must be preserved exactly: every earlier row still present with identical content, judged on the columns
    that existed before. Added columns are allowed; added rows outside migration metadata are not unless declared.
    Migration metadata is held to an exact expectation: schema_migrations may gain EXACTLY the rows for expected_versions (when given), each once, and no other metadata table may gain rows unless
    declared. An unexpected, missing or duplicated metadata insertion fails. report, when a dict, receives per-table before/after checksums for the receipt.
    Returns [(table, reason, detail)]; empty means preserved."""
    declared = declared if declared is not None else DECLARED_ADDITIONS.get(component, {})
    b, a = ro(before_path), ro(after_path)
    bad = []
    try:
        atables = {r[0] for r in a.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for t in [r[0] for r in b.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]:
            if t not in atables:
                bad.append((t, "TABLE_LOST", ""))
                continue
            cols, acols = _columns(b, t), _columns(a, t)
            gone = [c for c in cols if c not in acols]
            if gone:
                bad.append((t, "COLUMN_LOST", ",".join(gone)))
                continue
            bb, ab = _bag(b, t, cols), _bag(a, t, cols)
            if report is not None:
                report[t] = dict(before_sha256=table_checksum(bb), after_sha256=table_checksum(ab), before_rows=sum(bb.values()), after_rows=sum(ab.values()))
            lost = sum(max(0, n - ab.get(h, 0)) for h, n in bb.items())
            if lost:
                bad.append((t, "ROWS_LOST_OR_CHANGED", "%d earlier row(s) no longer present unchanged" % lost))
            added = max(0, sum(ab.values()) - sum(bb.values()))   # a changed row is already reported as lost; only net growth counts as added
            if t == "schema_migrations" and expected_versions is not None:
                have = [r[0] for r in a.execute("SELECT version FROM schema_migrations ORDER BY version")]
                prior = {r[0] for r in b.execute("SELECT version FROM schema_migrations")}
                new = [v for v in have if v not in prior]
                want = sorted(expected_versions)
                if len(have) != len(set(have)):
                    bad.append((t, "DUPLICATE_MIGRATION_ID", str(have)))
                if new != want:
                    unexpected = sorted(set(new) - set(want))
                    missing = sorted(set(want) - set(new))
                    if unexpected:
                        bad.append((t, "UNEXPECTED_METADATA_INSERTION", "versions %s" % unexpected))
                    if missing:
                        bad.append((t, "EXPECTED_MIGRATION_NOT_RECORDED", "versions %s" % missing))
            elif added > 0 and (t not in METADATA_TABLES or t != "schema_migrations") and added > declared.get(t, 0):
                bad.append((t, "UNDECLARED_ROWS_ADDED" if t not in METADATA_TABLES else "UNEXPECTED_METADATA_INSERTION", "%d row(s)" % added))
    finally:
        b.close()
        a.close()
    return bad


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
    m = read_json(mpath)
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
    fsync_dir(os.path.dirname(os.path.abspath(path)))
    return body


def fsync_dir(d):
    """Makes a rename or an unlink durable. Best effort only where a platform cannot open a directory."""
    try:
        fd = os.open(d, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def load_receipt(path, kind):
    """Returns a receipt that is intact and of the expected kind. The digest is verified over the body WITHOUT `receipt_digest` and then restored on the returned dictionary: `apply` records the
    verified digests of the backup and rehearsal receipts in its journal, so a caller must be able to read them. A missing or mismatching digest, or another kind, is refused."""
    r = read_json(path)
    d = r.pop("receipt_digest", None)
    if not isinstance(d, str) or d != digest_json(r) or r.get("receipt") != kind:
        raise SystemExit("refusing: %s is not an intact %s receipt" % (path, kind))
    r["receipt_digest"] = d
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


AUTH_TTL = 900          # seconds a single step's authorisation lives; the coordinator also deletes it when the step ends, whatever the outcome


def release_identity(src_root, mode):
    """The identity the engines are told to trust: the package IDENTITY digest (package mode) or the Git tree hash of the verified clean checkout (git mode). Computed after release_integrity()."""
    if mode == "package":
        return read_text(os.path.join(src_root, "manifest", "IDENTITY")).strip()
    return subprocess.run(["git", "-C", src_root, "rev-parse", "HEAD^{tree}"], capture_output=True, text=True, check=True).stdout.strip()


def _write_new(path, raw):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)       # exclusive: never overwrites another operation's file
    with os.fdopen(fd, "wb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())


def create_authorization(state, component, db_path, from_version, target, revision, package_identity, mode, module_file, migration_id, purpose):
    """Creates ONE step's authorisation, as two files plus a journal record, and returns (environment additions, files to delete).
      context-<id>.json  revision, package identity, the sha256 of the migration source file, and the database identity (path, device, inode, owner uid, from/target versions) for this component only;
      session-<id>.json  a random token, the same bindings, and the sha256 of the context file; the environment carries only the token and the session path;
      journal            an append-only STEP_AUTHORIZED record naming the context digest, written before the session exists.
    An engine accepts a migration only when all three agree with each other, with its own source file and with the database it is about to change (see _pending_guard). The revision is never trusted
    because it is present: it must equal the revision in the journaled context, which exists only if this coordinator verified the release (release_integrity) first.
    This guards against accidental and unsupported invocation; it cannot stop an operator who can write the state directory or edit SQLite directly."""
    import json as _json
    if purpose not in ("apply", "rehearse"):
        raise SystemExit("refusing: unknown authorisation purpose")
    if not re.fullmatch(r"[0-9a-f]{40}", revision or "") or not package_identity or mode not in ("git", "package"):
        raise SystemExit("refusing: no verified release identity to authorise against")
    real = os.path.realpath(db_path)
    st = os.stat(real)
    os.makedirs(state, mode=0o700, exist_ok=True)
    sid, token, exp = secrets.token_hex(8), secrets.token_hex(16), time.time() + AUTH_TTL
    ctx = dict(kind="migration-context", format=1, migration_id=migration_id, purpose=purpose, revision=revision, package_identity=package_identity, mode=mode, created=time.time(), expires=exp,
               module_sha256={component: sha_file(module_file)},
               databases={component: dict(path=real, device=st.st_dev, inode=st.st_ino, uid=st.st_uid, from_version=from_version, target=target)})
    raw = _json.dumps(ctx, sort_keys=True).encode()
    csha = hashlib.sha256(raw).hexdigest()
    cpath, spath = os.path.join(state, "context-%s.json" % sid), os.path.join(state, "session-%s.json" % sid)
    files = [cpath]
    try:
        _write_new(cpath, raw)
        journal(state, dict(event="STEP_AUTHORIZED", migration_id=migration_id, component=component, revision=revision, package_identity=package_identity, purpose=purpose, context_sha256=csha))
        sess = dict(format=1, token=token, session_id=sid, component=component, db=real, from_version=from_version, target=target, revision=revision, package_identity=package_identity,
                    context_file=os.path.basename(cpath), context_sha256=csha, expires=exp)
        _write_new(spath, _json.dumps(sess, sort_keys=True).encode())
        files.append(spath)
    except BaseException:
        discard(files)
        raise
    return dict(JEV_MIGRATION_SESSION=token, JEV_MIGRATION_SESSION_FILE=spath), files


def discard(files):
    for f in files:
        try:
            os.unlink(f)
        except OSError:
            pass


def sweep_authorizations(state, everything=False):
    """Removes expired (or, for recovery, all) authorisation files left by an interrupted operation so they can never authorise a later, unrelated engine start."""
    for f in glob.glob(os.path.join(state, "session-*.json")) + glob.glob(os.path.join(state, "context-*.json")) + glob.glob(os.path.join(state, "session-*.token")):
        try:
            if everything or time.time() - os.path.getmtime(f) > AUTH_TTL + 60:
                os.unlink(f)
        except OSError:
            pass


def run_migration(name, e, path, src_root, state, revision, from_version, target, mode, package_identity, migration_id, purpose):
    """One authorised step. The authorisation is deleted in `finally`, so a failed or interrupted step leaves nothing that an engine start could use."""
    module_file = os.path.join(src_root, "research", "ubuntu", MIGRATION_FILES[name][0])
    add, files = create_authorization(state, name, path, from_version, target, revision, package_identity, mode, module_file, migration_id, purpose)
    try:
        return apply_one(name, e, path, src_root, dict(os.environ, **add))
    finally:
        discard(files)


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
    rid = release_identity(src_root, mode)
    sweep_authorizations(state)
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
            pre_copy = c + ".preimage"               # comparison image of the untouched copy, removed afterwards
            shutil.copyfile(c, pre_copy)
            st = next((x for x in steps if x["component"] == name), dict(from_version=rows[name]["version"], to_version=e["target"]))   # a component already at target has nothing pending
            res = run_migration(name, e, c, src_root, state, revision, st["from_version"], st["to_version"], mode, rid, "rehearse-%s-%s" % (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), name), "rehearse")
            after = schema_info(c)
            try:
                pres_report = {}
                exp = list(range(st["from_version"] + 1, st["to_version"] + 1)) if e["mech"] == "schema_migrations" else None
                pbad = preservation_problems(name, pre_copy, c, expected_versions=exp, report=pres_report)
            finally:
                os.remove(pre_copy)
            pres = {t: not any(x[0] == t for x in pbad) for t in before["tables"]}
            ok = res.returncode == 0 and version(c, e["mech"]) == e["target"] and after["integrity"] == "ok" and not after["foreign_key_violations"] and all(pres.values())
            comps[name] = dict(baseline_version=rows[name]["version"], baseline_fingerprint=before["fingerprint"], result_version=version(c, e["mech"]), result_fingerprint=after["fingerprint"],
                               result_tables=after["tables"], result_triggers=after["triggers"], preserved_row_counts=pres, integrity=after["integrity"], succeeded=ok,
                               rollback_classification=ROLLBACK_CLASS.get(name, "UNKNOWN"), preservation_problems=pbad, table_checksums=pres_report, expected_migrations=exp, error=None if res.returncode == 0 else res.stderr[-400:])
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


def verify_applied(name, e, step, backup_file):
    """The protected-record verification shared by `rehearse` and `apply`: the migrated database against the consistent pre-migration backup, with the exact expected migration ids."""
    exp = list(range(step["from_version"] + 1, step["to_version"] + 1)) if e["mech"] == "schema_migrations" else None
    rep = {}
    return preservation_problems(name, backup_file, step["path"], expected_versions=exp, report=rep), rep, exp


def cmd_apply(a, rows, src_root, state):
    if not (a.authorize and a.backup_receipt and a.rehearsal_receipt):
        raise SystemExit("--authorize, --backup-receipt and --rehearsal-receipt are mandatory")
    revision, mode = release_integrity(src_root, a.authorize)
    rid = release_identity(src_root, mode)
    guard_deployment_journal(a)
    sweep_authorizations(state)
    marker = os.path.join(state, "in-progress.json")
    mdig = migration_digests(src_root)
    with lock_file(os.path.join(state, "migration.lock")):
        if os.path.exists(marker):
            raise SystemExit("refusing: an earlier migration was interrupted (%s). Run `recover` first." % marker)
        selected = set(a.only.split(",")) if a.only else None
        pending0 = [s["component"] for s in plan(rows) if not selected or s["component"] in selected]
        launch = resolve_locks(a.root, pending0)                 # INSTALLATION_ROOT only: the candidate's own launch.sh is never evidence
        locks = [x["lock"] for x in launch]
        with exclusive(locks):
            assert_launchers_unchanged(a.root, pending0, launch)    # re-established under the locks: a release swap between resolution and locking is refused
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
            migration_id = "%s-%s-%s" % (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), revision[:8], secrets.token_hex(3))   # unique even for two attempts in one second: a retry never reuses a backup directory
            keep = {s["component"]: rows[s["component"]] for s in steps}
            if "fusion" in keep:                                  # Fusion is the only writer of evaluator.db and its lock is held: back it up consistently with the final Fusion backup
                keep.update(gather_protected(a.root))
            final = snapshot(keep, os.path.join(state, "final-backup-" + migration_id), revision, pdig)   # consistent, AFTER isolation
            preserved = {}
            with open(marker, "w") as f:
                json.dump(dict(migration_id=migration_id, revision=revision, steps=steps, final_backup=final["receipt_digest"], started=now_iso()), f)
            journal(state, dict(event="MIGRATION_START", migration_id=migration_id, revision=revision, mode=mode, package_identity=rid, launchers=[x["identity"] for x in launch], backup_receipt=bk["receipt_digest"], rehearsal_receipt=rh["receipt_digest"], final_backup=final["receipt_digest"], aliases=aliases))
            for s in steps:
                name = s["component"]
                e = REGISTRY[name]
                journal(state, dict(event="START", migration_id=migration_id, component=name, database=s["path"], previous_version=s["from_version"], migration_digest=mdig.get(name)))
                assert_launchers_unchanged(a.root, pending0, launch)
                res = run_migration(name, e, s["path"], src_root, state, revision, s["from_version"], s["to_version"], mode, rid, migration_id, "apply")
                now_v = version(s["path"], e["mech"])
                info = schema_info(s["path"])
                ok = res.returncode == 0 and now_v == e["target"] and info["fingerprint"] == rh["components"][name]["result_fingerprint"] and info["integrity"] == "ok" and not info["foreign_key_violations"]
                # The same protected-record verification as `rehearse`, against the FINAL consistent pre-migration backup taken under the locks. A success is never recorded without it.
                pbad, rep = [], {}
                if ok:
                    pbad, rep, exp = verify_applied(name, e, s, final["items"][name]["backup_file"])
                    ok = not pbad
                    preserved[name] = dict(problems=pbad, table_checksums=rep, expected_migrations=exp)
                journal(state, dict(event="COMPLETE" if ok else "FAILED", migration_id=migration_id, component=name, resulting_version=now_v, error=None if res.returncode == 0 else res.stderr[-400:],
                                    preservation_problems=pbad, recovery_state="NONE" if ok else "RECOVERY_REQUIRED"))
                print(name, "applied and verified" if ok else ("FAILED preservation verification (no automatic rollback; run recover)" if pbad else "FAILED (no automatic rollback; run recover)"))
                if not ok:
                    return 3                      # the marker stays: a blind retry is refused; activation must not proceed (see `verify`)
            # Data that was not migrated but was backed up with it (evaluator.db under Fusion's lock) must be byte-for-byte content-identical, including no added rows.
            for pname in [k for k in keep if k not in {x["component"] for x in steps}]:
                pbad = preservation_problems(pname, final["items"][pname]["backup_file"], keep[pname]["path"], declared={}, expected_versions=None)
                preserved[pname] = dict(problems=pbad)
                if pbad:
                    journal(state, dict(event="FAILED", migration_id=migration_id, component=pname, preservation_problems=pbad, recovery_state="RECOVERY_REQUIRED"))
                    print(pname, "FAILED protected-data verification (run recover)")
                    return 3
            # Completion evidence is made durable and verified BEFORE the marker is removed: the marker is the last thing to go, so no interruption can leave a finished migration with neither a marker nor a receipt.
            rpath = os.path.join(state, "migration-receipt-%s.json" % migration_id)
            receipt = write_receipt(rpath, dict(receipt="migration", migration_id=migration_id, revision=revision, steps=steps, final_backup=final["receipt_digest"], preservation=preserved, completed_utc=now_iso()))
            if load_receipt(rpath, "migration")["receipt_digest"] != receipt["receipt_digest"]:
                raise SystemExit("refusing to clear the marker: the migration receipt did not read back intact")
            journal(state, dict(event="MIGRATION_COMPLETE", migration_id=migration_id, receipt=receipt["receipt_digest"]))
            if not completion_recorded(state, migration_id):
                raise SystemExit("refusing to clear the marker: the completion event did not read back from the journal")
            os.unlink(marker)
            fsync_dir(state)
            print("migration", migration_id, "complete")
    return 0


DEPLOYMENT_UNFINISHED = {"ACTIVATING", "VERIFYING", "RECEIPT_PENDING", "ROLLBACK_REQUIRED", "ROLLING_BACK", "MANUAL_RECOVERY_REQUIRED"}


def guard_deployment_journal(a):
    """Uses the existing deployment journal (deploy/deployment_state.py) as the protection against a concurrent release swap: no migration while an activation or rollback is unfinished."""
    j = getattr(a, "deployment_journal", None)
    if not j or not os.path.isfile(j):
        return
    last = None
    for line in read_bytes(j).split(b"\n"):
        try:
            last = json.loads(line)
        except ValueError:
            continue
    if last and last.get("state") in DEPLOYMENT_UNFINISHED:
        raise SystemExit("refusing: the deployment journal says %s for %s; an activation or rollback is unfinished" % (last["state"], last.get("release_id")))


def guard_consistency(src_root):
    """The five engine databases carry one identical copy of _pending_guard (each engine is packaged and run independently, so there is no shared import). A difference is a defect."""
    base = os.path.join(src_root, "research", "ubuntu")
    texts = {}
    for f in sorted({v[0] for v in MIGRATION_FILES.values()}):
        t = read_text(os.path.join(base, f))
        i = t.find("def _pending_guard")
        j = t.find("\n\n\ndef ", i)
        texts[f] = t[i:j] if i >= 0 and j > i else None
    return [] if len(set(texts.values())) == 1 and None not in texts.values() else sorted(f for f, v in texts.items())


def completion_recorded(state, migration_id):
    """True when the journal holds a MIGRATION_COMPLETE event for this migration."""
    p = os.path.join(state, "migration-journal.jsonl")
    if not os.path.isfile(p):
        return False
    for line in read_bytes(p).split(b"\n"):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("event") == "MIGRATION_COMPLETE" and e.get("migration_id") == migration_id:
            return True
    return False


def finished_receipt(state, migration_id):
    """The verified migration receipt of a migration that finished (it is written only after every preservation check passed), or None."""
    rp = os.path.join(state, "migration-receipt-%s.json" % migration_id)
    if not os.path.isfile(rp):
        return None
    try:
        return load_receipt(rp, "migration")
    except SystemExit:
        return None


def cmd_recover(a, rows, src_root, state):
    marker = os.path.join(state, "in-progress.json")
    if not os.path.exists(marker):
        print(json.dumps(dict(interrupted=False)))
        return 0
    m = read_json(marker)
    done = finished_receipt(state, m["migration_id"])
    if done is not None:
        # The migration finished and its receipt is intact; only the marker (and possibly the journal line) is missing. The receipt proves the preservation checks passed at the time, and the engines may
        # legitimately have written since, so the databases are held only to "at target and intact", never compared with the backup again.
        report = {}
        for s in m["steps"]:
            r = rows.get(s["component"], {})
            info = schema_info(r["path"]) if r.get("exists") else None
            report[s["component"]] = dict(version=r.get("version"), baseline=s["from_version"], target=s["to_version"], consistent=r.get("version") == s["to_version"] and bool(info) and info["integrity"] == "ok", preservation_problems=[])
        print(json.dumps(dict(interrupted=True, completed=True, completion_journalled=completion_recorded(state, m["migration_id"]), receipt=done["receipt_digest"], migration_id=m["migration_id"], components=report), indent=2, default=str))
        if a.clear:
            release_integrity(src_root, a.authorize)
            if not all(c["consistent"] for c in report.values()):
                raise SystemExit("refusing to clear: a database is not at its target or fails integrity although a completion receipt exists. Investigate before clearing.")
            if not completion_recorded(state, m["migration_id"]):
                journal(state, dict(event="MIGRATION_COMPLETE", migration_id=m["migration_id"], receipt=done["receipt_digest"], recovered=True))
            journal(state, dict(event="RECOVERED", migration_id=m["migration_id"], completed=True, components=report))
            os.unlink(marker)
            fsync_dir(state)
            sweep_authorizations(state, everything=True)
            print("marker cleared; the migration had completed")
        return 0
    report = {}
    for s in m["steps"]:
        r = rows.get(s["component"], {})
        v = r.get("version")
        info = schema_info(r["path"]) if r.get("exists") else None
        consistent = isinstance(v, int) and v in (s["from_version"], s["to_version"]) and bool(info) and info["integrity"] == "ok"
        pbad = []
        bk_file = os.path.join(state, "final-backup-" + m["migration_id"], s["component"] + ".sqlite")
        if consistent and v == s["to_version"] and s["to_version"] != s["from_version"]:
            # A database at its target version is NOT thereby intact: its research data must still equal the final pre-migration backup, or it may not be cleared.
            if not os.path.isfile(bk_file):
                pbad = [(s["component"], "FINAL_BACKUP_MISSING", bk_file)]
            else:
                e = REGISTRY[s["component"]]
                exp = list(range(s["from_version"] + 1, s["to_version"] + 1)) if e["mech"] == "schema_migrations" else None
                pbad = preservation_problems(s["component"], bk_file, r["path"], expected_versions=exp)
            consistent = consistent and not pbad
        report[s["component"]] = dict(version=v, baseline=s["from_version"], target=s["to_version"], consistent=consistent, preservation_problems=pbad)
    print(json.dumps(dict(interrupted=True, migration_id=m["migration_id"], components=report, final_backup_receipt_digest=m["final_backup"]), indent=2, default=str))
    if a.clear:
        release_integrity(src_root, a.authorize)
        if not all(c["consistent"] for c in report.values()):
            raise SystemExit("refusing to clear: a database is neither at its baseline nor at its target, or fails integrity. Restore from the final backup or repair by hand.")
        journal(state, dict(event="RECOVERED", migration_id=m["migration_id"], components=report))      # the record first, the marker last: an interruption here leaves a marker that recovery can clear again
        sweep_authorizations(state, everything=True)
        os.unlink(marker)
        fsync_dir(state)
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
    ap.add_argument("--deployment-journal", help="the deployment journal (deployment_state.py); apply refuses while an activation or rollback is unfinished")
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
        p = list(problems(rows, selected))
        launchers = None
        odd = guard_consistency(src_root)
        if odd:
            p.append(("guard", "GUARD_COPIES_DIFFER", ", ".join(odd)))
        try:
            launchers = [dict(key=x["key"], identity=x["identity"]) for x in resolve_locks(a.root, [n for n, e in REGISTRY.items() if e["kind"] != "none" and (not selected or n in selected)])]
        except SystemExit as err:
            p.append(("launchers", "LAUNCHER_UNRESOLVED", str(err)))
        print(json.dumps(dict(ok=not p, problems=p, launchers=launchers), indent=2))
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
