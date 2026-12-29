#!/bin/sh
# Rehearses preflight, stage, activation gating and rollback inside a throw-away directory with stand-in binaries and a local fake health endpoint.
# Touches nothing outside the temporary directory: no Ubuntu path, no service, no sudo, no network beyond 127.0.0.1.
#   sh deploy/test-intelligence-dashboard.sh
set -u
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
T=$(mktemp -d); PY=${DASH_PYTHON:-python3}; command -v "$PY" >/dev/null || PY=python
FAIL=0; N=0
ok()  { N=$((N+1)); printf 'ok   %s\n' "$1"; }
bad() { N=$((N+1)); FAIL=$((FAIL+1)); printf 'FAIL %s\n' "$1"; }
expect() { if [ "$2" = "$3" ]; then ok "$1"; else bad "$1 (wanted '$3', got '$2')"; fi; }
SRV=""; trap '[ -n "$SRV" ] && kill "$SRV" 2>/dev/null; rm -rf "$T"' EXIT

H=$T/home; LAB=$H/jev-lab; APP=$LAB/jev
mkdir -p "$APP/web/dist" "$APP/deploy" "$LAB/verification" "$LAB/research/runtime/rehabilitation" "$LAB/research/runtime/weighting" "$LAB/research/runtime/risk-intelligence" "$LAB/research/runtime/execution-intelligence" "$LAB/research/runtime/regime" "$LAB/research/runtime/fusion" "$LAB/releases/intelligence-dashboard" "$H/rehabilitation-lab/releases/r1" "$LAB/history"
printf 'old-binary' > "$APP/hyperliquid-server"; chmod 755 "$APP/hyperliquid-server"
printf '<html>old</html>' > "$APP/web/dist/index.html"; printf 'old-asset' > "$APP/web/dist/old.js"
printf '{"start":"2026-12-24T17:24:00Z"}' > "$LAB/verification/window.json"
printf '{"status":"OK","compromised":false,"latest":{"changed_files":0}}' > "$LAB/verification/report.json"
ln -s "$H/rehabilitation-lab/releases/r1" "$H/rehabilitation-lab/current"
for d in rehabilitation weighting risk-intelligence execution-intelligence regime fusion; do printf '{}' > "$LAB/research/runtime/$d/manifest.json"; echo data > "$LAB/research/runtime/$d/keep.json"; done
echo evidence > "$LAB/history/evidence.db"

# a fake health endpoint on a free port
PORT=$($PY -c "import socket;s=socket.socket();s.bind(('127.0.0.1',0));print(s.getsockname()[1])")
$PY -c "
import http.server,sys
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(s):
        c = 401 if s.path.startswith('/api/research') else (101 if s.path.startswith('/api/market-stream') else 200)
        s.send_response(c); s.end_headers(); s.wfile.write(b'ok')
    def log_message(*a): pass
http.server.HTTPServer(('127.0.0.1',$PORT),H).serve_forever()" &
SRV=$!; sleep 1

# a built release
R=$LAB/releases/intelligence-dashboard/rel1; mkdir -p "$R/web/dist"
printf 'new-binary' > "$R/hyperliquid-server"; chmod 755 "$R/hyperliquid-server"; printf '<html>new</html>' > "$R/web/dist/index.html"; printf 'new-asset' > "$R/web/dist/new.js"
BS=$(sha256sum "$R/hyperliquid-server" | cut -d' ' -f1)
printf '{"binary_sha256":"%s"}' "$BS" > "$R/build-manifest.json"

export DASH_ALLOW_NON_ELF=1 DASH_HOME=$H DASH_PYTHON=$PY DASH_BASE_URL=http://127.0.0.1:$PORT
SNAP() { ( cd "$LAB" && find research history verification -type f | LC_ALL=C sort | while read -r f; do sha256sum "$f"; done; readlink "$H/rehabilitation-lab/current" ) | sha256sum | cut -d' ' -f1; }
BEFORE=$(SNAP)
# 2026-12-26 is inside the Track A window; 14400*k+3000 = inside the candle window, 14400*k+600 = outside
IN=$(( ( $(date -u -d 2026-12-26T00:00:00Z +%s) / 14400 ) * 14400 + 3000 )); OUT=$(( IN - 2400 ))
AFTER_WINDOW=$(( $(date -u -d 2027-01-02T00:00:00Z +%s) / 14400 * 14400 + 3000 ))

pf() { DASH_NOW_EPOCH=$1 sh "$HERE/preflight-intelligence-dashboard.sh" ${2:+--release-id "$2"} 2>/dev/null | tail -1; }
expect "preflight inside Track A window, unstaged: build or stage only" "$(pf $IN | sed 's/SAFE_TO_BUILD/SAFE_TO_STAGE/')" SAFE_TO_STAGE
expect "preflight inside Track A window, staged: requires review" "$(pf $IN rel1)" ACTIVATION_REQUIRES_REVIEW
expect "preflight outside the candle window: blocked" "$(pf $OUT rel1)" BLOCKED
expect "preflight after the Track A window: safe to activate" "$(pf $AFTER_WINDOW rel1)" SAFE_TO_ACTIVATE
printf '{"status":"COMPROMISED","compromised":true,"latest":{"changed_files":3}}' > "$LAB/verification/report.json"
expect "preflight refuses when the verification reports compromise" "$(pf $AFTER_WINDOW rel1)" BLOCKED
printf '{"status":"OK","compromised":false,"latest":{"changed_files":0}}' > "$LAB/verification/report.json"
printf 'tampered' > "$R/hyperliquid-server"
expect "preflight refuses a binary that does not match its build manifest" "$(pf $AFTER_WINDOW rel1)" BLOCKED
printf 'new-binary' > "$R/hyperliquid-server"

# stage
DASH_NOW_EPOCH=$IN sh "$HERE/activate-intelligence-dashboard.sh" --release-id rel1 --stage >/dev/null 2>&1; expect "stage exits cleanly" "$?" 0
expect "stage leaves the running binary alone" "$(cat "$APP/hyperliquid-server")" old-binary
expect "stage places the new binary beside it" "$(cat "$APP/hyperliquid-server.next")" new-binary
[ -f "$LAB/backups/dashboard/rel1/rollback-manifest.json" ] && ok "rollback manifest recorded" || bad "rollback manifest recorded"
DASH_NOW_EPOCH=$IN sh "$HERE/activate-intelligence-dashboard.sh" --release-id rel1 --stage >/dev/null 2>&1; expect "stage is repeatable" "$?" 0
expect "second stage keeps the original rollback data" "$(cat "$LAB/backups/dashboard/rel1/previous-server")" old-binary

# activation gating
DASH_NOW_EPOCH=$IN sh "$HERE/activate-intelligence-dashboard.sh" --release-id rel1 --activate >/dev/null 2>&1; expect "activation inside Track A without acknowledgement is refused" "$?" 2
DASH_NOW_EPOCH=$OUT sh "$HERE/activate-intelligence-dashboard.sh" --release-id rel1 --activate --acknowledge-review >/dev/null 2>&1; expect "activation outside the candle window is refused even when acknowledged" "$?" 3
expect "refused activation changed nothing" "$(cat "$APP/hyperliquid-server")" old-binary
cat > "$T/fake-activate.sh" <<EOA
#!/bin/sh
mv -f "$APP/hyperliquid-server.next" "$APP/hyperliquid-server" && rm -rf "$APP/web/dist" && mv "$APP/web/dist.next" "$APP/web/dist"
EOA
DASH_NOW_EPOCH=$IN DASH_ACTIVATE_CMD="sh $T/fake-activate.sh" sh "$HERE/activate-intelligence-dashboard.sh" --release-id rel1 --activate --acknowledge-review >/dev/null 2>&1; expect "acknowledged activation in the candle window succeeds" "$?" 0
expect "new binary is live after activation" "$(cat "$APP/hyperliquid-server")" new-binary

# rollback
DASH_NOW_EPOCH=$OUT sh "$HERE/rollback-intelligence-dashboard.sh" --release-id rel1 --restart >/dev/null 2>&1; expect "rollback files restored but restart refused outside the window (exit 2)" "$?" 2
expect "old binary restored" "$(cat "$APP/hyperliquid-server")" old-binary
expect "old web/dist restored" "$(cat "$APP/web/dist/old.js")" old-asset
[ ! -e "$APP/web/dist/new.js" ] && ok "release assets removed from web/dist" || bad "release assets removed from web/dist"
expect "rollback keeps the mode" "$(stat -c %a "$APP/hyperliquid-server")" 755
DASH_NOW_EPOCH=$IN sh "$HERE/rollback-intelligence-dashboard.sh" --release-id nope >/dev/null 2>&1; expect "rollback of an unknown release fails" "$?" 1

# the real coordinated activation: success, then automatic pair rollback on failure
DASH_NOW_EPOCH=$IN sh "$HERE/activate-intelligence-dashboard.sh" --release-id rel1 --stage >/dev/null 2>&1
expect "staging a second time after rollback works" "$(cat "$APP/hyperliquid-server.next")" new-binary
DASH_NOW_EPOCH=$IN DASH_RESTART_CMD=true DASH_HEALTH_TRIES=2 DASH_READY_TRIES=2 sh "$HERE/activate-intelligence-dashboard.sh" --release-id rel1 --activate --acknowledge-review >/dev/null 2>&1
expect "coordinated activation succeeds and verifies the stand-in server" "$?" 0
expect "binary and frontend were swapped as a pair (binary)" "$(cat "$APP/hyperliquid-server")" new-binary
expect "binary and frontend were swapped as a pair (frontend)" "$(cat "$APP/web/dist/new.js")" new-asset
expect "ACTIVE marker names the release" "$(cat "$LAB/backups/dashboard/ACTIVE")" rel1
DASH_NOW_EPOCH=$IN sh "$HERE/rollback-intelligence-dashboard.sh" --release-id rel1 >/dev/null 2>&1
DASH_NOW_EPOCH=$IN sh "$HERE/activate-intelligence-dashboard.sh" --release-id rel1 --stage >/dev/null 2>&1
DASH_NOW_EPOCH=$IN DASH_RESTART_CMD=false DASH_HEALTH_TRIES=2 sh "$HERE/activate-intelligence-dashboard.sh" --release-id rel1 --activate --acknowledge-review >/dev/null 2>&1
expect "a failed restart makes activation fail" "$?" 1
expect "automatic rollback restored the previous binary" "$(cat "$APP/hyperliquid-server")" old-binary
expect "automatic rollback restored the previous frontend" "$(cat "$APP/web/dist/old.js")" old-asset
[ ! -e "$LAB/backups/dashboard/ACTIVE" ] && ok "no ACTIVE marker after a failed activation" || bad "no ACTIVE marker after a failed activation"
DASH_NOW_EPOCH=$IN sh "$HERE/rollback-intelligence-dashboard.sh" --release-id rel1 >/dev/null 2>&1

# a different release cannot replace one that is already staged without saying so
DASH_NOW_EPOCH=$IN sh "$HERE/activate-intelligence-dashboard.sh" --release-id rel1 --stage >/dev/null 2>&1
cp -R "$R" "$LAB/releases/intelligence-dashboard/rel2"; mkdir -p "$LAB/backups/dashboard"
DASH_NOW_EPOCH=$IN sh "$HERE/activate-intelligence-dashboard.sh" --release-id rel2 --stage >/dev/null 2>&1; expect "a second release cannot overwrite the staged one" "$?" 1
rm -f "$APP/hyperliquid-server.next" "$LAB/backups/dashboard/.staged-release"; rm -rf "$APP/web/dist.next"

# a required reporting directory that disappears needs a human decision
mv "$LAB/research/runtime/fusion" "$T/fusion-away"
expect "missing required reporting directory requires review" "$(pf $AFTER_WINDOW rel1)" ACTIVATION_REQUIRES_REVIEW
mv "$T/fusion-away" "$LAB/research/runtime/fusion"

# nothing protected moved
expect "research data, history, verification and engine links are byte-identical" "$(SNAP)" "$BEFORE"
echo "rehearsal: $N checks, $FAIL failed"; [ "$FAIL" -eq 0 ]
