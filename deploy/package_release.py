#!/usr/bin/env python3
"""Packages, and later verifies, ONE immutable JEV release artifact from ONE Git revision. WRITTEN, NOT RUN: the testing and deployment freeze is in force when this is authored.

    python3 deploy/package_release.py package --repo . --revision <rev> --out <new directory> [--allow-network-install]
    python3 deploy/package_release.py verify  --package <directory> [--repo . ] [--expect-revision <sha>]
    python3 deploy/package_release.py verify-installed-dist --package <directory> --dist <installed web/dist>

Rules (each is a refusal, never a warning):
  * The source is `git archive <revision>` extracted into a NEW temporary directory. Nothing in the working tree, no `node_modules`, no other worktree and no previously built `web/dist` is ever read.
  * The compiled frontend is built from that export only: `npm ci` (lockfile enforced; it fails if package.json and the lock disagree), then `node build.mjs`. Node must be the supported major (22) and Go at
    least the version named in go.mod. The Ubuntu server never builds: the Go binaries are cross-compiled here for linux/amd64 with -mod=vendor -trimpath.
  * A tracked `web/dist` in the revision is refused (the compiled frontend is a generated artifact, `web/src` is authoritative).
  * Provenance is recorded: revision, tree, parent, frontend/backend/research source digests, lockfile digests, toolchain versions, every asset checksum. Identical source may legitimately produce identical bytes;
    the artifact is bound to its revision by the recorded source digests, not by its bytes being different.
  * Nothing private is packaged: `.env` files, keys, tokens, databases, market archives, private references, `node_modules` and Git metadata are refused anywhere in the artifact.
  * `verify` works on the artifact alone (no `.git` needed). Given `--repo` it also recomputes the source digests from the named revision, so a bundle copied from another release with a forged manifest is caught.
Only the Python standard library is used."""
import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

RELEASE = "jev-unified-v3"
SPEC = "deploy/releases/jev-unified-v3.json"
NODE_MAJOR = 22
MANIFEST = "manifest/build-manifest.json"
IDENTITY = "manifest/IDENTITY"
FORBIDDEN_EXT = (".pem", ".key", ".p12", ".pfx", ".sqlite", ".sqlite3", ".db", ".db-wal", ".db-shm", ".db-journal", ".pyc")
FORBIDDEN_BASENAMES = {"calendar_reference.json", "perps.env", "lan.env", "id_rsa", "id_ed25519", "authorized_keys", "known_hosts"}
HASHED_ASSET = re.compile(r"-[A-Z0-9]{8}\.(?:js|css)(?:\.(?:br|gz|map))?$")


def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(cmd, cwd=None, env=None, capture=False):
    r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=capture, text=True)
    if r.returncode != 0:
        raise SystemExit("command failed (%d): %s\n%s" % (r.returncode, " ".join(cmd), (r.stderr or "")[-600:]))
    return (r.stdout or "").strip()


def walk(root, skip_top=()):
    """Sorted relative posix paths of every regular file under root."""
    out = []
    for base, dirs, files in os.walk(root):
        rel_base = os.path.relpath(base, root).replace(os.sep, "/")
        if rel_base == ".":
            dirs[:] = [d for d in dirs if d not in skip_top]
        for f in files:
            rel = f if rel_base == "." else rel_base + "/" + f
            out.append(rel)
    return sorted(out)


def tree_digest(root, rels):
    h = hashlib.sha256()
    for rel in rels:
        h.update(("%s %s\n" % (sha_file(os.path.join(root, rel)), rel)).encode())
    return h.hexdigest()


def forbidden(rel):
    parts = rel.split("/")
    base = parts[-1].lower()
    if "node_modules" in parts or ".git" in parts:
        return "dependency or Git metadata"
    if base == ".env" or (base.startswith(".env.") and not base.endswith(".example")):
        return "environment file"
    if base.endswith(FORBIDDEN_EXT) or base in FORBIDDEN_BASENAMES:
        return "private or stateful file"
    if base == "reference.json" and "regime-lab" in parts:
        return "private regime reference"
    return None


def export_revision(repo, rev, dest):
    data = subprocess.run(["git", "-C", repo, "archive", "--format=tar", rev], capture_output=True)
    if data.returncode != 0:
        raise SystemExit("git archive failed: " + data.stderr.decode()[-300:])
    with tarfile.open(fileobj=io.BytesIO(data.stdout)) as t:
        for m in t.getmembers():
            if m.islnk() or m.issym() or m.name.startswith("/") or ".." in m.name.split("/"):
                raise SystemExit("refusing unsafe archive member: " + m.name)
        t.extractall(dest)


def source_digests(src):
    def part(*prefixes, files=()):
        rels = [r for r in walk(src) if any(r == p or r.startswith(p.rstrip("/") + "/") for p in prefixes) or r in files]
        rels = [r for r in rels if not r.startswith("web/dist/") and "node_modules" not in r.split("/")]
        return tree_digest(src, rels)
    return dict(
        frontend_source=part("web"),
        backend_source=part("cmd", "internal", "vendor", files=("go.mod", "go.sum")),
        research_source=part("research"),
        deployment_scripts=part("deploy"),
        migration_inventory=part("docs/releases/jev-unified-v3/MIGRATION_REGISTER.md", "deploy/migration_orchestrator.py"),
        api_inventory=sha_file(os.path.join(src, "deploy/releases/route-inventory-v3.json")),
        web_package_lock=sha_file(os.path.join(src, "web/package-lock.json")),
        go_mod=sha_file(os.path.join(src, "go.mod")),
        go_sum=sha_file(os.path.join(src, "go.sum")) if os.path.exists(os.path.join(src, "go.sum")) else None)


def do_package(a):
    repo = os.path.abspath(a.repo)
    rev = run(["git", "-C", repo, "rev-parse", a.revision + "^{commit}"], capture=True)
    tree = run(["git", "-C", repo, "rev-parse", rev + "^{tree}"], capture=True)
    parents = run(["git", "-C", repo, "rev-list", "--parents", "-n", "1", rev], capture=True).split()[1:]
    out = os.path.abspath(a.out)
    if os.path.exists(out) and os.listdir(out):
        raise SystemExit("refusing: the output directory must be new and empty (releases are immutable)")
    tracked_dist = run(["git", "-C", repo, "ls-tree", "-r", "--name-only", rev, "web/dist"], capture=True)
    if tracked_dist:
        raise SystemExit("refusing: this revision tracks web/dist; the compiled frontend must be generated, never committed")
    work = tempfile.mkdtemp(prefix="jev-package-")
    try:
        src = os.path.join(work, "src")
        os.makedirs(src)
        export_revision(repo, rev, src)
        spec = json.load(open(os.path.join(src, SPEC), encoding="utf-8"))
        if spec.get("release_name") != RELEASE:
            raise SystemExit("the release specification is not %s" % RELEASE)
        node = run(["node", "--version"], capture=True)
        npm = run(["npm", "--version"], capture=True)
        gov = run(["go", "version"], capture=True)
        if not node.startswith("v%d." % NODE_MAJOR):
            raise SystemExit("refusing: Node %d.x is required, found %s" % (NODE_MAJOR, node))
        need = re.search(r"^go\s+(\d+)\.(\d+)(?:\.(\d+))?", open(os.path.join(src, "go.mod")).read(), re.M)
        have = re.search(r"go(\d+)\.(\d+)(?:\.(\d+))?", gov)
        if not need or not have or tuple(int(x or 0) for x in have.groups()) < tuple(int(x or 0) for x in need.groups()):
            raise SystemExit("refusing: Go toolchain older than go.mod requires (%s)" % gov)
        digests = source_digests(src)
        web = os.path.join(src, "web")
        if not a.allow_network_install:
            raise SystemExit("refusing: `npm ci` installs from the registry; pass --allow-network-install to confirm this is a workstation, not the server")
        run(["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=web)
        run(["node", "build.mjs"], cwd=web)
        dist = os.path.join(web, "dist")
        if not os.path.isfile(os.path.join(dist, "index.html")):
            raise SystemExit("frontend build produced no dist/index.html")
        os.makedirs(out, exist_ok=True)
        for d in ("manifest", "server", "web", "research", "deployment", "migrations", "documentation"):
            os.makedirs(os.path.join(out, d), exist_ok=True)
        shutil.copytree(dist, os.path.join(out, "web", "dist"))
        env = dict(os.environ, GOOS="linux", GOARCH="amd64", CGO_ENABLED="0")
        for target, name in (("./cmd/server", "hyperliquid-server"), ("./cmd/research-compat", "research-compat")):
            run(["go", "build", "-mod=vendor", "-trimpath", "-o", os.path.join(out, "server", name), target], cwd=src, env=env)
        shutil.copytree(os.path.join(src, "research"), os.path.join(out, "research"), dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "tests"))
        shutil.copytree(os.path.join(src, "deploy"), os.path.join(out, "deployment"), dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        shutil.copy2(os.path.join(src, "deploy/migration_orchestrator.py"), os.path.join(out, "migrations/migration_orchestrator.py"))
        shutil.copytree(os.path.join(src, "docs/releases/jev-unified-v3"), os.path.join(out, "documentation"), dirs_exist_ok=True)
        bad = [(r, forbidden(r)) for r in walk(out) if forbidden(r)]
        if bad:
            raise SystemExit("refusing: the artifact would contain forbidden files: " + "; ".join("%s (%s)" % b for b in bad[:8]))
        inventory = {r: dict(sha256=sha_file(os.path.join(out, r)), size=os.path.getsize(os.path.join(out, r))) for r in walk(out)}
        entry = sorted(set(re.findall(r'(?:src|href)="(/dist/[^"?#]+\.(?:js|css))"', open(os.path.join(out, "web/dist/index.html"), encoding="utf-8").read())))
        manifest = {
            "release": RELEASE, "release_candidate": spec.get("release_candidate"), "release_version": spec.get("release_version"),
            "revision": rev, "source_tree": tree, "parent_revisions": parents,
            "source_digests": digests,
            "toolchain": dict(node=node, npm=npm, go=gov, python=sys.version.split()[0]),
            "frontend": dict(generated_from_revision=rev, source_digest=digests["frontend_source"], lock_digest=digests["web_package_lock"], entry_points=entry,
                             assets={r[len("web/dist/"):]: v["sha256"] for r, v in inventory.items() if r.startswith("web/dist/")}),
            "server": {n: inventory["server/" + n]["sha256"] for n in ("hyperliquid-server", "research-compat")},
            "artifacts": inventory,
            "required_runtime_dependencies": spec.get("runtime_dependencies"),
            "publication_contracts": spec.get("publication_contracts"),
            "packaged_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "note": "The packaged_utc field and this file are excluded from the identity digest; the identity covers every other file of the artifact and the source digests."}
        with open(os.path.join(out, MANIFEST), "w", encoding="utf-8", newline="\n") as f:
            json.dump(manifest, f, indent=2, sort_keys=True)
            f.write("\n")
        ident = identity_of(out)
        with open(os.path.join(out, IDENTITY), "w", encoding="utf-8", newline="\n") as f:
            f.write(ident + "\n")
        print("packaged %s at %s; identity %s; %d files" % (rev[:12], out, ident[:16], len(inventory)))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def identity_of(pkg):
    rels = [r for r in walk(pkg) if r not in (MANIFEST, IDENTITY)]
    m = json.load(open(os.path.join(pkg, MANIFEST), encoding="utf-8"))
    h = hashlib.sha256()
    h.update(tree_digest(pkg, rels).encode())
    h.update(json.dumps([m["revision"], m["source_tree"], m["source_digests"]], sort_keys=True).encode())
    return h.hexdigest()


def do_verify(a):
    pkg = os.path.abspath(a.package)
    bad = []
    mpath = os.path.join(pkg, MANIFEST)
    if not os.path.isfile(mpath):
        raise SystemExit("REFUSED: %s is missing; this is not a packaged release" % MANIFEST)
    m = json.load(open(mpath, encoding="utf-8"))
    if m.get("release") != RELEASE:
        bad.append("release is %r, not %s (a V2 or other bundle was supplied)" % (m.get("release"), RELEASE))
    if not re.fullmatch(r"[0-9a-f]{40}", str(m.get("revision", ""))):
        bad.append("revision is not an exact 40-hex commit")
    if a.expect_revision and m.get("revision") != a.expect_revision:
        bad.append("revision %s is not the approved %s" % (m.get("revision"), a.expect_revision))
    if m["frontend"].get("generated_from_revision") != m.get("revision"):
        bad.append("frontend was generated from another revision than the artifact")
    have = {r for r in walk(pkg) if r not in (MANIFEST, IDENTITY)}
    want = set(m["artifacts"])
    for r in sorted(want - have):
        bad.append("missing: " + r)
    for r in sorted(have - want):
        bad.append("unexpected file (mixed generation or tampering): " + r)
    for r in sorted(want & have):
        if sha_file(os.path.join(pkg, r)) != m["artifacts"][r]["sha256"]:
            bad.append("digest mismatch: " + r)
        f = forbidden(r)
        if f:
            bad.append("forbidden (%s): %s" % (f, r))
    idx = os.path.join(pkg, "web/dist/index.html")
    if not os.path.isfile(idx):
        bad.append("web/dist/index.html is missing")
    else:
        refs = re.findall(r'(?:src|href)="/dist/([^"?#]+)"', open(idx, encoding="utf-8").read())
        if not any(x.endswith(".js") for x in refs):
            bad.append("index.html references no bundled JavaScript entry")
        for x in refs:
            if not os.path.isfile(os.path.join(pkg, "web/dist", x)):
                bad.append("index.html references a missing asset: " + x)
    ident = open(os.path.join(pkg, IDENTITY)).read().strip() if os.path.isfile(os.path.join(pkg, IDENTITY)) else ""
    if not bad and ident != identity_of(pkg):
        bad.append("IDENTITY does not match the artifact")
    if a.repo and not bad:
        src = tempfile.mkdtemp(prefix="jev-verify-")
        try:
            export_revision(os.path.abspath(a.repo), m["revision"], src)
            now = source_digests(src)
            for k, v in m["source_digests"].items():
                if now.get(k) != v:
                    bad.append("source digest %s differs from revision %s" % (k, m["revision"][:12]))
        finally:
            shutil.rmtree(src, ignore_errors=True)
    if bad:
        print("VERIFICATION REFUSED")
        for b in bad[:30]:
            print(" -", b)
        sys.exit(1)
    print("verified: revision %s identity %s (%d files)" % (m["revision"][:12], ident[:16], len(want)))


def do_verify_installed_dist(a):
    """After a swap: every asset of the packaged frontend must be present and identical; extra files are allowed only if they are hashed assets of an older generation."""
    m = json.load(open(os.path.join(a.package, MANIFEST), encoding="utf-8"))
    bad = []
    for rel, want in m["frontend"]["assets"].items():
        p = os.path.join(a.dist, rel)
        if not os.path.isfile(p):
            bad.append("missing: " + rel)
        elif sha_file(p) != want:
            bad.append("differs: " + rel)
    for rel in walk(a.dist):
        if rel not in m["frontend"]["assets"] and not HASHED_ASSET.search(rel):
            bad.append("unexpected non-hashed file: " + rel)
    if bad:
        print("INSTALLED FRONTEND REFUSED")
        for b in bad[:30]:
            print(" -", b)
        sys.exit(1)
    print("installed frontend matches revision %s" % m["revision"][:12])


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("package")
    g.add_argument("--repo", default=".")
    g.add_argument("--revision", required=True)
    g.add_argument("--out", required=True)
    g.add_argument("--allow-network-install", action="store_true")
    v = sub.add_parser("verify")
    v.add_argument("--package", required=True)
    v.add_argument("--repo")
    v.add_argument("--expect-revision")
    d = sub.add_parser("verify-installed-dist")
    d.add_argument("--package", required=True)
    d.add_argument("--dist", required=True)
    a = p.parse_args()
    {"package": do_package, "verify": do_verify, "verify-installed-dist": do_verify_installed_dist}[a.cmd](a)


if __name__ == "__main__":
    main()
