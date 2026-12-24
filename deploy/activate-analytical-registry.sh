#!/bin/sh
# Activates the staged JEV binary and web bundle that serve the analytical model registry.
# Needs sudo once (restart of jev.service). Run it as the jev user: sh deploy/activate-analytical-registry.sh
#
# Why the timing guard: the JEV candle snapshot is the only observation source for the seven-day Track A research,
# the autonomous ML engine and the independent holdout. Restarting JEV near a 4h candle close can delay those
# first observations, so this script refuses to run from 10 minutes before until 35 minutes after a close.
set -eu
JEV=${JEV:-/home/rajan/jev-lab/jev}
BAR=14400
now=$(date -u +%s); since=$((now % BAR))
if [ "$since" -lt 2100 ] || [ "$since" -gt $((BAR - 600)) ]; then
  echo "Refusing: too close to a 4h candle close (${since}s since the last close). Try again between +35 min and -10 min of a close." >&2
  exit 2
fi
[ -x "$JEV/hyperliquid-server.next" ] && [ -d "$JEV/web/dist.next" ] || { echo "Nothing staged (hyperliquid-server.next / web/dist.next)." >&2; exit 1; }
ls "$HOME/jev-lab/research/runtime/registry/manifest.json" >/dev/null || { echo "Registry exporter has not published yet." >&2; exit 1; }
cd "$JEV"
cp -p hyperliquid-server hyperliquid-server.prev
rm -rf web/dist.prev; mv web/dist web/dist.prev; mv web/dist.next web/dist
mv hyperliquid-server.next hyperliquid-server
rollback() {
  echo "Rolling back to the previous binary and bundle." >&2
  rm -rf web/dist; mv web/dist.prev web/dist; mv hyperliquid-server.prev hyperliquid-server
  sudo systemctl restart jev
}
sudo systemctl restart jev
i=0
until curl -fsS -m 3 http://127.0.0.1:5001/healthz >/dev/null 2>&1; do
  i=$((i + 1)); [ "$i" -gt 40 ] && { rollback; exit 1; }; sleep 3
done
echo "jev.service is up. Waiting (up to 20 min) for readiness; the candle warm-up takes a while."
j=0
until curl -fsS -m 3 http://127.0.0.1:5001/readyz >/dev/null 2>&1; do
  j=$((j + 1)); [ "$j" -gt 240 ] && { echo "Not ready after 20 minutes; leaving the new build running. Check: journalctl -u jev -n 50" >&2; exit 3; }; sleep 5
done
curl -fsS -m 5 http://127.0.0.1:5001/api/research/analytical-models/summary | head -c 200; echo
echo "Activated. Previous build kept as hyperliquid-server.prev and web/dist.prev."
