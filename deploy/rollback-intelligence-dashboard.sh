#!/bin/sh
# Restores the previous application binary and web/dist recorded when the release was staged. Research data, engines, databases, timers, the
# crontab and every other configuration are never touched, and no database backup is ever restored.
#   sh rollback-intelligence-dashboard.sh --release-id ID [--restart]     # without --restart only the files are put back
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "$HERE/lib-intelligence-dashboard.sh"
REL_ID=""; RESTART=0
while [ $# -gt 0 ]; do case "$1" in --release-id) shift; REL_ID=${1:-};; --restart) RESTART=1;; *) echo "unknown option $1" >&2; exit 64;; esac; shift; done
BK="$BACKUPS/$REL_ID"
[ -n "$REL_ID" ] && [ -f "$BK/rollback-manifest.json" ] || { echo "no rollback manifest for ${REL_ID:-?}" >&2; exit 1; }
want=$("$PY" -I -c "import json,sys;print(json.load(open(sys.argv[1]))['previous_binary_sha256'])" "$BK/rollback-manifest.json")
[ "$(sha_of "$BK/previous-server")" = "$want" ] || { echo "backed-up binary does not match its recorded digest; refusing" >&2; exit 1; }
tmpd=$(mktemp -d "$APP/web/.rollback.XXXXXX"); trap 'rm -rf "$tmpd"' EXIT
( cd "$tmpd" && tar -xf "$BK/previous-web-dist.tar" )
mode=$("$PY" -I -c "import json,sys;print(json.load(open(sys.argv[1]))['binary_mode'])" "$BK/rollback-manifest.json")
cp -p "$APP/hyperliquid-server" "$BK/replaced-by-rollback-server" 2>/dev/null || true
cp "$BK/previous-server" "$APP/hyperliquid-server.rollback" && chmod "$mode" "$APP/hyperliquid-server.rollback" && mv -f "$APP/hyperliquid-server.rollback" "$APP/hyperliquid-server"
# web/dist: swap the directory, keep the one being replaced for inspection.
[ -d "$APP/web/dist" ] && mv "$APP/web/dist" "$BK/dist-replaced-by-rollback.$(now_epoch)"
mv "$tmpd/dist" "$APP/web/dist"
rm -f "$APP/hyperliquid-server.next"; rm -rf "$APP/web/dist.next"
echo "restored binary $(sha_of "$APP/hyperliquid-server" | cut -c1-12) and web/dist $(tree_digest "$APP/web/dist" | cut -c1-12)"
if [ "$RESTART" -eq 1 ]; then
  candle_window_ok || { echo "files restored; NOT restarting: outside the safe candle window. Restart jev.service later from +35 min to -10 min of a 4h close." >&2; exit 2; }
  ${DASH_RESTART_CMD:-sudo -n /usr/bin/systemctl restart jev}
  n=0; until curl --noproxy '*' -fsS -m 3 "$BASE_URL/healthz" >/dev/null 2>&1; do n=$((n+1)); [ "$n" -lt 40 ] || { echo "restarted but not healthy: inspect jev.service" >&2; exit 4; }; sleep 3; done
  echo "restarted and healthy"
else echo "files restored. The running process still has the new binary until jev.service is restarted (safe candle window only)."; fi
rm -f "$BACKUPS/ACTIVE"
