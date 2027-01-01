#!/bin/sh
set -eu
# SUPERSEDED by the V3 package flow (package_release.py -> build-intelligence-dashboard.sh -> activate-intelligence-dashboard.sh). It swaps whatever web/dist.next happens to contain, so it could
# silently install an older frontend. It is refused unless an operator deliberately sets DASH_ALLOW_LEGACY_ACTIVATION=1 for a V2 rehearsal.
[ "${DASH_ALLOW_LEGACY_ACTIVATION:-}" = 1 ] || { echo "refused: activate-analytical-registry.sh is superseded by the V3 package flow (no verified package identity)" >&2; exit 64; }
cd /home/rajan/jev-lab/jev
exec 9>../registry-ops/activation.lock
flock -n 9 || exit 1
base=http://192.168.1.97:5001
window(){
    since=$(( $(date -u +%s) % 14400 ))
    if [ "$since" -lt 2100 ] || [ "$since" -ge 13800 ]; then
        echo "Outside the safe activation window" >&2; exit 2
    fi
}
window
test -x hyperliquid-server.next
test -s web/dist.next/index.html
test -s ../research/runtime/registry/manifest.json
curl --noproxy '*' -fsS -m 4 "$base/healthz" >/dev/null
python3 -IBS ../registry-ops/check.py
if ! sudo -v; then echo "Sudo authentication required. No deployment changes made." >&2; exit 1; fi
sudo -n -l /usr/bin/systemctl restart jev >/dev/null
window
save=$(mktemp -d ../backups/registry-activation.XXXXXXXX)
echo "Previous build: $save"
cp -p hyperliquid-server "$save/previous-server"
rollback(){
    trap - EXIT HUP INT TERM
    set +e
    if [ -d "$save/previous-web" ]; then
        if [ -d web/dist ]; then mv web/dist web/dist.next || exit 1; fi
        mv "$save/previous-web" web/dist || exit 1
    fi
    if [ ! -e hyperliquid-server.next ]; then
        cp -p hyperliquid-server hyperliquid-server.next || exit 1
        mv "$save/previous-server" hyperliquid-server || exit 1
        sudo /usr/bin/systemctl restart jev || exit 1
    fi
    echo "Restored previous files. Check jev.service." >&2
    exit 1
}
trap rollback EXIT HUP INT TERM
mv web/dist "$save/previous-web"
mv web/dist.next web/dist
mv hyperliquid-server.next hyperliquid-server
sudo -n /usr/bin/systemctl restart jev
attempt=0
until curl --noproxy '*' -fsS -m 3 "$base/healthz" >/dev/null 2>&1; do
    attempt=$((attempt+1)); [ "$attempt" -lt 40 ] || exit 1
    sleep 3
done
trap - EXIT HUP INT TERM
echo "Healthy. Waiting for the candle cache."
attempt=0
until curl --noproxy '*' -fsS -m 3 "$base/readyz" >/dev/null 2>&1; do
    attempt=$((attempt+1)); [ "$attempt" -lt 240 ] || { echo "Still warming. Inspect jev.service." >&2; exit 3; }
    sleep 5
done
code=$(curl --noproxy '*' -sS -m 6 -o /dev/null -w '%{http_code}' "$base/api/research/analytical-models/summary")
case "$code" in
200) echo "JEV ready. Registry summary available.";;
401|403) echo "JEV ready. Check the registry from an authenticated dashboard session.";;
*) echo "JEV ready but registry returned HTTP $code" >&2; exit 4;;
esac
