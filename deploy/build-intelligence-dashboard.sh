#!/bin/sh
# Builds the consolidated dashboard release into a staging directory BESIDE the running application. Never touches web/dist, the running binary,
# any research engine, database or unit file. The Go server is compiled from the vendored sources (no network); the frontend is the prebuilt, tested
# web/dist that ships in the release, verified against the release manifest (no Node toolchain is needed or used on the server).
#
#   sh build-intelligence-dashboard.sh --release-id ID --source DIR [--skip-preflight]
#     DIR   an export of the approved, immutable revision (git archive or a clean checkout). It is only read.
#
# Resource-safe: lowest CPU and IO priority, at most two compile processes, inside jevlabs.slice and behind the shared heavy guard when they exist.
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "$HERE/lib-intelligence-dashboard.sh"
REL_ID=""; SRC=""; PRE=1
while [ $# -gt 0 ]; do case "$1" in --release-id) shift; REL_ID=${1:-};; --source) shift; SRC=${1:-};; --skip-preflight) PRE=0;; *) echo "unknown option $1" >&2; exit 64;; esac; shift; done
[ -n "$REL_ID" ] && [ -d "$SRC" ] || { echo "usage: $0 --release-id ID --source DIR" >&2; exit 64; }
case "$REL_ID" in *[!A-Za-z0-9._-]*|"") echo "release id may contain only letters, digits, dot, dash and underscore" >&2; exit 64;; esac
[ -f "$SRC/cmd/server/main.go" ] && [ -s "$SRC/web/dist/index.html" ] && [ -f "$SRC/deploy/releases/$MANIFEST_NAME" ] || { echo "source is not a complete release export" >&2; exit 1; }

if [ "$PRE" -eq 1 ]; then
  st=$(sh "$HERE/preflight-intelligence-dashboard.sh" 2>/dev/null | tail -1 || true)
  case "$st" in SAFE_TO_BUILD|SAFE_TO_STAGE|SAFE_TO_ACTIVATE|ACTIVATION_REQUIRES_REVIEW) ;; *) echo "preflight says $st; not building now (see: sh preflight-intelligence-dashboard.sh)" >&2; exit 3;; esac
fi
OUT="$RELEASES/$REL_ID"
mkdir -p "$RELEASES"
exec 7>"$RELEASES/.lock"; command -v flock >/dev/null && { flock -n 7 || { echo "another build or deployment holds $RELEASES/.lock" >&2; exit 1; }; }
[ ! -e "$OUT/hyperliquid-server" ] || { echo "release $REL_ID is already built at $OUT (releases are immutable)" >&2; exit 1; }
mkdir -p "$OUT/web"
tmp=$(mktemp -d "$OUT/.build.XXXXXX"); trap 'rm -rf "$tmp"' EXIT

# 1. Frontend: verify the shipped assets against the manifest before using them.
MANIFEST_NAME="$MANIFEST_NAME" "$PY" -I - "$SRC" <<'PYEOF'
import hashlib, json, os, sys
src = sys.argv[1]
m = json.load(open(os.path.join(src, "deploy/releases", os.environ["MANIFEST_NAME"])))
bad = []
for rel, want in m["frontend"]["assets"].items():
    p = os.path.join(src, "web/dist", rel)
    if not os.path.isfile(p): bad.append(rel + " missing"); continue
    if hashlib.sha256(open(p, "rb").read()).hexdigest() != want: bad.append(rel + " digest mismatch")
if bad:
    print("frontend verification failed: " + "; ".join(bad[:5])); sys.exit(1)
print("frontend assets verified: %d files" % len(m["frontend"]["assets"]))
PYEOF
cp -R "$SRC/web/dist" "$tmp/dist"

# 2. Backend: compile from vendored sources with a small footprint.
command -v go >/dev/null || { echo "go toolchain not found (see the release manifest for the required version)" >&2; exit 1; }
runner=""
[ -x "$DASH_HOME/jev-capacity/guard" ] && runner="$DASH_HOME/jev-capacity/guard heavy"
echo "compiling (nice 19, 2 processes)…"
( cd "$SRC" && GOMAXPROCS=2 GOFLAGS="-p=2 -mod=vendor" CGO_ENABLED=0 GOOS=linux nice -n 19 ${runner:+$runner} go build -trimpath -o "$tmp/hyperliquid-server" ./cmd/server )
chmod 755 "$tmp/hyperliquid-server"
( cd "$SRC" && GOMAXPROCS=2 GOFLAGS="-p=2 -mod=vendor" CGO_ENABLED=0 GOOS=linux nice -n 19 ${runner:+$runner} go build -trimpath -o "$tmp/research-compat" ./cmd/research-compat )
chmod 755 "$tmp/research-compat"

# 3. The new web/dist carries every asset of the one it replaces, so open browser tabs and a rollback keep working.
if [ -d "$APP/web/dist" ]; then ( cd "$APP/web/dist" && find . -type f ) | while read -r f; do [ -e "$tmp/dist/$f" ] || { mkdir -p "$tmp/dist/$(dirname "$f")"; cp -p "$APP/web/dist/$f" "$tmp/dist/$f"; }; done; fi

mv "$tmp/dist" "$OUT/web/dist"; mv "$tmp/hyperliquid-server" "$OUT/hyperliquid-server"; mv "$tmp/research-compat" "$OUT/research-compat"
rev=$(cat "$SRC/.release-rev" 2>/dev/null || (git -C "$SRC" rev-parse HEAD 2>/dev/null) || echo unknown)
"$PY" -I - "$OUT" "$REL_ID" "$rev" "$(sha_of "$OUT/hyperliquid-server")" "$(go version)" <<'PYEOF'
import json, os, sys, time
out, rid, rev, sha, gov = sys.argv[1:6]
json.dump({"release_id": rid, "source_revision": rev, "binary_sha256": sha, "go_version": gov, "built_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "note": "Post-build manifest: the binary digest cannot exist before the build, so it lives here rather than in the committed release manifest."},
          open(os.path.join(out, "build-manifest.json"), "w"), indent=2)
PYEOF
( cd "$OUT" && sha256sum hyperliquid-server research-compat build-manifest.json > SHA256SUMS )
echo "built release $REL_ID at $OUT (binary $(sha_of "$OUT/hyperliquid-server" | cut -c1-12)). Nothing was activated."
