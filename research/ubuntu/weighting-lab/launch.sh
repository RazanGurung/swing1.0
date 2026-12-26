#!/bin/sh
# One bounded weighting-engine tick. Started by a user systemd timer; safe to run by hand (recorded as MANUAL).
# Read-only access to the protected Central ledger, write access only to the engine's own state and its publish folder.
set -eu
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
home=${WEIGHT_HOME:-/home/rajan}
root=${WEIGHT_ROOT:-$home/weighting-lab}
app=$root/current
trigger=${1:-timer}
pub=$home/jev-lab/research/runtime/weighting
mkdir -p "$root/state" "$root/locks" "$root/logs" "$root/artifacts" "$root/reports" "$pub"
# Optional sibling snapshots: a Landlock rule on a path that does not exist would make setpriv fail, so add only those that exist.
optional_rules=""
for d in regime rehabilitation attribution; do
  [ -d "$home/jev-lab/research/runtime/$d" ] && optional_rules="$optional_rules --landlock-rule path-beneath:read-file,read-dir:$home/jev-lab/research/runtime/$d"
done
exec 9>"$root/locks/launch.lock"
flock -n 9 || { echo "another tick is running"; exit 0; }
exec /usr/bin/systemd-run --user --quiet --collect --wait --unit=weighting-engine-tick \
  --working-directory="$root" -p Type=exec -p RuntimeMaxSec=270 -p TimeoutStopSec=10 \
  -p NoNewPrivileges=yes -p Nice=19 -p IOSchedulingClass=idle -p CPUQuota=20% -p MemoryMax=256M -p TasksMax=4 \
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
  --landlock-rule path-beneath:read-file,read-dir:"$home/central-lab/state" \
  $optional_rules \
  /usr/bin/python3 -IBS "$app/engine.py" --root "$root" --home "$home" --mode cycle --trigger "$trigger"
