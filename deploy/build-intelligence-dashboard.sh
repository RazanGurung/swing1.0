#!/bin/sh
# Installs a PACKAGED release into a staging directory BESIDE the running application. It never builds anything: the Go binaries and the compiled frontend come from the immutable artifact made
# by deploy/package_release.py on a workstation (the server does no Node or Go build), and both are verified against the artifact's own manifest before a single file is placed.
# It never touches web/dist of the running application, the running binary, any research engine, database or unit file.
#
#   sh build-intelligence-dashboard.sh --release-id ID --package DIR [--expect-revision SHA] [--skip-preflight]
#     DIR   an extracted release artifact (manifest/, server/, web/, research/, deployment/, migrations/, documentation/). It is only read.
#
# WRITTEN, NOT RUN under the testing freeze.
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "$HERE/lib-intelligence-dashboard.sh"
REL_ID=""; PKG=""; PRE=1; EXPECT=""
while [ $# -gt 0 ]; do case "$1" in --release-id) shift; REL_ID=${1:-};; --package) shift; PKG=${1:-};; --expect-revision) shift; EXPECT=${1:-};; --skip-preflight) PRE=0;; *) echo "unknown option $1" >&2; exit 64;; esac; shift; done
[ -n "$REL_ID" ] && [ -d "$PKG" ] || { echo "usage: $0 --release-id ID --package DIR [--expect-revision SHA]" >&2; exit 64; }
case "$REL_ID" in *[!A-Za-z0-9._-]*|"") echo "release id may contain only letters, digits, dot, dash and underscore" >&2; exit 64;; esac
[ -f "$PKG/manifest/build-manifest.json" ] && [ -x "$PKG/server/hyperliquid-server" ] && [ -s "$PKG/web/dist/index.html" ] || { echo "not a complete packaged release (no stale web/dist or source export is ever accepted)" >&2; exit 1; }

# 1. The artifact must be exactly what was packaged, for the approved revision, and the scripts running here must be the ones that shipped in it.
"$PY" -I "$PKG/deployment/package_release.py" verify --package "$PKG" ${EXPECT:+--expect-revision "$EXPECT"} || { echo "artifact verification refused; nothing was built or placed" >&2; exit 1; }
want=$("$PY" -I -c 'import json,sys; print(json.load(open(sys.argv[1] + "/manifest/build-manifest.json"))["artifacts"]["deployment/lib-intelligence-dashboard.sh"]["sha256"])' "$PKG")
[ "$(sha_of "$HERE/lib-intelligence-dashboard.sh")" = "$want" ] || { echo "the deployment scripts in use are not the ones in this artifact (stale or modified); run them from $PKG/deployment" >&2; exit 1; }

if [ "$PRE" -eq 1 ]; then
  st=$(sh "$HERE/preflight-intelligence-dashboard.sh" 2>/dev/null | tail -1 || true)
  case "$st" in SAFE_TO_BUILD|SAFE_TO_STAGE|SAFE_TO_ACTIVATE|ACTIVATION_REQUIRES_REVIEW) ;; *) echo "preflight says $st; not staging now (see: sh preflight-intelligence-dashboard.sh)" >&2; exit 3;; esac
fi
OUT="$RELEASES/$REL_ID"
mkdir -p "$RELEASES"
exec 7>"$RELEASES/.lock"; command -v flock >/dev/null && { flock -n 7 || { echo "another build or deployment holds $RELEASES/.lock" >&2; exit 1; }; }
[ ! -e "$OUT/hyperliquid-server" ] || { echo "release $REL_ID is already installed at $OUT (releases are immutable)" >&2; exit 1; }
mkdir -p "$OUT/web"
tmp=$(mktemp -d "$OUT/.build.XXXXXX"); trap 'rm -rf "$tmp"' EXIT

cp -R "$PKG/web/dist" "$tmp/dist"
cp "$PKG/server/hyperliquid-server" "$tmp/hyperliquid-server"; cp "$PKG/server/research-compat" "$tmp/research-compat"
chmod 755 "$tmp/hyperliquid-server" "$tmp/research-compat"
# 2. The new web/dist also carries every hashed asset of the one it replaces, so open browser tabs and a rollback keep working. Older assets are added AFTER the packaged files and never overwrite one.
if [ -d "$APP/web/dist" ]; then ( cd "$APP/web/dist" && find . -type f ) | while read -r f; do [ -e "$tmp/dist/$f" ] || { mkdir -p "$tmp/dist/$(dirname "$f")"; cp -p "$APP/web/dist/$f" "$tmp/dist/$f"; }; done; fi
"$PY" -I "$PKG/deployment/package_release.py" verify-installed-dist --package "$PKG" --dist "$tmp/dist" || { echo "assembled frontend does not match the artifact" >&2; exit 1; }

mv "$tmp/dist" "$OUT/web/dist"; mv "$tmp/hyperliquid-server" "$OUT/hyperliquid-server"; mv "$tmp/research-compat" "$OUT/research-compat"
printf '%s\n' "$PKG" > "$OUT/package-dir"
cp "$PKG/manifest/build-manifest.json" "$OUT/build-manifest.json"; cp "$PKG/manifest/IDENTITY" "$OUT/IDENTITY"
( cd "$OUT" && sha256sum hyperliquid-server research-compat build-manifest.json IDENTITY > SHA256SUMS )
rev=$("$PY" -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["revision"][:12])' "$OUT/build-manifest.json")
echo "staged release $REL_ID at $OUT (revision $rev). Nothing was activated."
