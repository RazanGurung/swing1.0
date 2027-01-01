#!/bin/sh
# One bounded tick:   launch.sh <trigger: timer|manual|boot> <mode: evaluate|learn>
#   evaluate  light  register new decisions, link settled evidence from Fusion/Central/the leverage engine, evaluate matured decisions, coverage, health, publish
#   learn     heavy  recurring patterns, threshold replay, research questions, improvement verification, publish. Runs only through the shared heavy guard.
# Started by a user systemd timer through ~/jev-capacity/guard (units set Slice=jevlabs.slice); safe to run by hand (recorded as MANUAL).
# READ-ONLY on every other engine; writes only inside its own root and its publish folder. Maximum leverage 20x. No network.
#
# IMPORTANT: file descriptor 9 belongs to the shared guard (it holds the heavy flock for the lifetime of this process). Never reopen fd 9 here.
set -eu
# Startup migration protection: an existing database with pending migrations is never upgraded by an engine start (coordinated migration only). See deploy/migration_orchestrator.py.
export JEV_REQUIRE_MIGRATION_AUTHORIZATION=1
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
home=${DEE_HOME:-/home/rajan}
root=${DEE_ROOT:-$home/decision-evaluation}
app=$root/current
trigger=${1:-timer}
mode=${2:-evaluate}
case "$mode" in evaluate|learn) ;; *) echo "mode must be evaluate or learn" >&2; exit 64;; esac
pub=$home/jev-lab/research/runtime/decision-evaluation
mkdir -p "$root/state" "$root/locks" "$root/logs" "$root/artifacts" "$root/configuration" "$pub"

# Landlock rules on paths that do not exist make setpriv fail, so every optional rule is added only when its path exists. All sources are READ-ONLY.
extra=""
[ -d "$home/fusion-lab/state" ] && extra="$extra --landlock-rule path-beneath:read-file,read-dir:$home/fusion-lab/state"
[ -d "$home/leverage-lab/state" ] && extra="$extra --landlock-rule path-beneath:read-file,read-dir:$home/leverage-lab/state"
[ -d "$home/central-lab" ] && extra="$extra --landlock-rule path-beneath:read-file,read-dir:$home/central-lab"
case "$mode" in learn) runtime=270;; *) runtime=180;; esac

exec 8>"$root/locks/launch.lock"
flock -n 8 || { echo "another $mode tick is running"; exit 0; }
exec /usr/bin/systemd-run --user --quiet --collect --wait --unit="decision-evaluation-$mode-tick" --slice=jevlabs.slice \
  --working-directory="$root" -p Type=exec -p RuntimeMaxSec=$runtime -p TimeoutStopSec=10 \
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
  --landlock-rule path-beneath:write-file,make-reg,make-dir,remove-file,remove-dir,truncate,refer,read-file,read-dir:"$pub" \
  $extra \
  /usr/bin/python3 -IBS "$app/engine.py" --root "$root" --home "$home" --mode "$mode" --trigger "$trigger"
