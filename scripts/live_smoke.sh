#!/usr/bin/env bash
# Run the rebuilt release against live market data in an isolated runtime/profile.
# Chart/scanner checks use an isolated runtime without copied credentials.
set -euo pipefail
mode=${1:-all}
if [ "$#" -gt 1 ]; then
  printf 'Usage: bash scripts/live_smoke.sh [all|live|chart|scanner|book|recovery|diagnostic]\n' >&2
  exit 64
fi
case "$mode" in
  all|live|chart|scanner|book|recovery|diagnostic) ;;
  *) printf 'Unknown smoke selection: %s\n' "$mode" >&2; exit 64 ;;
esac

root=$(cd "$(dirname "$0")/.." && pwd)
port=${PEZ_SMOKE_PORT:-5002}
cdp_port=${PEZ_SMOKE_CDP_PORT:-9223}
report=${PEZ_LIVE_REPORT_DIR:-"$root/performance-results/live-smoke-$(date -u +%Y%m%dT%H%M%SZ)"}
runtime_dir=$(mktemp -d "${TMPDIR:-/tmp}/pez-live-smoke.XXXXXX")
server_pid=''
failures=0

write_summary() {
  local status=$1
  local phase=${2:-final}
  [ -f "$report/gates.tsv" ] || return 0
  python3 - "$report" "$root" "$status" "$mode" "$phase" <<'PY'
import hashlib, json, sys
from pathlib import Path
report, root = map(Path, sys.argv[1:3])
exit_code = int(sys.argv[3])
gates = [dict(zip(('name', 'status'), row.split('\t'))) for row in (report / 'gates.tsv').read_text().splitlines()]
mode = sys.argv[4]
live_gates = ['harness-tests', 'readiness', 'health', 'chart-history', 'recovery', 'chart', 'scanner', 'book']
expected = ['web-tests', 'go-race', *live_gates] if mode in ('all', 'diagnostic') else live_gates if mode == 'live' else ['harness-tests', 'readiness', 'health', mode]
if mode == 'chart':
    expected.append('chart-history')
if mode == 'diagnostic':
    expected.extend(['go-vet', 'python', 'saved-candles', 'chrome-setup', 'devtools', 'lighthouse'])
if mode == 'book':
    expected.extend(['profile-checkpoint', 'profile-restart'])
expected.append('artifacts unchanged')
artifacts = [root / 'hyperliquid-server', *sorted((root / 'web/dist').rglob('*')),
             *(root / 'scripts' / name for name in ('live_smoke.sh', 'dom_profile_live_smoke.mjs', 'recovery_live_smoke.mjs', 'chart_live_smoke.mjs', 'chart_history_live_smoke.mjs', 'scanner_live_smoke.mjs', 'setup-chrome.mjs', 'devtools_diagnostic.mjs', 'lighthouse_diagnostic.mjs', 'validate_saved_candles.py')),
             *sorted((root / 'scripts/lib').glob('*.mjs'))]
if mode in ('all', 'diagnostic'):
    artifacts.extend(sorted((root / 'web/src').rglob('*.js')))
    for directory in ('cmd', 'internal'):
        artifacts.extend(sorted((root / directory).rglob('*.go')))
fingerprints = {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in artifacts if path.is_file()}
baseline = report / 'initial-artifacts.json'
if sys.argv[5] == 'initial':
    baseline.write_text(json.dumps(fingerprints, indent=2) + '\n')
    sys.exit(0)
unchanged = baseline.exists() and json.loads(baseline.read_text()) == fingerprints
gates.append({'name': 'artifacts unchanged', 'status': 'passed' if unchanged else 'failed' if baseline.exists() else 'not-run'})
recorded = {gate['name'] for gate in gates}
gates.extend({'name': name, 'status': 'not-run'} for name in expected if name not in recorded)
effective_exit = exit_code or (0 if all(gate['status'] == 'passed' for gate in gates) else 1)
summary = {'status': 'passed' if exit_code == 0 and all(gate['status'] == 'passed' for gate in gates) else 'failed',
           'scope': mode,
           'diagnosticProfile': mode == 'diagnostic',
           'exitCode': effective_exit, 'gates': gates,
           'fundedTrading': 'Not tested; isolated runtime without copied credentials or bot state.',
           'artifacts': fingerprints}
(report / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
sys.exit(3 if effective_exit != exit_code else 0)
PY
}

cleanup() {
  local status=$?
  trap - EXIT INT TERM
  if [ -n "$server_pid" ]; then
    kill -TERM "$server_pid" 2>/dev/null || true
    wait "$server_pid" 2>/dev/null || true
  fi
  if write_summary "$status"; then
    :
  else
    local summary_status=$?
    if [ "$summary_status" -eq 3 ]; then
      printf 'Smoke artifacts changed or required gates are incomplete; summary retained: %s\n' "$report" >&2
    else
      printf 'Could not write smoke summary: %s\n' "$report" >&2
    fi
    status=1
  fi
  rm -rf "$runtime_dir"
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

mkdir -p "$report" "$runtime_dir/data"
report=$(cd "$report" && pwd)
: > "$report/gates.tsv"
printf 'Live smoke reports: %s\n' "$report"

for dependency in node go curl python3; do
  command -v "$dependency" >/dev/null || { printf 'Missing dependency: %s\n' "$dependency" >&2; exit 1; }
done
[ -x "$root/hyperliquid-server" ] && [ -f "$root/web/dist/index.html" ] || {
  printf 'Build the release first: make release\n' >&2
  exit 1
}
write_summary 0 initial

# Refuse occupied ports; never stop an operator's existing app/browser.
node --input-type=module - "$port" "$cdp_port" <<'JS'
import net from 'node:net';
const ports = process.argv.slice(2).map(Number);
if (ports.some(port => !Number.isInteger(port) || port < 1 || port > 65535)
    || ports[0] === 5001 || ports[0] === ports[1]) {
  throw new Error('Use distinct valid smoke ports; application port 5001 is reserved for the operator.');
}
for (const port of ports) {
  const occupied = await new Promise(resolve => {
    const socket = net.createConnection({ host: '127.0.0.1', port });
    const finish = value => { socket.destroy(); resolve(value); };
    socket.once('connect', () => finish(true));
    socket.once('error', () => finish(false));
    socket.setTimeout(1000, () => finish(false));
  });
  if (occupied) throw new Error(`Port ${port} is occupied; choose another smoke port.`);
}
JS

run_gate() {
  local name=$1
  shift
  if "$@" > "$report/$name.log" 2>&1; then
    printf '%s\tpassed\n' "$name" >> "$report/gates.tsv"
    printf 'PASS %s\n' "$name"
  else
    printf '%s\tfailed\n' "$name" >> "$report/gates.tsv"
    printf 'FAIL %s (see report log)\n' "$name" >&2
    failures=$((failures + 1))
  fi
}

cd "$root"
run_gate harness-tests node --test scripts/lib/*.test.mjs
# Includes all TCP-listener tests excluded in the restricted agent session.
if [ "$mode" = all ] || [ "$mode" = diagnostic ]; then
  run_gate web-tests npm --prefix web run test:run
  run_gate go-race env GOCACHE="$runtime_dir/gocache" go test -race ./... -count=1 -json
fi
if [ "$mode" = diagnostic ]; then
  run_gate go-vet env GOCACHE="$runtime_dir/gocache" go vet ./...
  run_gate python python3 -m unittest discover -s scripts -p 'test_*.py'
  run_gate saved-candles python3 scripts/validate_saved_candles.py --report "$report/saved-candles.json"
  run_gate chrome-setup node scripts/setup-chrome.mjs
  if [ ! -f "$root/.tools/chrome-for-testing/current.json" ] || ! grep -q '^chrome-setup[[:space:]]passed$' "$report/gates.tsv"; then
    printf 'Current Chrome could not be verified; live diagnostics cannot run.\n' >&2
    exit 1
  fi
  export PEZ_BROWSER
  PEZ_BROWSER=$(node -p 'JSON.parse(require("node:fs").readFileSync(".tools/chrome-for-testing/current.json","utf8")).binary')
  export PEZ_EXPECT_BROWSER_VERSION
  PEZ_EXPECT_BROWSER_VERSION=$(node -p 'JSON.parse(require("node:fs").readFileSync(".tools/chrome-for-testing/current.json","utf8")).version')
fi

ln -s "$root/web" "$runtime_dir/web"
if [ -f "$root/data/candle-snapshot.json.gz" ]; then
  cp "$root/data/candle-snapshot.json.gz" "$runtime_dir/data/candle-snapshot.json.gz"
fi

# Relative persistence stays in the new runtime. No keys or bot state are copied.
start_smoke_server() {
(
  cd "$runtime_dir"
  exec env -u PRIVATE_KEY -u PEZ_PRIVATE_KEY -u HL_QUICKNODE_WS \
    PORT="$port" PEZ_BIND_ADDR=127.0.0.1 PEZ_API_TOKEN= \
    PEZ_WEB_API_BASE_URL= PEZ_BOT_STATE_FILE=data/bot-state.json \
    TYPESAFE_API_KEY=none PEZ_TYPESAFE_API_KEY=none \
    PEZ_DOM_PROFILE_DIR="$runtime_dir/data/dom-profiles" \
    PEZ_CANDLE_SNAPSHOT_FILE="$runtime_dir/data/candle-snapshot.json.gz" \
    "$root/hyperliquid-server"
) > "$report/server.log" 2>&1 &
server_pid=$!
}
start_smoke_server
app_url="http://127.0.0.1:$port"
cdp_url="http://127.0.0.1:$cdp_port"
deadline=$((SECONDS + 300))
until curl -fsS --max-time 5 "$app_url/readyz" > "$report/readiness.json" 2>/dev/null; do
  if ! kill -0 "$server_pid" 2>/dev/null || [ "$SECONDS" -ge "$deadline" ]; then
    printf 'readiness\tfailed\n' >> "$report/gates.tsv"
    printf 'Server did not become ready; see %s/server.log\n' "$report" >&2
    exit 1
  fi
  sleep 2
done
printf 'readiness\tpassed\n' >> "$report/gates.tsv"

run_gate health curl -fsS --max-time 10 "$app_url/health"
if [ "$mode" = all ] || [ "$mode" = diagnostic ] || [ "$mode" = live ] || [ "$mode" = chart ]; then
  run_gate chart-history env PEZ_URL="$app_url" PEZ_CHART_HISTORY_SMOKE_REPORT="$report/chart-history.json" node scripts/chart_history_live_smoke.mjs
fi
if [ "$mode" = all ] || [ "$mode" = diagnostic ] || [ "$mode" = live ] || [ "$mode" = recovery ]; then
  run_gate recovery env PEZ_URL="$app_url" PEZ_CDP_URL="$cdp_url" \
    PEZ_RECOVERY_SMOKE_REPORT="$report/recovery.json" node scripts/recovery_live_smoke.mjs
fi
if [ "$mode" = book ]; then
  run_gate book env PEZ_URL="$app_url" PEZ_CDP_URL="$cdp_url" PEZ_DOM_SMOKE_SCREENSHOT_DIR="$report" node scripts/chart_live_smoke.mjs --orderbook
  run_gate profile-checkpoint env PEZ_URL="$app_url" PEZ_PROFILE_SMOKE_DIR="$runtime_dir/data/dom-profiles" PEZ_PROFILE_SMOKE_BASELINE="$report/profile-baseline.json" node scripts/dom_profile_live_smoke.mjs capture
  # Restart only the server launched by this runner, preserving its isolated data.
  kill -TERM "$server_pid"
  wait "$server_pid" || true
  server_pid=''
  start_smoke_server
  deadline=$((SECONDS + 300))
  until curl -fsS --max-time 5 "$app_url/readyz" > "$report/restart-readiness.json" 2>/dev/null; do
    if ! kill -0 "$server_pid" 2>/dev/null || [ "$SECONDS" -ge "$deadline" ]; then
      printf 'profile-restart\tfailed\n' >> "$report/gates.tsv"
      exit 1
    fi
    sleep 2
  done
  run_gate profile-restart env PEZ_URL="$app_url" PEZ_PROFILE_SMOKE_DIR="$runtime_dir/data/dom-profiles" PEZ_PROFILE_SMOKE_BASELINE="$report/profile-baseline.json" node scripts/dom_profile_live_smoke.mjs restart
fi
if [ "$mode" = all ] || [ "$mode" = diagnostic ] || [ "$mode" = live ] || [ "$mode" = chart ]; then
  run_gate chart env PEZ_URL="$app_url" PEZ_CDP_URL="$cdp_url" node scripts/chart_live_smoke.mjs
fi
if [ "$mode" = all ] || [ "$mode" = diagnostic ] || [ "$mode" = live ] || [ "$mode" = scanner ]; then
  run_gate scanner env PEZ_URL="$app_url" PEZ_CDP_URL="$cdp_url" \
    PEZ_SCANNER_SMOKE_MS="${PEZ_SCANNER_SMOKE_MS:-240000}" PEZ_SCANNER_SMOKE_BACKGROUND_MS="${PEZ_SCANNER_SMOKE_BACKGROUND_MS:-60000}" \
    PEZ_SCANNER_SMOKE_REPORT="$report/scanner.json" node scripts/scanner_live_smoke.mjs
fi
if [ "$mode" = all ] || [ "$mode" = diagnostic ] || [ "$mode" = live ]; then
  run_gate book env PEZ_URL="$app_url" PEZ_CDP_URL="$cdp_url" PEZ_DOM_SMOKE_SCREENSHOT_DIR="$report" node scripts/chart_live_smoke.mjs --orderbook
fi
if [ "$mode" = diagnostic ]; then
  run_gate devtools env PEZ_URL="$app_url" PEZ_CDP_URL="$cdp_url" \
    PEZ_DIAGNOSTIC_REPORT_DIR="$report/devtools" node scripts/devtools_diagnostic.mjs
  run_gate lighthouse env PEZ_URL="$app_url" PEZ_CDP_URL="$cdp_url" \
    PEZ_DIAGNOSTIC_REPORT_DIR="$report/devtools" node scripts/lighthouse_diagnostic.mjs
fi

printf 'Smoke run finished; inspect %s/summary.json\n' "$report"
[ "$failures" -eq 0 ]
