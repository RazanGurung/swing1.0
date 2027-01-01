#!/bin/sh
# Shared helpers for the intelligence dashboard release scripts. Sourced, never executed. Read-only except where a calling script says otherwise.
# Every path can be overridden through DASH_* variables so the whole procedure can be rehearsed in a temporary directory (see test-intelligence-dashboard.sh).
DASH_HOME=${DASH_HOME:-/home/rajan}
LAB=${DASH_LAB:-$DASH_HOME/jev-lab}
APP=${DASH_APP:-$LAB/jev}
RUNTIME=${DASH_RUNTIME:-$LAB/research/runtime}
VERIF=${DASH_VERIF:-$LAB/verification}
RELEASES=${DASH_RELEASES:-$LAB/releases/intelligence-dashboard}
BACKUPS=${DASH_BACKUPS:-$LAB/backups/dashboard}
TRACKA_END=${DASH_TRACKA_END:-2026-12-31T17:24:00Z}
BASE_URL=${DASH_BASE_URL:-http://192.168.1.97:5001}
PY=${DASH_PYTHON:-python3}
# Reporting directories (relative to RUNTIME). These are read-only inputs of the dashboard. REQUIRED ones carry the executive pages; the others show an explicit
# "not published" state when absent, so a missing optional directory is a warning and a missing required one needs review.
REQUIRED_DIRS="rehabilitation weighting risk-intelligence execution-intelligence regime fusion"
OPTIONAL_DIRS="leverage-intelligence decision-evaluation replay promotion economics campaign release"
ENGINE_DIRS="$REQUIRED_DIRS $OPTIONAL_DIRS"
# The source-controlled release specification (no artifact hashes). The generated, immutable build manifest travels INSIDE the packaged artifact (manifest/build-manifest.json).
MANIFEST_NAME=${DASH_MANIFEST_NAME:-jev-unified-v3.json}
# Freshness limit (seconds) of each manifest before the preflight warns; the dashboard itself uses its own per-engine windows.
stale_limit() { case "$1" in release) echo 2592000;; regime) echo 20400;; replay|promotion|economics|campaign|decision-evaluation|leverage-intelligence|fusion) echo 43200;; *) echo 1800;; esac; }
EXPORTER_DIRS="campaign"
# Engine installs the dashboard must never touch (their `current` release link is recorded before and after).
ENGINE_ROOTS="rehabilitation-lab weighting-lab risk-lab execution-lab regime-lab fusion-lab leverage-lab decision-evaluation economics-lab replay-lab promotion-lab"
# Everything below is read-only territory for this release.
PROTECTED="central-lab paper-lab paper-feed evaluation-lab ml-evaluation analytical-evaluation hypothesis-lab knowledge-lab market-archive rehabilitation-lab weighting-lab risk-lab execution-lab regime-lab jev-capacity trackb-ml trackb-structure track-b-validation jev-lab/history jev-lab/verification historical-campaign-v1 campaign-export-v2 private-dashboard dashboard-stage-v2"

# Durable deployment journal (deploy/deployment_state.py). jset records a state and REFUSES an illegal transition; jfail records ROLLBACK_REQUIRED-style states best-effort and never blocks a rollback.
JOURNAL=${DASH_JOURNAL:-$BACKUPS/deployment-journal.jsonl}
jset() { "$PY" -I "${HERE:-$(dirname "$0")}/deployment_state.py" set --journal "$JOURNAL" --state "$1" --detail "${2:-}" >/dev/null || { echo "deployment journal refused state $1" >&2; return 1; }; }
engine_identities_json() {  # names only (no paths): which engine directories have a `current` link and what it points at
  "$PY" -I -c 'import json,os,sys;h=sys.argv[1];o={}
for r in sys.argv[2:]:
    l=os.path.join(h,r,"current")
    o[r]=os.path.basename(os.readlink(l)) if os.path.islink(l) else "NOT_INSTALLED_AS_CURRENT_LINK"
print(json.dumps(o))' "$DASH_HOME" $ENGINE_ROOTS
}
jfail() { "$PY" -I "${HERE:-$(dirname "$0")}/deployment_state.py" set --journal "$JOURNAL" --state "$1" --detail "${2:-}" >/dev/null 2>&1 || true; }

now_epoch() { printf '%s' "${DASH_NOW_EPOCH:-$(date -u +%s)}"; }
iso_epoch() { date -u -d "$1" +%s 2>/dev/null || "$PY" -I -c "import sys,datetime;print(int(datetime.datetime.strptime(sys.argv[1],'%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=datetime.timezone.utc).timestamp()))" "$1"; }
# JEV writes the candle snapshot that Track A observes; restart only from +35 min to -10 min of a 4h candle close (UTC 00/04/08/...).
candle_window_ok() { s=$(( $(now_epoch) % 14400 )); [ "$s" -ge 2100 ] && [ "$s" -lt 13800 ]; }
trackA_active() { [ "$(now_epoch)" -lt "$(iso_epoch "$TRACKA_END")" ]; }
sha_of() { sha256sum "$1" 2>/dev/null | cut -d' ' -f1; }
# Stable digest of a directory tree (names and contents), independent of timestamps.
tree_digest() { ( cd "$1" 2>/dev/null && find . -type f | LC_ALL=C sort | while read -r f; do printf '%s %s\n' "$(sha256sum "$f" | cut -d' ' -f1)" "$f"; done | sha256sum | cut -d' ' -f1 ); }
# Checks accumulate as: level<TAB>name<TAB>detail  (level: PASS WARN BLOCK INFO)
CHECKS=${DASH_CHECKS_FILE:-/tmp/dash-checks.$$}
: > "$CHECKS"
check() { printf '%s\t%s\t%s\n' "$1" "$2" "$3" >> "$CHECKS"; printf '%-5s %s  %s\n' "$1" "$2" "$3" >&2; }
count_level() { grep -c "^$1	" "$CHECKS" 2>/dev/null || true; }
