#!/bin/sh
# One bounded replay task:   launch.sh <trigger: timer|manual|boot> <task: inventory|publish>
#   inventory  light  audit the canonical stores (read-only) and record one immutable coverage run.
#   publish    light  atomically publish the read-only summary for the Research Lab.
# `run` (an experiment) is deliberately NOT a timer task yet: it needs an explicit experiment id and slot range and, when scheduled, must go through the shared heavy guard.
# HISTORICAL RESEARCH ONLY. Read-only access to every market store; write access only to the replay lab's own state and its publish folder.
set -eu
home=${REPLAY_HOME:-/home/rajan}
root=${REPLAY_ROOT:-$home/replay-lab}
app=$root/current
trigger=${1:-timer}
task=${2:-inventory}
case "$task" in inventory|publish) ;; *) echo "task must be inventory or publish" >&2; exit 64;; esac
mkdir -p "$root/state" "$root/locks" "$root/logs" "$home/jev-lab/research/runtime/replay"
cd "$app"
PYTHONDONTWRITEBYTECODE=1 exec python3 -I -m replaylab "$task" --root "$root" --home "$home"
