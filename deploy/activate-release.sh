#!/bin/sh
# Coordinated activation of a STAGED release: swaps the binary and web/dist as one pair, restarts the service once, verifies it, and puts the previous
# pair back automatically if anything fails. Research data, engines, databases, timers and the crontab are never touched.
#
#   sh activate-release.sh --release-id ID     (called by activate-intelligence-dashboard.sh --activate after its gating; refuses to run on its own
#                                                unless DASH_ACTIVATE_CONFIRMED=1 is set by that wrapper)
#
# Overridable for rehearsal: DASH_RESTART_CMD, DASH_BASE_URL, DASH_HEALTH_TRIES, DASH_READY_TRIES.
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "$HERE/lib-intelligence-dashboard.sh"
REL_ID=""
while [ $# -gt 0 ]; do case "$1" in --release-id) shift; REL_ID=${1:-};; *) echo "unknown option $1" >&2; exit 64;; esac; shift; done
[ "${DASH_ACTIVATE_CONFIRMED:-}" = 1 ] || { echo "run through activate-intelligence-dashboard.sh --activate (it applies the preflight and window gates)" >&2; exit 64; }
[ -n "$REL_ID" ] || { echo "usage: $0 --release-id ID" >&2; exit 64; }
BK="$BACKUPS/$REL_ID"; SAVE="$BK/swap"
RESTART=${DASH_RESTART_CMD:-sudo -n /usr/bin/systemctl restart jev}
HTRIES=${DASH_HEALTH_TRIES:-40}; RTRIES=${DASH_READY_TRIES:-240}
mkdir -p "$BACKUPS"
exec 9>"$BACKUPS/.activation.lock"
command -v flock >/dev/null && { flock -n 9 || { echo "another activation or rollback is running" >&2; exit 1; }; }

[ -x "$APP/hyperliquid-server.next" ] && [ -s "$APP/web/dist.next/index.html" ] || { echo "no staged pair (hyperliquid-server.next + web/dist.next)" >&2; exit 1; }
[ -f "$BK/rollback-manifest.json" ] || { echo "no rollback manifest; stage the release first" >&2; exit 1; }
[ -f "$BK/package-dir" ] && [ -d "$(cat "$BK/package-dir")/manifest" ] || { echo "no verified package is recorded for this release; the installed-release receipt is mandatory, so activation is refused before anything changes" >&2; exit 1; }
PKG=$(cat "$BK/package-dir"); RECEIPT_DIR="$RUNTIME/release"
curl --noproxy '*' -fsS -m 4 "$BASE_URL/healthz" >/dev/null || { echo "the running application is not healthy; refusing to start a swap" >&2; exit 1; }
candle_window_ok || { echo "outside the safe restart window" >&2; exit 2; }
rm -rf "$SAVE"; mkdir -p "$SAVE"
"$PY" -I "$HERE/deployment_state.py" status --journal "$JOURNAL" | grep -q '"state": "STAGED"' || { echo "the deployment journal is not in STAGED; refusing to activate over an unknown or unfinished state" >&2; exit 1; }
# The receipt of the release being replaced must stop claiming it is active before anything is swapped. A copy is kept so a rollback can put the true statement back.
rm -rf "$BK/previous-receipt"; mkdir -p "$BK/previous-receipt"
if [ -f "$RECEIPT_DIR/installed-release.json" ]; then
  cp -p "$RECEIPT_DIR/installed-release.json" "$RECEIPT_DIR/manifest.json" "$BK/previous-receipt/" || { echo "could not keep the previous receipt; refusing before any change" >&2; exit 1; }
  "$PY" -I "$HERE/deployment_state.py" receipt-status --out-dir "$RECEIPT_DIR" --status "SUPERSEDED_SWAP_IN_PROGRESS" --detail "release $REL_ID is being activated" >/dev/null || { echo "could not relabel the previous receipt; refusing before any change" >&2; exit 1; }
fi
jset ACTIVATING "swap begins" || exit 1

restore() {  # puts the previous binary and web/dist back as a pair and restarts once more
  set +e
  echo "ROLLING BACK to the previous pair" >&2
  jfail ROLLBACK_REQUIRED "$REASON"; jfail ROLLING_BACK "restoring the previous pair"
  [ -e "$SAVE/previous-server" ] && { cp -p "$SAVE/previous-server" "$APP/hyperliquid-server.restore" && mv -f "$APP/hyperliquid-server.restore" "$APP/hyperliquid-server"; }
  if [ -d "$SAVE/previous-dist" ]; then rm -rf "$SAVE/failed-dist"; [ -d "$APP/web/dist" ] && mv "$APP/web/dist" "$SAVE/failed-dist"; mv "$SAVE/previous-dist" "$APP/web/dist"; fi
  $RESTART >/dev/null 2>&1
  n=0; until curl --noproxy '*' -fsS -m 3 "$BASE_URL/healthz" >/dev/null 2>&1; do n=$((n+1)); [ "$n" -lt "$HTRIES" ] || { echo "previous pair restored but NOT healthy: inspect the service" >&2; jfail MANUAL_RECOVERY_REQUIRED "previous pair restored but not healthy"; return 1; }; sleep 3; done
  echo "previous pair restored and healthy" >&2; rm -f "$BACKUPS/ACTIVE"
  [ -f "$BK/previous-receipt/installed-release.json" ] && cp -p "$BK/previous-receipt/installed-release.json" "$BK/previous-receipt/manifest.json" "$RECEIPT_DIR/" 2>/dev/null
  jfail ROLLED_BACK "previous pair restored and healthy"; return 0
}
REASON=""
fail() { REASON="$1"; echo "activation failed: $1" >&2; restore; exit 1; }

cp -p "$APP/hyperliquid-server" "$SAVE/previous-server"
mv "$APP/web/dist" "$SAVE/previous-dist"
mv "$APP/web/dist.next" "$APP/web/dist" || fail "could not place the new frontend"
mv -f "$APP/hyperliquid-server.next" "$APP/hyperliquid-server" || fail "could not place the new binary"
$RESTART || fail "the restart command failed"
jset VERIFYING "restarted; checking health" || fail "journal refused VERIFYING"
n=0; until curl --noproxy '*' -fsS -m 3 "$BASE_URL/healthz" >/dev/null 2>&1; do n=$((n+1)); [ "$n" -lt "$HTRIES" ] || fail "not healthy after restart"; sleep 3; done
n=0; until curl --noproxy '*' -fsS -m 3 "$BASE_URL/readyz" >/dev/null 2>&1; do n=$((n+1)); [ "$n" -lt "$RTRIES" ] || fail "not ready (candle cache still warming)"; sleep 5; done
c() { curl --noproxy '*' -sS -m 6 -o /dev/null -w '%{http_code}' "$@" 2>/dev/null || echo 000; }
case "$(c "$BASE_URL/api/research/status")" in 401|403) ;; *) fail "the research API is not refusing unauthenticated requests";; esac
case "$(c "$BASE_URL/api/research/economics/summary")" in 401|403) ;; *) fail "the new routes are not registered and protected";; esac
case "$(c "$BASE_URL/")" in 200) ;; *) fail "the dashboard page is not served";; esac
case "$(c -H 'Connection: Upgrade' -H 'Upgrade: websocket' -H 'Sec-WebSocket-Version: 13' -H 'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==' "$BASE_URL/api/market-stream")" in 000|404|5??) fail "the market stream does not answer an upgrade request";; esac
# The installed frontend must be exactly the packaged one (older hashed assets may remain); a mixed generation fails the activation.
"$PY" -I "$HERE/package_release.py" verify-installed-dist --package "$PKG" --dist "$APP/web/dist" || fail "the installed frontend does not match the packaged release"
jset RECEIPT_PENDING "verified: healthy, ready, authentication enforced, frontend digest matches" || fail "journal refused RECEIPT_PENDING"
# From here the new release is running and verified. A receipt failure is NOT a reason to roll back healthy research services: the journal stays RECEIPT_PENDING (an unfinished state that
# blocks further deployments and engine starts under the guard) and `sh recover-deployment.sh --release-id ID` publishes the receipt again, idempotently.
echo "$REL_ID" > "$BACKUPS/ACTIVE"
if ! "$PY" -I "$HERE/deployment_state.py" complete --package "$PKG" --out-dir "$RECEIPT_DIR" --journal "$JOURNAL" --app "$APP" --previous-receipt "$BK/previous-receipt/installed-release.json" --engine-identities "$(engine_identities_json)"; then
  echo "INCOMPLETE: $REL_ID is running and verified, but its installed-release receipt is not confirmed. State stays RECEIPT_PENDING. Run: sh $HERE/recover-deployment.sh --release-id $REL_ID" >&2
  exit 5
fi
echo "activated $REL_ID: healthy, ready, authentication enforced, new routes protected, stream reachable, installed-release receipt verified"
