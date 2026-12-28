#!/bin/sh
# Read-only verification of an installed or staged economics engine. Changes nothing and starts nothing.
set -eu
home=${ECONOMICS_HOME:-/home/rajan}
root=${ECONOMICS_ROOT:-$home/economics-lab}
app=${1:-$root/current}
p=$app/protocols/economics_protocol_v1.json
fail=0
ok() { echo "ok    $1"; }
bad() { echo "FAIL  $1"; fail=1; }
[ -f "$p" ] && ok "frozen protocol present" || bad "frozen protocol missing"
grep -q '"max_leverage": 20' "$p" && ok "20x ceiling" || bad "leverage ceiling not 20"
grep -q '"real_trading": false' "$p" && ok "real trading off" || bad "real trading not off"
grep -q '"default_mode": "OBSERVE_ONLY"' "$p" && ok "default mode OBSERVE_ONLY" || bad "default mode is not OBSERVE_ONLY"
PYTHONDONTWRITEBYTECODE=1 python3 -I -c "import sys; sys.path.insert(0, '$app'); from economicslab import config as C; C.load_protocol(); print('protocol accepted')" && ok "protocol loads and accepts no weakened limits" || bad "protocol failed to load"
[ -f "$home/fusion-lab/state/fusion.db" ] && ok "fusion database present (read-only source)" || echo "info  fusion database not found: engine will report FUSION_UNAVAILABLE and change nothing"
for t in state locks logs reports; do [ -d "$root/$t" ] && ok "$t directory" || echo "info  $t directory not created yet"; done
ls "$home"/.config/systemd/user/jev-*economics* >/dev/null 2>&1 && bad "a unit with a jev- prefix exists for the economics engine" || ok "no jev- prefixed economics units"
[ -f "$home/jev-lab/research/runtime/economics/manifest.json" ] && ok "publication manifest present" || echo "info  nothing published yet"
n=$(ls "$home/jev-lab/research/runtime/economics/research-inbox" 2>/dev/null | wc -l)
echo "info  $n proposal file(s) waiting for Fusion's correction review"
cmp -s "$app/economicslab/economics_core.py" "$home/fusion-lab/current/economics_core.py" 2>/dev/null && ok "economics_core.py identical in fusion-lab" || echo "info  fusion-lab economics_core.py absent or different: deploy the matching fusion-lab release"
exit $fail
