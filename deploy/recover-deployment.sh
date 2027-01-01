#!/bin/sh
# Decides what to do after an interrupted deployment by reading the journal and the installed files, never by assuming. WRITTEN, NOT RUN under the testing freeze.
#   sh recover-deployment.sh --release-id ID [--restart]
#     RECEIPT_PENDING / ACTIVE with a missing or stale receipt -> publish and verify the receipt again (the running application is left alone)
#     ACTIVATING, VERIFYING, ROLLBACK_REQUIRED, ROLLING_BACK, MANUAL_RECOVERY_REQUIRED -> rollback-intelligence-dashboard.sh (idempotent)
#     anything else -> report only
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
. "$HERE/lib-intelligence-dashboard.sh"
REL_ID=""; RESTART=""
while [ $# -gt 0 ]; do case "$1" in --release-id) shift; REL_ID=${1:-};; --restart) RESTART="--restart";; *) echo "unknown option $1" >&2; exit 64;; esac; shift; done
[ -n "$REL_ID" ] || { echo "usage: $0 --release-id ID [--restart]" >&2; exit 64; }
BK="$BACKUPS/$REL_ID"
STATE=$("$PY" -I "$HERE/deployment_state.py" status --journal "$JOURNAL" | "$PY" -I -c 'import json,sys;print(json.load(sys.stdin).get("state") or "NONE")')
echo "journal state: $STATE"
case "$STATE" in
  RECEIPT_PENDING|ACTIVE)
    [ -f "$BK/package-dir" ] || { echo "no recorded package for $REL_ID; cannot rebuild the receipt" >&2; exit 1; }
    "$PY" -I "$HERE/deployment_state.py" complete --package "$(cat "$BK/package-dir")" --out-dir "$RUNTIME/release" --journal "$JOURNAL" --app "$APP" --previous-receipt "$BK/previous-receipt/installed-release.json" --engine-identities "$(engine_identities_json)";;
  ACTIVATING|VERIFYING|ROLLBACK_REQUIRED|ROLLING_BACK|MANUAL_RECOVERY_REQUIRED)
    exec sh "$HERE/rollback-intelligence-dashboard.sh" --release-id "$REL_ID" $RESTART;;
  *) echo "nothing to recover in state $STATE";;
esac
