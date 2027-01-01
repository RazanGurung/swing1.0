#!/bin/sh
# One bounded rehabilitation-engine tick. Started by a user systemd timer; safe to run by hand (recorded as MANUAL).
# Read-only access to the protected evaluation databases, write access only to the engine's own state and its publish folder.
set -eu
# Startup migration protection: an existing database with pending migrations is never upgraded by an engine start (coordinated migration only). See deploy/migration_orchestrator.py.
export JEV_REQUIRE_MIGRATION_AUTHORIZATION=1
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
home=${REHAB_HOME:-/home/rajan}
root=${REHAB_ROOT:-$home/rehabilitation-lab}
app=$root/current
trigger=${1:-timer}
pub=$home/jev-lab/research/runtime/rehabilitation
mkdir -p "$root/state" "$root/locks" "$root/logs" "$root/artifacts" "$root/reports" "$pub"
# Optional Market Regime Intelligence labels (read-only). A Landlock rule on a path that does not exist makes setpriv fail, so the rule exists only when the folder does.
extra=""
[ -d "$home/jev-lab/research/runtime/regime" ] && extra="--landlock-rule path-beneath:read-file,read-dir:$home/jev-lab/research/runtime/regime"
exec 9>"$root/locks/launch.lock"
flock -n 9 || { echo "another tick is running"; exit 0; }
exec /usr/bin/systemd-run --user --quiet --collect --wait --unit=rehabilitation-engine-tick \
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
  --landlock-rule path-beneath:read-file:"$home/ml-evaluation/state/models.db" \
  --landlock-rule path-beneath:read-file:"$home/ml-evaluation/state/report.json" \
  --landlock-rule path-beneath:read-file:"$home/trackb-ml/state/research.sqlite" \
  --landlock-rule path-beneath:read-file:"$home/trackb-ml/ml/design.json" \
  --landlock-rule path-beneath:read-file:"$home/trackb-ml/data/candles_4h.csv" \
  --landlock-rule path-beneath:read-file:"$home/analytical-evaluation/state/audit.db" \
  --landlock-rule path-beneath:read-file:"$home/analytical-evaluation/state/report.json" \
  $extra \
  /usr/bin/python3 -IBS "$app/engine.py" --root "$root" --home "$home" --mode cycle --trigger "$trigger"
