#!/usr/bin/env python3
"""Generates and verifies the deployment manifest of a dashboard release.

    python3 -I deploy/release_manifest.py generate --repo . --release jev-unified-intelligence-v2 --branch release/jev-unified-intelligence-v2 --parent jev-intelligence-dashboard-v1 --out deploy/releases/intelligence-dashboard-v2.json
    python3 -I deploy/release_manifest.py check    --repo . --manifest deploy/releases/intelligence-dashboard-v2.json

The manifest never contains its own commit hash or the hash of artifacts built from it (both would be self-referential): the revision is resolved from the
branch at packaging time and written to build-manifest.json next to the built binary. Everything that CAN be fixed in advance is fixed here: the route inventory,
the dependency lock files, every file of the shipped frontend, the publication directories and formats, and the safety restrictions.
"""
import argparse
import hashlib
import json
import os
import re
import sys

MANIFEST_SCHEMA = 2

# Reporting directories, relative to the parent of PEZ_RESEARCH_DIR (~/jev-lab/research/runtime on Ubuntu). "required" directories are the engines the
# executive pages depend on; "optional" ones show an explicit "not published" state when absent.
PUBLICATIONS = [
    ("publish", "PEZ_RESEARCH_DIR", "required", "research-lab", "envelope", "resources.json, model_evaluations.json, ... (no manifest)"),
    ("registry", "PEZ_RESEARCH_REGISTRY_DIR", "required", "analytical-registry", "envelope", ""),
    ("rehabilitation", "PEZ_RESEARCH_REHABILITATION_DIR", "required", "rehabilitation", "envelope", ""),
    ("weighting", "PEZ_RESEARCH_WEIGHTING_DIR", "required", "weighting", "envelope", ""),
    ("risk-intelligence", "PEZ_RESEARCH_RISK_DIR", "required", "risk", "envelope", ""),
    ("execution-intelligence", "PEZ_RESEARCH_EXECUTION_DIR", "required", "execution", "envelope", ""),
    ("regime", "PEZ_RESEARCH_REGIME_DIR", "required", "regime", "envelope", ""),
    ("fusion", "PEZ_RESEARCH_FUSION_DIR", "required", "fusion", "envelope", ""),
    ("leverage-intelligence", "PEZ_RESEARCH_LEVERAGE_DIR", "optional", "leverage", "legacy", "light publications leave unlisted files from an earlier full publication"),
    ("decision-evaluation", "PEZ_RESEARCH_DECISION_EVALUATION_DIR", "optional", "decision-evaluation", "legacy", "lineage.json appears only after the publisher upgrade"),
    ("replay", "PEZ_RESEARCH_REPLAY_DIR", "optional", "replay", "envelope", ""),
    ("promotion", "PEZ_RESEARCH_PROMOTION_DIR", "optional", "promotion", "envelope", ""),
    ("economics", "PEZ_RESEARCH_ECONOMICS_DIR", "optional", "economics", "envelope", ""),
    ("campaign", "PEZ_RESEARCH_CAMPAIGN_DIR", "optional", "campaign", "envelope", "written by the read-only campaign exporter"),
    ("release", "PEZ_RESEARCH_RELEASE_DIR", "optional", "release", "envelope", "installed-release receipt written by deployment_state.py on activation"),
]


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def tree(root):
    out = {}
    for base, _dirs, files in os.walk(root):
        for f in files:
            p = os.path.join(base, f)
            out[os.path.relpath(p, root).replace(os.sep, "/")] = sha(p)
    return dict(sorted(out.items()))


def env_names(repo):
    text = open(os.path.join(repo, "internal", "config", "config.go"), encoding="utf-8").read()
    return sorted(set(re.findall(r'"(PEZ_[A-Z0-9_]+)"', text)))


def go_requirement(repo):
    text = open(os.path.join(repo, "go.mod"), encoding="utf-8").read()
    m = re.search(r"^go\s+(\S+)", text, re.M)
    t = re.search(r"^toolchain\s+(\S+)", text, re.M)
    return m.group(1) if m else None, t.group(1) if t else None


def generate(a):
    repo = a.repo
    inv_path = os.path.join(repo, "deploy", "releases", a.inventory)
    inv = json.load(open(inv_path, encoding="utf-8"))
    go, tool = go_requirement(repo)
    lock = os.path.join(repo, "web", "package-lock.json")
    m = {
        "release": a.release,
        "manifest_schema": MANIFEST_SCHEMA,
        "parent_release": a.parent,
        "source": {
            "branch": a.branch,
            "revision": "resolved at packaging time from the branch tip (git rev-parse) and recorded in build-manifest.json; not embedded here because this file is part of the commit it would name",
        },
        "requirements": {
            "go": go, "go_toolchain": tool, "supported_os": ["linux"], "supported_arch": ["amd64"],
            "build": {"environment": {"GOOS": "linux", "GOARCH": "amd64", "CGO_ENABLED": "0"}, "flags": ["-mod=vendor", "-trimpath"], "targets": ["./cmd/server", "./cmd/research-compat"],
                      "native_ubuntu": "supported; compile inside the shared heavy guard (it hit the 125 s guard once, so cross-compile on a workstation is the documented path)", "cross_compile": "supported (Windows or Linux host)"},
            "go_mod_sha256": sha(os.path.join(repo, "go.mod")),
            "package_lock_sha256": sha(lock) if os.path.exists(lock) else None,
            "node": "only to rebuild web/dist on a workstation; never on the server",
        },
        "integrated_engines": sorted(inv["counts"]),
        "api": {"inventory_file": "deploy/releases/" + a.inventory, "inventory_sha256": sha(inv_path), "total_research_routes": inv["total_research_routes"], "counts": inv["counts"], "write_routes": 0,
                "authentication": "every research route sits behind RequireAPIToken (bearer token, or the pez-token WebSocket subprotocol) when PEZ_API_TOKEN is configured; verified by TestEveryResearchRouteIsProtectedAndReadOnly",
                "methods": "GET only"},
        "snapshot_schema": {"supported_versions": [1], "manifest_formats": ["envelope", "legacy"],
                            "consistency": "section generated_at must equal manifest generated_at (bounded retry, then degraded); legacy manifests also compare snapshot_id; a manifest SHA-256 is verified when supplied; unlisted files are refused except in light publications and per-record sub-directory files; an unreadable manifest is invalid, never absent"},
        "publication_directories": [{"name": n, "env": e, "default": "<parent of PEZ_RESEARCH_DIR>/" + (n if n != "publish" else "publish"), "ubuntu": "/home/rajan/jev-lab/research/runtime/" + n, "need": need, "feature": feat, "manifest_format": fmt, "note": note}
                                    for n, e, need, feat, fmt, note in PUBLICATIONS],
        "environment_variables": {"names": env_names(repo), "values_never_recorded": True, "preserve": ["PEZ_API_TOKEN", "PEZ_ALLOWED_ORIGINS", "PEZ_RESEARCH_ENABLED", "PEZ_RESEARCH_DIR"], "never_read": "/etc/jev/lan.env"},
        "frontend": {"assets": tree(os.path.join(repo, "web", "dist")) if os.path.isdir(os.path.join(repo, "web", "dist")) else None,
                     "assets_note": "null when web/dist is not tracked (V3 onward): the compiled frontend is a generated artifact, see deploy/package_release.py and the build manifest inside the packaged release",
                     "preserve_existing_assets": "the new web/dist must also contain every hashed asset of the dist it replaces, so open browser tabs and a rollback keep working (enforced by the build script)"},
        "preserve": ["hyperliquid-server.next and web/dist.next belonging to an earlier release are left untouched until a separately authorised deployment supersedes them",
                     "service user, file permissions, origin restrictions, authentication and environment of jev.service",
                     "the private Tailscale relay under ~/private-dashboard", "every research database, archive and publication directory"],
        "checks": {"health": "/healthz", "readiness": "/readyz", "unauthenticated_research_request": "401 or 403", "authenticated_research_sections": "state ok or an explicit unavailable/degraded with a message",
                   "websocket": "upgrade accepted with a valid pez-token subprotocol, refused without one", "compatibility": "research-compat against the live publication directory: zero invalid, zero mixed-generation, zero reader warnings"},
        "backup": "activate-release.sh records the running binary and web/dist (digest and copy) before any swap; research data is never part of it",
        "rollback": "rollback-intelligence-dashboard.sh restores the recorded binary and web/dist as a pair; no database migration exists or is reversed",
        "track_a": {"window_ends_utc": "2026-12-31T17:24:00.799Z", "rules": ["never modify Track A, its databases, frozen model, protected units, collector schedules, crontab or webapp service",
                                                                          "no daemon-reload before the window ends", "a date alone never authorises activation: the verification report must also be finalised and reviewed", "restart only inside the safe window of a 4 h candle"]},
    }
    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(m, f, indent=2, sort_keys=False)
        f.write("\n")
    print(f"wrote {a.out}: {len(m['frontend']['assets'] or {})} frontend files, {inv['total_research_routes']} routes")


def check(a):
    repo = a.repo
    m = json.load(open(a.manifest, encoding="utf-8"))
    bad = []
    inv_path = os.path.join(repo, m["api"]["inventory_file"])
    if not os.path.isfile(inv_path) or sha(inv_path) != m["api"]["inventory_sha256"]:
        bad.append("route inventory differs from the manifest")
    else:
        inv = json.load(open(inv_path, encoding="utf-8"))
        if inv["total_research_routes"] != m["api"]["total_research_routes"] or inv["counts"] != m["api"]["counts"]:
            bad.append("route inventory totals differ from the manifest")
    if sha(os.path.join(repo, "go.mod")) != m["requirements"]["go_mod_sha256"]:
        bad.append("go.mod differs from the manifest")
    lock = os.path.join(repo, "web", "package-lock.json")
    if m["requirements"].get("package_lock_sha256") and (not os.path.exists(lock) or sha(lock) != m["requirements"]["package_lock_sha256"]):
        bad.append("package-lock.json differs from the manifest")
    want = m["frontend"]["assets"] or {}
    have = tree(os.path.join(repo, "web", "dist")) if want else {}
    for k, v in want.items():
        if k not in have:
            bad.append(f"frontend asset missing: {k}")
        elif have[k] != v:
            bad.append(f"frontend asset differs: {k}")
    extra = sorted(set(have) - set(want))
    if extra:
        bad.append(f"{len(extra)} frontend file(s) are not in the manifest (first: {extra[0]})")
    for d in m["publication_directories"]:
        if d["need"] not in ("required", "optional"):
            bad.append(f"publication {d['name']} has no need classification")
    if bad:
        print("MANIFEST CHECK FAILED")
        for b in bad[:25]:
            print(" -", b)
        sys.exit(1)
    print(f"manifest ok: {len(want)} frontend files, {m['api']['total_research_routes']} routes, {len(m['publication_directories'])} publication directories")


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate")
    g.add_argument("--repo", default=".")
    g.add_argument("--release", required=True)
    g.add_argument("--branch", required=True)
    g.add_argument("--parent", required=True)
    g.add_argument("--out", required=True)
    g.add_argument("--inventory", default="route-inventory-v3.json")
    c = sub.add_parser("check")
    c.add_argument("--repo", default=".")
    c.add_argument("--manifest", required=True)
    a = p.parse_args()
    generate(a) if a.cmd == "generate" else check(a)


if __name__ == "__main__":
    main()
