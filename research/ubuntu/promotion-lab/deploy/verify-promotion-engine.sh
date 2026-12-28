#!/bin/sh
# Read-only verification of an installed or staged promotion controller. Changes nothing and starts nothing.
set -eu
home=${PROMOTION_HOME:-/home/rajan}
root=${PROMOTION_ROOT:-$home/promotion-lab}
app=${1:-$root/current}
p=$app/protocols/promotion_protocol_v1.json
fail=0
ok() { echo "ok    $1"; }
bad() { echo "FAIL  $1"; fail=1; }
[ -f "$p" ] && ok "frozen protocol present" || bad "frozen protocol missing"
grep -q '"max_leverage": 20' "$p" && ok "20x ceiling" || bad "leverage ceiling not 20"
grep -q '"real_trading": false' "$p" && ok "real trading off" || bad "real trading not off"
grep -q '"default_mode": "OBSERVE_ONLY"' "$p" && ok "default mode OBSERVE_ONLY" || bad "default mode is not OBSERVE_ONLY"
PYTHONDONTWRITEBYTECODE=1 python3 -I -c "import sys; sys.path.insert(0, '$app'); from promotionlab import config as C; C.load_protocol(); print('protocol accepted')" && ok "protocol loads and accepts no weakened limits" || bad "protocol failed to load"
[ -f "$home/fusion-lab/state/fusion.db" ] && ok "fusion database present (read-only source)" || echo "info  fusion database not found: controller will report FUSION_UNAVAILABLE and change nothing"
for t in state locks logs reports; do [ -d "$root/$t" ] && ok "$t directory" || echo "info  $t directory not created yet"; done
ls "$home"/.config/systemd/user/jev-*promotion* >/dev/null 2>&1 && bad "a unit with a jev- prefix exists for the promotion controller" || ok "no jev- prefixed promotion units"
[ -f "$home/jev-lab/research/runtime/promotion/manifest.json" ] && ok "publication manifest present" || echo "info  nothing published yet"
n=$(ls "$home/jev-lab/research/runtime/promotion/requests" 2>/dev/null | wc -l)
echo "info  $n request file(s) waiting for Fusion's receiver"
exit $fail
