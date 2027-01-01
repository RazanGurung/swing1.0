#!/bin/sh
set -eu
umask 077
app=$HOME/replay-lab/current
exec 7>"$HOME/replay-lab/locks/schedule.lock"
flock -n 7 || exit 75
task(){ /bin/sh "$app/launch.sh" timer "$@"; }
case "$1" in
  inventory) task inventory;;
  parity) task parity; python3 -IBS "$app/frozen_check.py" "$HOME/replay-lab" "$HOME";;
  baseline)
    # Previous complete UTC day with at least 24 hours after the last forecast.
    day=$(($(date -u +%s)/86400-2))
    first=$((day*6))
    last=$((first+5))
    [ "$last" -gt 124892 ] || exit 0
    if [ "$first" -le 124892 ]; then first=124893; fi
    id="baseline-abe34a3-$day"
    task run --id "$id" --first-slot "$first" --last-slot "$last" --max-events 300
    task compare "$id";;
  publish) ;;
  *) exit 64;;
esac
task publish
