#!/bin/sh
# Read-only verification of an installed or staged replay engine. Changes nothing and starts nothing.
set -eu
home=${REPLAY_HOME:-/home/rajan}
root=${REPLAY_ROOT:-$home/replay-lab}
app=${1:-$root/current}
fail=0
ok() { echo "ok    $1"; }
bad() { echo "FAIL  $1"; fail=1; }
[ -f "$app/protocols/replay_protocol_v1.json" ] && ok "frozen protocol present" || bad "frozen protocol missing"
grep -q '"max_leverage": 20' "$app/protocols/replay_protocol_v1.json" && ok "20x ceiling" || bad "leverage ceiling not 20"
grep -q '"production_activation": false' "$app/protocols/replay_protocol_v1.json" && ok "production activation off" || bad "production activation not off"
PYTHONDONTWRITEBYTECODE=1 python3 -I -c "import sys; sys.path.insert(0, '$app'); from replaylab import config as C; p, s = C.load_protocol(); print('protocol sha', s)" && ok "protocol loads and accepts no weakened limits" || bad "protocol failed to load"
for t in state locks logs; do [ -d "$root/$t" ] && ok "$t directory" || echo "info  $t directory not created yet"; done
ls "$home"/.config/systemd/user/jev-*replay* >/dev/null 2>&1 && bad "a unit with a jev- prefix exists for the replay engine" || ok "no jev- prefixed replay units"
[ -f "$home/jev-lab/research/runtime/replay/manifest.json" ] && ok "publication manifest present" || echo "info  nothing published yet"
exit $fail
