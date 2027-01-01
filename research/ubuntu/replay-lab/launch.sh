#!/bin/sh
# One bounded replay task:   launch.sh <trigger: timer|manual|boot> <task: inventory|publish|run|parity|compare> [arguments]
#   inventory  light  audit the canonical stores (read-only) and record one immutable coverage run.
#   publish    light  atomically publish the read-only summary for the Research Lab.
#   run        heavy  one experiment (--id, --first-slot, --last-slot, --max-events); scheduled only through scheduled.sh, which takes its own lock and bounds the event budget.
#   parity     light  first-recorded live candles against the canonical archive (check_live.py).
#   compare    light  a stored experiment against the live decisions, by experiment id (compare_live.py).
# Every task takes the replay lock and exits 75 when another one holds it; nothing waits.
# HISTORICAL RESEARCH ONLY. Read-only access to every market store; write access only to the replay lab's own state and its publish folder.
set -eu
home=${REPLAY_HOME:-/home/rajan}
root=${REPLAY_ROOT:-$home/replay-lab}
app=$root/current
trigger=${1:-timer}
task=${2:-inventory}
case "$task" in inventory|publish|run|parity|compare) ;; *) echo "task must be inventory, publish, run, parity or compare" >&2; exit 64;; esac
mkdir -p "$root/state" "$root/locks" "$root/logs" "$home/jev-lab/research/runtime/replay"
cd "$app"
exec 8>"$root/locks/replay.lock"
flock -n 8 || exit 75
shift 2
if [ "$task" = compare ]; then exec python3 -IBS "$app/compare_live.py" "$root" "$home" "$1"; fi
if [ "$task" = parity ]; then exec python3 -IBS "$app/check_live.py" "$root" "$home"; fi
exec python3 -IBS "$app/run.py" "$task" --root "$root" --home "$home" "$@"
