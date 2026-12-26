#!/bin/sh
# One bounded regime-engine tick:   launch.sh <trigger: timer|manual|boot> [mode: light|heavy]
#   light = observer: read the newly closed 4h candle, classify, store, publish labels. Runs three times after each 4h close; never waits on heavy work.
#   heavy = analysis: reconstruction, mistakes, challenger research, evaluation, downstream attribution. Runs only through the shared heavy guard.
# Started by a user systemd timer through ~/jev-capacity/guard (units set Slice=jevlabs.slice); safe to run by hand (recorded as MANUAL).
# Read-only access to the existing candle store and sibling evidence; write access only to the engine's own state and its publish folder.
#
# IMPORTANT: file descriptor 9 belongs to the shared guard (it holds the heavy flock for the lifetime of this process). Never reopen fd 9 here.
set -eu
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
home=${REGIME_HOME:-/home/rajan}
root=${REGIME_ROOT:-$home/regime-lab}
app=$root/current
trigger=${1:-timer}
mode=${2:-light}
case "$mode" in light|heavy) ;; *) echo "mode must be light or heavy" >&2; exit 64;; esac
pub=$home/jev-lab/research/runtime/regime
mkdir -p "$root/state" "$root/locks" "$root/logs" "$root/artifacts" "$root/reports" "$pub"

# Landlock rules on paths that do not exist make setpriv fail, so every optional rule is added only when its path exists.
extra=""
# The existing candle store: a single read-only file, exactly as the Track B structure worker reads it. MRI never creates a candle database.
[ -f "$home/jev-lab/research/storage/jev_market.db" ] && extra="$extra --landlock-rule path-beneath:read-file:$home/jev-lab/research/storage/jev_market.db"
if [ "$mode" = heavy ]; then
  # Downstream attribution reads Central's closed trades and the weighting engine's settled observations, and the sibling engines' published status. All read-only.
  [ -d "$home/central-lab/state" ] && extra="$extra --landlock-rule path-beneath:read-file,read-dir:$home/central-lab/state"
  [ -d "$home/weighting-lab/state" ] && extra="$extra --landlock-rule path-beneath:read-file,read-dir:$home/weighting-lab/state"
  for d in risk-intelligence weighting rehabilitation execution-intelligence; do
    [ -d "$home/jev-lab/research/runtime/$d" ] && extra="$extra --landlock-rule path-beneath:read-file,read-dir:$home/jev-lab/research/runtime/$d"
  done
  runtime=270; cpu=20%
else
  runtime=120; cpu=20%
fi

exec 8>"$root/locks/launch-$mode.lock"
flock -n 8 || { echo "another $mode tick is running"; exit 0; }
# --slice keeps the inner sandbox inside the shared budget; a detached job could otherwise escape the guard's accounting.
exec /usr/bin/systemd-run --user --quiet --collect --wait --unit="regime-engine-$mode-tick" --slice=jevlabs.slice \
  --working-directory="$root" -p Type=exec -p RuntimeMaxSec=$runtime -p TimeoutStopSec=10 \
  -p NoNewPrivileges=yes -p Nice=19 -p IOSchedulingClass=idle -p CPUQuota=$cpu -p MemoryMax=256M -p TasksMax=4 \
  -p UMask=0077 -p 'SystemCallFilter=~@network-io @mount @reboot @swap @debug' -p SystemCallErrorNumber=EPERM \
  /usr/bin/setpriv --no-new-privs --landlock-access fs \
  --landlock-rule path-beneath:read-file,read-dir,execute:/usr \
  --landlock-rule path-beneath:read-file:/etc/ld.so.cache \
  --landlock-rule path-beneath:read-file:/dev/null \
  --landlock-rule path-beneath:read-file:/proc/meminfo \
  --landlock-rule path-beneath:read-file:/proc/loadavg \
  --landlock-rule path-beneath:read-file,read-dir:"$root" \
  --landlock-rule path-beneath:write-file,make-reg,make-dir,remove-file,remove-dir,truncate,refer,read-file,read-dir:"$root/state" \
  --landlock-rule path-beneath:write-file,make-reg,make-dir,remove-file,truncate,refer,read-file,read-dir:"$root/locks" \
  --landlock-rule path-beneath:write-file,make-reg,make-dir,remove-file,truncate,refer,read-file,read-dir:"$root/artifacts" \
  --landlock-rule path-beneath:write-file,make-reg,make-dir,remove-file,truncate,refer,read-file,read-dir:"$root/reports" \
  --landlock-rule path-beneath:write-file,make-reg,make-dir,remove-file,truncate,refer,read-file,read-dir:"$pub" \
  $extra \
  /usr/bin/python3 -IBS "$app/engine.py" --root "$root" --home "$home" --mode "$mode" --trigger "$trigger"
