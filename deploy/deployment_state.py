#!/usr/bin/env python3
"""Durable deployment state machine, unfinished-activation detection and the installed-release receipt. WRITTEN, NOT RUN under the testing freeze.

    python3 -I deploy/deployment_state.py begin   --journal <file> --release-id ID --revision SHA [--package-identity HEX]
    python3 -I deploy/deployment_state.py set     --journal <file> --state STATE [--detail TEXT]
    python3 -I deploy/deployment_state.py status  --journal <file>
    python3 -I deploy/deployment_state.py guard   --journal <file>                       (exit 0 only when no activation is unfinished)
    python3 -I deploy/deployment_state.py receipt --package <dir> --out-dir <runtime/release> --journal <file> --app <installed app dir> [--previous-receipt FILE]
                                                   [--database-versions JSON] [--feature-flags JSON] [--migration-receipt ID]
    python3 -I deploy/deployment_state.py complete  <same arguments as receipt>            (idempotent: RECEIPT_PENDING -> publish, read back, ACTIVE; or repair an ACTIVE receipt)
    python3 -I deploy/deployment_state.py receipt-status --out-dir <runtime/release> --status STATUS [--detail TEXT]
    python3 -I deploy/deployment_state.py reconcile --package <dir> --receipt <installed-release.json> --app <installed app dir>

The journal is an append-only JSON-lines file flushed and fsynced per record. The CURRENT state is the last complete line. A transition is refused unless the state graph allows it, so a
script that died between two steps leaves a state that a later deployment, a service start check or an operator can recognise instead of assuming success.
The receipt is written through the existing publication envelope (atomic replace, manifest last) so the existing authenticated, read-only research API can show it; the production server never needs GitHub access.
Nothing here starts or stops a service, edits a database, or rolls anything back: it records and refuses."""
import argparse
import hashlib
import json
import os
import sys
import tempfile
import time

STATES = ["PREPARED", "BACKED_UP", "REHEARSED", "WRITERS_ISOLATED", "MIGRATING", "MIGRATED", "STAGED", "ACTIVATING", "VERIFYING", "RECEIPT_PENDING", "ACTIVE",
          "ROLLBACK_REQUIRED", "ROLLING_BACK", "ROLLED_BACK", "MANUAL_RECOVERY_REQUIRED"]
# allowed next states. Any non-terminal state may fall to ROLLBACK_REQUIRED or MANUAL_RECOVERY_REQUIRED; ROLLED_BACK and ACTIVE end a deployment.
FORWARD = {"PREPARED": ["BACKED_UP"], "BACKED_UP": ["REHEARSED", "WRITERS_ISOLATED", "STAGED"], "REHEARSED": ["WRITERS_ISOLATED", "STAGED"], "WRITERS_ISOLATED": ["MIGRATING", "STAGED"],
           "MIGRATING": ["MIGRATED"], "MIGRATED": ["STAGED"], "STAGED": ["ACTIVATING"], "ACTIVATING": ["VERIFYING"], "VERIFYING": ["RECEIPT_PENDING"], "RECEIPT_PENDING": ["ACTIVE"],
           "ACTIVE": ["ROLLBACK_REQUIRED"], "ROLLBACK_REQUIRED": ["ROLLING_BACK", "MANUAL_RECOVERY_REQUIRED"], "ROLLING_BACK": ["ROLLED_BACK", "MANUAL_RECOVERY_REQUIRED"],
           "ROLLED_BACK": [], "MANUAL_RECOVERY_REQUIRED": ["ROLLING_BACK", "ROLLED_BACK"]}
TERMINAL = {"ACTIVE", "ROLLED_BACK"}
# states in which a process may have died half way through changing something: a new deployment or an engine start must not proceed over them
UNFINISHED = {"MIGRATING", "ACTIVATING", "VERIFYING", "RECEIPT_PENDING", "ROLLBACK_REQUIRED", "ROLLING_BACK", "MANUAL_RECOVERY_REQUIRED", "WRITERS_ISOLATED", "MIGRATED", "STAGED"}


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def read(journal):
    rows = []
    if not os.path.isfile(journal):
        return rows
    with open(journal, "rb") as f:
        for line in f.read().split(b"\n"):
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except ValueError:
                break                      # an incomplete last line from an interrupted write is ignored, never guessed at
    return rows


def append(journal, row):
    os.makedirs(os.path.dirname(os.path.abspath(journal)), exist_ok=True)
    line = (json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n").encode()
    fd = os.open(journal, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o640)
    try:
        os.write(fd, line)
        os.fsync(fd)
    finally:
        os.close(fd)


def current(journal):
    rows = read(journal)
    return rows[-1] if rows else None


def begin(a):
    cur = current(a.journal)
    if cur and cur["state"] not in TERMINAL:
        raise SystemExit("REFUSED: an earlier deployment (%s, %s) is unfinished in state %s; reconcile it first" % (cur.get("release_id"), cur.get("revision", "")[:12], cur["state"]))
    append(a.journal, dict(at=now(), state="PREPARED", release_id=a.release_id, revision=a.revision, package_identity=a.package_identity, detail="begun"))
    print("PREPARED")


def set_state(a):
    cur = current(a.journal)
    if not cur:
        raise SystemExit("REFUSED: no deployment has begun")
    want = a.state
    if want not in STATES:
        raise SystemExit("REFUSED: unknown state " + want)
    fail_open = want in ("ROLLBACK_REQUIRED", "MANUAL_RECOVERY_REQUIRED") and cur["state"] not in TERMINAL
    if not fail_open and want not in FORWARD.get(cur["state"], []):
        raise SystemExit("REFUSED: %s cannot follow %s" % (want, cur["state"]))
    append(a.journal, dict(at=now(), state=want, release_id=cur["release_id"], revision=cur["revision"], package_identity=cur.get("package_identity"), detail=a.detail or "", previous_state=cur["state"]))
    print(want)


def status(a):
    cur = current(a.journal)
    print(json.dumps(cur or dict(state=None, detail="no deployment recorded"), indent=2))
    return 0


def guard(a):
    cur = current(a.journal)
    if cur and cur["state"] in UNFINISHED:
        print("UNFINISHED DEPLOYMENT: %s is in state %s since %s. Do not start an engine against its database, activate or deploy again until it is reconciled." % (cur.get("release_id"), cur["state"], cur["at"]), file=sys.stderr)
        return 3
    return 0


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def atomic_json(path, obj):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp.", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(obj, f, separators=(",", ":"), ensure_ascii=False, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _journal_identity(journal):
    rows = read(journal)
    raw = open(journal, "rb").read() if os.path.isfile(journal) else b""
    return dict(entries=len(rows), sha256=hashlib.sha256(raw).hexdigest(), first_at=rows[0]["at"] if rows else None)


def _write_receipt(a, cur):
    m = json.load(open(os.path.join(a.package, "manifest", "build-manifest.json"), encoding="utf-8"))
    if m["revision"] != cur["revision"]:
        raise SystemExit("REFUSED: the journal's revision and the package's revision differ")
    binary = os.path.join(a.app, "hyperliquid-server")
    dist_index = os.path.join(a.app, "web", "dist", "index.html")
    prev = None
    if a.previous_receipt and os.path.isfile(a.previous_receipt):
        try:
            p = json.load(open(a.previous_receipt, encoding="utf-8"))["data"]
            if p.get("revision") != m["revision"]:               # the receipt being replaced belongs to the earlier release; a repair of this release's own receipt keeps the recorded predecessor
                prev = dict(release=p.get("release"), revision=p.get("revision"), installed_at=p.get("installed_at"))
            else:
                prev = p.get("previous_release")
        except (ValueError, KeyError):
            prev = dict(unreadable=True)
    status = "ACTIVE" if cur["state"] == "ACTIVE" else "RECEIPT_PENDING"
    installed_at = now()
    if a.previous_receipt and os.path.isfile(a.previous_receipt):
        try:
            old = json.load(open(a.previous_receipt, encoding="utf-8"))["data"]
            if old.get("revision") == m["revision"] and old.get("installed_at"):
                installed_at = old["installed_at"]             # repairs and the final transition never change when it was installed
        except (ValueError, KeyError):
            pass
    engines = json.loads(a.engine_identities) if getattr(a, "engine_identities", None) else None
    data = dict(
        release=m["release"], release_candidate=m.get("release_candidate"), release_version=m.get("release_version"), revision=m["revision"], source_tree=m["source_tree"],
        package_identity=open(os.path.join(a.package, "manifest", "IDENTITY")).read().strip(),
        frontend=dict(source_digest=m["frontend"]["source_digest"], entry_points=m["frontend"]["entry_points"]),
        backend=dict(binary_sha256_packaged=m["server"]["hyperliquid-server"], binary_sha256_installed=sha_file(binary) if os.path.isfile(binary) else None,
                     matches_package=bool(os.path.isfile(binary) and sha_file(binary) == m["server"]["hyperliquid-server"])),
        installed_frontend_index_sha256=sha_file(dist_index) if os.path.isfile(dist_index) else None,
        installed_frontend_index_matches_package=bool(os.path.isfile(dist_index) and sha_file(dist_index) == m["artifacts"]["web/dist/index.html"]["sha256"]),
        source_digests=m["source_digests"], installed_at=installed_at, activated_at=now() if status == "ACTIVE" else None, previous_release=prev,
        database_versions=json.loads(a.database_versions) if a.database_versions else None,
        feature_flags=json.loads(a.feature_flags) if a.feature_flags else None,
        engine_identities=engines if engines is not None else "NOT_VERIFIED: this receipt describes the dashboard application only; research engine revisions are installed separately",
        migration_receipt=a.migration_receipt, activation_status=status, journal_release_id=cur.get("release_id"), deployment_journal=_journal_identity(a.journal),
        verification_status="HEALTH_READINESS_AUTHENTICATION_AND_FRONTEND_DIGEST_CHECKED_AT_ACTIVATION" if status == "ACTIVE" else "AWAITING_FINAL_TRANSITION",
        pending_limitations=["receipt is not compared with GitHub by this server", "engine revisions other than the dashboard are not covered unless engine_identities is a list"],
        compared_with_github=False,
        note="Recorded at activation. It states what was installed; it does not claim the installation equals the latest GitHub revision, which this server never queries.")
    generated = now()
    body = dict(schema_version=1, generated_at=generated, data=data)
    atomic_json(os.path.join(a.out_dir, "installed-release.json"), body)
    raw = open(os.path.join(a.out_dir, "installed-release.json"), "rb").read()
    manifest = dict(schema_version=1, generated_at=generated, data=dict(files={"installed-release.json": dict(sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw))}))
    atomic_json(os.path.join(a.out_dir, "manifest.json"), manifest)     # the manifest is written last: it is the commit marker of the publication
    return m["revision"], status


def published_ok(out_dir, revision):
    """Read back what was published: the manifest's digest must match the file and the file must name this revision."""
    try:
        man = json.load(open(os.path.join(out_dir, "manifest.json"), encoding="utf-8"))
        raw = open(os.path.join(out_dir, "installed-release.json"), "rb").read()
        meta = man["data"]["files"]["installed-release.json"]
        body = json.loads(raw.decode("utf-8"))
        return meta["sha256"] == hashlib.sha256(raw).hexdigest() and man["generated_at"] == body["generated_at"] and body["data"]["revision"] == revision
    except (OSError, ValueError, KeyError):
        return False


def receipt(a):
    """Written ONLY once the deployment is verified (RECEIPT_PENDING) or active. Fabricating one earlier would be exactly the false claim this exists to prevent."""
    cur = current(a.journal)
    if not cur or cur["state"] not in ("RECEIPT_PENDING", "ACTIVE"):
        raise SystemExit("REFUSED: a receipt is written only in RECEIPT_PENDING or ACTIVE (the journal says %s)" % (cur["state"] if cur else "nothing"))
    rev, status = _write_receipt(a, cur)
    print("receipt written for revision", rev[:12], status)


def complete(a):
    """Idempotent final step and repair procedure. RECEIPT_PENDING: publish the receipt, read it back, record ACTIVE, republish as ACTIVE. ACTIVE: verify or repair the receipt.
    If anything fails the journal stays where it is (RECEIPT_PENDING), the running application is left alone, and this command can simply be run again."""
    cur = current(a.journal)
    if not cur or cur["state"] not in ("RECEIPT_PENDING", "ACTIVE"):
        raise SystemExit("REFUSED: complete runs only from RECEIPT_PENDING or ACTIVE (the journal says %s)" % (cur["state"] if cur else "nothing"))
    rev, _ = _write_receipt(a, cur)
    if not published_ok(a.out_dir, rev):
        raise SystemExit("INCOMPLETE: the installed-release receipt could not be verified after publication; the journal stays %s. Run complete again." % cur["state"])
    if cur["state"] == "RECEIPT_PENDING":
        append(a.journal, dict(at=now(), state="ACTIVE", release_id=cur["release_id"], revision=cur["revision"], package_identity=cur.get("package_identity"), detail="receipt published and verified", previous_state="RECEIPT_PENDING"))
        cur = current(a.journal)
    rev, status = _write_receipt(a, cur)                      # final receipt states ACTIVE
    if status != "ACTIVE" or not published_ok(a.out_dir, rev):
        raise SystemExit("INCOMPLETE: the journal is ACTIVE but the final receipt could not be verified; run complete again to repair it")
    print("ACTIVE and receipt verified for revision", rev[:12])


def receipt_status(a):
    """Re-labels the installed receipt without changing what it says was installed. Used to stop a stale receipt from claiming an older release is still active (SUPERSEDED before a swap)."""
    path = os.path.join(a.out_dir, "installed-release.json")
    if not os.path.isfile(path):
        print("no receipt to relabel")
        return 0
    body = json.load(open(path, encoding="utf-8"))
    body["data"]["activation_status"] = a.status
    body["data"]["status_note"] = a.detail or ""
    generated = now()
    body["generated_at"] = generated
    atomic_json(path, body)
    raw = open(path, "rb").read()
    atomic_json(os.path.join(a.out_dir, "manifest.json"), dict(schema_version=1, generated_at=generated, data=dict(files={"installed-release.json": dict(sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw))})))
    print("receipt relabelled", a.status)
    return 0


def reconcile(a):
    """Read-only comparison of the installed application with its receipt and the package. Prints findings; exit 0 only when they agree."""
    m = json.load(open(os.path.join(a.package, "manifest", "build-manifest.json"), encoding="utf-8"))
    r = json.load(open(a.receipt, encoding="utf-8"))["data"]
    bad = []
    if r.get("revision") != m["revision"]:
        bad.append("receipt revision %s differs from package %s" % (str(r.get("revision"))[:12], m["revision"][:12]))
    b = os.path.join(a.app, "hyperliquid-server")
    if not os.path.isfile(b) or sha_file(b) != m["server"]["hyperliquid-server"]:
        bad.append("installed server binary does not match the package")
    i = os.path.join(a.app, "web", "dist", "index.html")
    if not os.path.isfile(i) or sha_file(i) != m["artifacts"]["web/dist/index.html"]["sha256"]:
        bad.append("installed frontend entry does not match the package (mixed generation or a stale bundle)")
    print(json.dumps(dict(agree=not bad, findings=bad), indent=2))
    return 0 if not bad else 2


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("begin", "set", "status", "guard", "receipt", "complete"):
        s = sub.add_parser(name)
        s.add_argument("--journal", required=True)
        if name == "begin":
            s.add_argument("--release-id", required=True)
            s.add_argument("--revision", required=True)
            s.add_argument("--package-identity")
        if name == "set":
            s.add_argument("--state", required=True)
            s.add_argument("--detail")
        if name in ("receipt", "complete"):
            s.add_argument("--engine-identities")
            s.add_argument("--package", required=True)
            s.add_argument("--out-dir", required=True)
            s.add_argument("--app", required=True)
            s.add_argument("--previous-receipt")
            s.add_argument("--database-versions")
            s.add_argument("--feature-flags")
            s.add_argument("--migration-receipt")
    rs = sub.add_parser("receipt-status")
    rs.add_argument("--out-dir", required=True)
    rs.add_argument("--status", required=True)
    rs.add_argument("--detail")
    r = sub.add_parser("reconcile")
    r.add_argument("--package", required=True)
    r.add_argument("--receipt", required=True)
    r.add_argument("--app", required=True)
    a = p.parse_args()
    fn = dict(begin=begin, set=set_state, status=status, guard=guard, receipt=receipt, complete=complete, reconcile=reconcile)[a.cmd] if a.cmd != "receipt-status" else receipt_status
    sys.exit(fn(a) or 0)


if __name__ == "__main__":
    main()
