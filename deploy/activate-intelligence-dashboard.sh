#!/bin/sh
# Stages (default) or activates a built release. Activation applies the gates below and then hands the staged pair to activate-release.sh, which swaps
# the binary and web/dist together, restarts once, verifies, and restores the previous pair automatically on failure.
#
#   sh activate-intelligence-dashboard.sh --release-id ID --stage      # copy into hyperliquid-server.next / web/dist.next and record rollback data (no restart)
#   sh activate-intelligence-dashboard.sh --release-id ID --activate   # requires sudo; refuses unless the preflight status is SAFE_TO_ACTIVATE
#   --acknowledge-review   only after a person has reviewed an ACTIVATION_REQUIRES_REVIEW result (for example an active Track A window)
#
# Never uses git reset, never deletes runtime data, never reads /etc/jev/lan.env, never touches a research engine, database, timer or crontab.
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "$HERE/lib-intelligence-dashboard.sh"
REL_ID=""; MODE=stage; ACK=0
while [ $# -gt 0 ]; do case "$1" in --release-id) shift; REL_ID=${1:-};; --stage) MODE=stage;; --activate) MODE=activate;; --acknowledge-review) ACK=1;; *) echo "unknown option $1" >&2; exit 64;; esac; shift; done
REL="$RELEASES/$REL_ID"
[ -n "$REL_ID" ] && [ -x "$REL/hyperliquid-server" ] && [ -s "$REL/web/dist/index.html" ] || { echo "release ${REL_ID:-?} is not built (run build-intelligence-dashboard.sh)" >&2; exit 1; }
BK="$BACKUPS/$REL_ID"

integrity() {  # the things that must be identical before and after
  { printf 'window=%s\n' "$(sha_of "$VERIF/window.json")"
    printf 'crontab=%s\n' "$(crontab -l 2>/dev/null | sha256sum | cut -d' ' -f1)"
    printf 'user_units=%s\n' "$(ls -1 "$DASH_HOME/.config/systemd/user" 2>/dev/null | sha256sum | cut -d' ' -f1)"
    for r in $ENGINE_ROOTS; do printf 'engine_%s=%s\n' "$r" "$(readlink "$DASH_HOME/$r/current" 2>/dev/null || echo none)"; done
    for d in $ENGINE_DIRS; do printf 'reports_%s=%s\n' "$d" "$([ -f "$RUNTIME/$d/manifest.json" ] && echo present || echo absent)"; done
  }
}

# ---- stage: non-destructive, repeatable ---
[ -e "$APP/hyperliquid-server.next" ] && [ -f "$BACKUPS/.staged-release" ] && [ "$(cat "$BACKUPS/.staged-release")" != "$REL_ID" ] && [ -z "${DASH_REPLACE_STAGED:-}" ] && { echo "another release ($(cat "$BACKUPS/.staged-release")) is already staged; refusing to overwrite it (set DASH_REPLACE_STAGED=1 to replace it deliberately)" >&2; exit 1; }
# Reuse only an identical, verified staged pair. Activation never restages.
if [ "$MODE" = activate ] || { [ -f "$BACKUPS/.staged-release" ] && [ "$(cat "$BACKUPS/.staged-release")" = "$REL_ID" ]; }; then
  [ "$(cat "$BACKUPS/.staged-release")" = "$REL_ID" ] || exit 1
  "$PY" -I "$HERE/deployment_state.py" status --journal "$JOURNAL" | "$PY" -I -c 'import json,sys
j=json.load(sys.stdin)
if (j.get("state"),j.get("release_id"),j.get("package_identity")) != ("STAGED",sys.argv[1],sys.argv[2]):
    raise SystemExit("Wrong staged release identity")' "$REL_ID" "$(cat "$REL/IDENTITY")"
  cmp "$REL/hyperliquid-server" "$APP/hyperliquid-server.next"
  cmp "$REL/package-dir" "$BK/package-dir"
  "$PY" -I "$HERE/package_release.py" verify-installed-dist --package "$(cat "$REL/package-dir")" --dist "$APP/web/dist.next"
  [ "$MODE" = stage ] && exit 0
else
mkdir -p "$BK"
[ "$MODE" = stage ] && { "$PY" -I "$HERE/deployment_state.py" begin --journal "$JOURNAL" --release-id "$REL_ID" --revision "$(cat "$REL/IDENTITY" >/dev/null 2>&1; "$PY" -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["revision"])' "$REL/build-manifest.json")" --package-identity "$(cat "$REL/IDENTITY")" || exit 1; }
if [ ! -f "$BK/rollback-manifest.json" ]; then
  integrity > "$BK/integrity-before.txt"
  cp -p "$APP/hyperliquid-server" "$BK/previous-server"
  ( cd "$APP/web" && tar -cf "$BK/previous-web-dist.tar" dist )
  "$PY" -I - "$BK" "$APP" "$REL_ID" "$(sha_of "$APP/hyperliquid-server")" "$(tree_digest "$APP/web/dist")" "$(git -C "$APP" rev-parse HEAD 2>/dev/null || echo unknown)" <<'PYEOF'
import json, os, stat, sys, time
bk, app, rid, bsha, wdig, rev = sys.argv[1:7]
st = os.stat(os.path.join(app, "hyperliquid-server"))
json.dump({"release_id": rid, "recorded_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "previous_application_revision": rev,
           "previous_binary_sha256": bsha, "previous_binary_backup": os.path.join(bk, "previous-server"), "previous_frontend_digest": wdig,
           "previous_frontend_backup": os.path.join(bk, "previous-web-dist.tar"), "binary_mode": format(stat.S_IMODE(st.st_mode), "o"), "binary_owner_uid": st.st_uid,
           "configuration_changed_by_this_release": [], "restart": "jev.service must be restarted to run the previous binary; do it inside the safe candle window",
           "research_data": "never restored or modified by a dashboard rollback"}, open(os.path.join(bk, "rollback-manifest.json"), "w"), indent=2)
PYEOF
  echo "rollback data recorded in $BK"
fi
rm -rf "$APP/web/dist.next"; cp -R "$REL/web/dist" "$APP/web/dist.next"
cp -p "$REL/hyperliquid-server" "$APP/hyperliquid-server.next"
echo "$REL_ID" > "$BACKUPS/.staged-release"
[ -f "$REL/package-dir" ] && cp "$REL/package-dir" "$BK/package-dir"
jset BACKED_UP "rollback data recorded" && jset STAGED "pair staged beside the running application" || exit 1
echo "staged release $REL_ID (hyperliquid-server.next, web/dist.next). The running service is unchanged."
[ "$MODE" = stage ] && exit 0

fi

# ---- activate: gated -------------------------------------------------------------------------------------------------------------------------
st=$(sh "$HERE/preflight-intelligence-dashboard.sh" --release-id "$REL_ID" 2>/dev/null | tail -1 || true)
case "$st" in
  SAFE_TO_ACTIVATE) ;;
  ACTIVATION_REQUIRES_REVIEW) [ "$ACK" -eq 1 ] || { echo "preflight says ACTIVATION_REQUIRES_REVIEW. Review it, then repeat with --acknowledge-review." >&2; exit 2; };;
  *) echo "preflight says $st; not activating" >&2; exit 3;;
esac
candle_window_ok || { echo "Outside the safe restart window of the 4h candle; not activating" >&2; exit 3; }
echo "$REL_ID" > "$BK/activating"
DASH_ACTIVATE_CONFIRMED=1 ${DASH_ACTIVATE_CMD:-sh "$HERE/activate-release.sh" --release-id "$REL_ID"} || { rc=$?; echo "activation did not complete (exit $rc); the deployment journal records where it stopped. Use recover-deployment.sh or rollback-intelligence-dashboard.sh" >&2; exit "$rc"; }
integrity > "$BK/integrity-after.txt"
if cmp -s "$BK/integrity-before.txt" "$BK/integrity-after.txt"; then echo "integrity unchanged"; else echo "WARNING: integrity records differ, see $BK" >&2; diff "$BK/integrity-before.txt" "$BK/integrity-after.txt" >&2 || true; fi
rm -f "$BK/activating"
echo "activated. Verify with: sh $HERE/verify-intelligence-dashboard.sh --release-id $REL_ID"
