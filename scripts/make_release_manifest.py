#!/usr/bin/env python3
"""Writes deploy/releases/intelligence-dashboard-v1.json: the machine-readable manifest of the consolidated dashboard release.

Run after `npm run build` and after `UPDATE_ROUTE_INVENTORY=1 go test ./cmd/server -run RouteInventory`. The manifest lists the revisions the release was
integrated from (its parents), NOT its own commit (a file cannot contain the hash of the commit that contains it). The Linux binary digest likewise cannot
exist before the Linux build, so it is written by build-intelligence-dashboard.sh into a separate build-manifest.json.
Standard library only; reads the repository, writes one file.
"""
import hashlib, json, os, re, subprocess, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git(*a):
    return subprocess.check_output(["git", "-C", ROOT, *a], text=True).strip()


def dist_assets():
    dist = os.path.join(ROOT, "web", "dist")
    html = open(os.path.join(dist, "index.html"), encoding="utf-8").read()
    names = {"index.html"}
    for m in re.finditer(r'/dist/([A-Za-z0-9._/-]+\.(?:js|css))', html):
        names.add(m.group(1))
    entry = [n for n in names if n.startswith("main-")]
    for n in entry:
        text = open(os.path.join(dist, n), encoding="utf-8", errors="replace").read()
        for m in re.finditer(r'chunks/[A-Za-z0-9._-]+\.js', text):
            names.add(m.group(0))
    out = {}
    for n in sorted(names):
        for suffix in ("", ".br", ".gz"):
            p = os.path.join(dist, n + suffix)
            if os.path.isfile(p):
                out[n + suffix] = sha(p)
    return out


def main():
    inv = json.load(open(os.path.join(ROOT, "deploy", "releases", "route-inventory-v2.json"), encoding="utf-8"))
    gomod = open(os.path.join(ROOT, "go.mod"), encoding="utf-8").read()
    go_ver = re.search(r"^go\s+(\S+)", gomod, re.M).group(1)
    parents = {
        "master": "e25fdc9", "recovery/ubuntu-research-lab": "386275e", "feature/autonomous-model-rehabilitation": "ba8d076",
        "feature/dynamic-model-weighting": "5e0f052", "feature/autonomous-risk-intelligence": "1de05ec",
        "feature/autonomous-execution-intelligence": "90c722c", "feature/market-regime-intelligence": "85defb3", "release/jev-intelligence-dashboard-v1 (five-engine dashboard, the fallback release)": "85defb3",
        "feature/central-decision-fusion": "f38e466",
        "feature/autonomous-leverage-exploration": "eb72fd8",
        "feature/autonomous-decision-evaluation (tip before the release commit)": git("rev-parse", "--short", "HEAD"),
    }
    manifest = {
        "release": "jev-intelligence-dashboard-v1",
        "manifest_schema": 1,
        "built_utc": subprocess.check_output(["date", "-u", "+%Y-%m-%dT%H:%M:%SZ"], text=True).strip(),
        "integration": {
            "base_revision": "90c722c",
            "ancestry": "linear: master e25fdc9 -> recovery/ubuntu-research-lab 386275e -> rehabilitation ba8d076 -> weighting 5e0f052 -> risk 1de05ec -> entry and exit 90c722c -> (merge of the three-engine dashboard release 81c207f) b5a7302 -> market regime; each branch already contains its predecessors, so no content merge was needed except 81c207f, whose two conflicts (cmd/server/main.go, web/dist/index.html*) were resolved by keeping both sides and rebuilding",
            "included_features": ["analytical-registry and Research Lab recovery", "model-rehabilitation", "dynamic-model-weighting", "risk-capital-intelligence", "entry-exit-intelligence (with the canonical position simulator and foundational attribution)", "market-regime-intelligence", "intelligence-overview (five engines)", "central-decision-fusion (twelve pages, Paper Trading portfolio selector, 16 read-only routes)", "leverage-margin-intelligence (thirteen pages, interactive heatmap, opportunity replay, three optional Paper Trading research views, 24 read-only routes)", "decision-evaluation (four pages: outcome matrix with decision drill-down, opportunity and abstention intelligence, autonomous learning and evolution, independent improvement verification; 10 read-only routes)"],
            "source_revisions": parents,
            "intentionally_excluded": ["a full Trade Decision Attribution engine does not exist yet and is not shown anywhere", "the Fusion engine itself (fusion-lab) is installed separately by deploy/install-fusion-engine.sh; this release only reads what it publishes", "the leverage exploration engine (leverage-lab) is installed separately by deploy/install-leverage-engine.sh; this release only reads what it publishes", "the decision evaluation engine (decision-evaluation) is installed separately by deploy/install-decision-evaluation.sh; this release only reads what it publishes"],
            "release_head_parent_note": "this manifest is part of the release commit and therefore cannot name it; see HANDOFF for the commit id",
        },
        "requirements": {"go": go_ver, "node": "see web/package.json engines / CI; only needed to rebuild web/dist, never on the server", "go_mod_sha256": sha(os.path.join(ROOT, "go.sum")),
                          "package_lock_sha256": sha(os.path.join(ROOT, "web", "package-lock.json"))},
        "api": {"total_research_routes": inv["total_research_routes"], "counts": inv["counts"], "inventory_file": "deploy/releases/route-inventory-v2.json",
                "inventory_sha256": sha(os.path.join(ROOT, "deploy", "releases", "route-inventory-v2.json")), "write_routes": 0},
        "snapshot_schema": {"supported_versions": [1], "consistency": "section generated_at must equal manifest generated_at; bounded retry then 'degraded'"},
        "reporting_directories": {
            "rehabilitation": {"env": "PEZ_RESEARCH_REHABILITATION_DIR", "default": "<parent of PEZ_RESEARCH_DIR>/rehabilitation", "ubuntu": "/home/rajan/jev-lab/research/runtime/rehabilitation"},
            "weighting": {"env": "PEZ_RESEARCH_WEIGHTING_DIR", "default": "<parent of PEZ_RESEARCH_DIR>/weighting", "ubuntu": "/home/rajan/jev-lab/research/runtime/weighting"},
            "risk-intelligence": {"env": "PEZ_RESEARCH_RISK_DIR", "default": "<parent of PEZ_RESEARCH_DIR>/risk-intelligence", "ubuntu": "/home/rajan/jev-lab/research/runtime/risk-intelligence"},
            "execution-intelligence": {"env": "PEZ_RESEARCH_EXECUTION_DIR", "default": "<parent of PEZ_RESEARCH_DIR>/execution-intelligence", "ubuntu": "/home/rajan/jev-lab/research/runtime/execution-intelligence"},
            "regime": {"env": "PEZ_RESEARCH_REGIME_DIR", "default": "<parent of PEZ_RESEARCH_DIR>/regime", "ubuntu": "/home/rajan/jev-lab/research/runtime/regime"},
            "fusion": {"env": "PEZ_RESEARCH_FUSION_DIR", "default": "<parent of PEZ_RESEARCH_DIR>/fusion", "ubuntu": "/home/rajan/jev-lab/research/runtime/fusion"},
            "leverage": {"env": "PEZ_RESEARCH_LEVERAGE_DIR", "default": "<parent of PEZ_RESEARCH_DIR>/leverage-intelligence", "ubuntu": "/home/rajan/jev-lab/research/runtime/leverage-intelligence"},
            "decision-evaluation": {"env": "PEZ_RESEARCH_DECISION_EVALUATION_DIR", "default": "<parent of PEZ_RESEARCH_DIR>/decision-evaluation", "ubuntu": "/home/rajan/jev-lab/research/runtime/decision-evaluation"},
        },
        "frontend": {"assets": dist_assets(), "note": "index.html plus the entry bundle, stylesheet and research-lab chunk and their precompressed twins; older hashed assets stay in web/dist so open tabs and a rollback keep working"},
        "existing_environment": "no new environment variable is required; the eight directory variables are optional overrides of the defaults above",
        "known_limitations": ["the Research Lab keeps its page in memory, so there are no per-page URLs or browser-history entries (unchanged from before this release)",
                               "engines publish their snapshot during a run; the dashboard interprets that honestly but the publishers are unchanged",
                               "the Go race detector and the six internal/handlers/websocket tests could not run on the Windows build host (see HANDOFF)"],
        "activation": "deploy/INTELLIGENCE_DASHBOARD_HANDOFF.md section E", "rollback": "deploy/rollback-intelligence-dashboard.sh",
    }
    path = os.path.join(ROOT, "deploy", "releases", "intelligence-dashboard-v1.json")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, indent=2, sort_keys=False)
        f.write("\n")
    print("wrote", path, "assets:", len(manifest["frontend"]["assets"]))


main()
