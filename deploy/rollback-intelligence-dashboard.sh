#!/bin/sh
# Journal-aware rollback of the dashboard application pair (binary + web/dist). Idempotent: it looks at what is actually installed and restores only what differs, so it is safe to run again
# after an interruption at any point. Research data, engines, databases, timers, the crontab and every other configuration are never touched, and no database backup is ever restored:
# a database rollback is a separate, coordinated operation (see ROLLBACK_AND_RECONCILIATION.md). WRITTEN, NOT RUN under the testing freeze.
#   sh rollback-intelligence-dashboard.sh --release-id ID [--restart]     # without --restart only the files are put back and the journal stays ROLLING_BACK
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "$HERE/lib-intelligence-dashboard.sh"
REL_ID=""; RESTART=0
while [ $# -gt 0 ]; do case "$1" in --release-id) shift; REL_ID=${1:-};; --restart) RESTART=1;; *) echo "unknown option $1" >&2; exit 64;; esac; shift; done
BK="$BACKUPS/$REL_ID"
[ -n "$REL_ID" ] && [ -f "$BK/rollback-manifest.json" ] || { echo "no rollback manifest for ${REL_ID:-?}" >&2; exit 1; }
# one lock for activation and rollback, the same one activate-release.sh holds
mkdir -p "$BACKUPS"; exec 9>"$BACKUPS/.activation.lock"
command -v flock >/dev/null && { flock -n 9 || { echo "another activation or rollback is running" >&2; exit 1; }; }
RECEIPT_DIR="$RUNTIME/release"
jstate() { "$PY" -I "$HERE/deployment_state.py" status --journal "$JOURNAL" | "$PY" -I -c 'import json,sys;d=json.load(sys.stdin);print(d.get("state") or "NONE", d.get("release_id") or "-")'; }
set -- $(jstate); STATE=$1; JREL=$2
case "$STATE" in
  ACTIVE|RECEIPT_PENDING|ACTIVATING|VERIFYING|ROLLBACK_REQUIRED|ROLLING_BACK|MANUAL_RECOVERY_REQUIRED) ;;
  ROLLED_BACK) echo "the journal already records a completed rollback of $JREL; nothing to do" >&2; exit 0;;
  *) echo "the journal state is $STATE: there is no activated or interrupted release to roll back" >&2; exit 1;;
esac
[ "$JREL" = "$REL_ID" ] || { echo "the journal's current deployment is $JREL, not $REL_ID; refusing an ambiguous rollback" >&2; exit 1; }

want=$("$PY" -I -c "import json,sys;print(json.load(open(sys.argv[1]))['previous_binary_sha256'])" "$BK/rollback-manifest.json")
wantdist=$("$PY" -I -c "import json,sys;print(json.load(open(sys.argv[1]))['previous_frontend_digest'])" "$BK/rollback-manifest.json")
mode=$("$PY" -I -c "import json,sys;print(json.load(open(sys.argv[1]))['binary_mode'])" "$BK/rollback-manifest.json")
[ "$(sha_of "$BK/previous-server")" = "$want" ] || { echo "backed-up binary does not match its recorded digest; refusing" >&2; exit 1; }
tmpd=$(mktemp -d "$APP/web/.rollback.XXXXXX"); trap 'rm -rf "$tmpd"' EXIT
( cd "$tmpd" && tar -xf "$BK/previous-web-dist.tar" )
[ "$(tree_digest "$tmpd/dist")" = "$wantdist" ] || { echo "backed-up frontend does not match its recorded digest; refusing" >&2; exit 1; }

# which pair is installed right now: the release being rolled back, the previous one, or something else (ambiguous: refuse, and say so in the journal)
cur_bin=$(sha_of "$APP/hyperliquid-server"); new_bin=$(sha_of "$RELEASES/$REL_ID/hyperliquid-server" 2>/dev/null || echo none)
if [ "$cur_bin" != "$want" ] && [ "$cur_bin" != "$new_bin" ]; then
  jfail MANUAL_RECOVERY_REQUIRED "installed binary matches neither the release nor its predecessor"
  echo "the installed binary matches neither $REL_ID nor the recorded previous binary; refusing to overwrite an unknown state" >&2; exit 1
fi
case "$STATE" in
  ACTIVE|RECEIPT_PENDING|ACTIVATING|VERIFYING) jset ROLLBACK_REQUIRED "rollback requested from $STATE" || exit 1; jset ROLLING_BACK "restoring the previous pair" || exit 1;;
  ROLLBACK_REQUIRED|MANUAL_RECOVERY_REQUIRED) jset ROLLING_BACK "restoring the previous pair" || exit 1;;
  ROLLING_BACK) ;;
esac
cp -p "$APP/hyperliquid-server" "$BK/replaced-by-rollback-server" 2>/dev/null || true
if [ "$cur_bin" != "$want" ]; then
  cp "$BK/previous-server" "$APP/hyperliquid-server.rollback" && chmod "$mode" "$APP/hyperliquid-server.rollback" && mv -f "$APP/hyperliquid-server.rollback" "$APP/hyperliquid-server"
fi
if [ "$(tree_digest "$APP/web/dist" 2>/dev/null || echo none)" != "$wantdist" ]; then
  [ -d "$APP/web/dist" ] && mv "$APP/web/dist" "$BK/dist-replaced-by-rollback.$(now_epoch)"
  mv "$tmpd/dist" "$APP/web/dist"
fi
rm -f "$APP/hyperliquid-server.next"; rm -rf "$APP/web/dist.next"
echo "installed binary $(sha_of "$APP/hyperliquid-server" | cut -c1-12) and web/dist $(tree_digest "$APP/web/dist" | cut -c1-12) are the previous pair"
# installation identity: put back the receipt that described the previous pair, or say that nothing is active
if [ -f "$BK/previous-receipt/installed-release.json" ]; then cp -p "$BK/previous-receipt/installed-release.json" "$BK/previous-receipt/manifest.json" "$RECEIPT_DIR/"
else "$PY" -I "$HERE/deployment_state.py" receipt-status --out-dir "$RECEIPT_DIR" --status "ROLLED_BACK_NO_PREVIOUS_RECEIPT" --detail "release $REL_ID was rolled back; no earlier receipt existed" >/dev/null 2>&1 || true; fi
rm -f "$BACKUPS/ACTIVE"
if [ "$RESTART" -ne 1 ]; then echo "files restored. The running process may still have the new binary until jev.service is restarted (safe candle window only). The journal stays ROLLING_BACK until then; rerun with --restart." >&2; exit 2; fi
candle_window_ok || { echo "files restored; NOT restarting: outside the safe candle window. Restart jev.service later from +35 min to -10 min of a 4h close, then rerun with --restart." >&2; exit 2; }
${DASH_RESTART_CMD:-sudo -n /usr/bin/systemctl restart jev}
n=0; until curl --noproxy '*' -fsS -m 3 "$BASE_URL/healthz" >/dev/null 2>&1; do n=$((n+1)); [ "$n" -lt 40 ] || { jfail MANUAL_RECOVERY_REQUIRED "previous pair restored but the service is not healthy"; echo "restarted but not healthy: inspect jev.service" >&2; exit 4; }; sleep 3; done
jset ROLLED_BACK "previous pair restored, restarted and healthy" || exit 1
echo "restarted and healthy; journal records ROLLED_BACK"
