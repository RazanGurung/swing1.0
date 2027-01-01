#!/bin/sh
# One bounded leverage-exploration tick:   launch.sh <trigger: timer|manual|boot> <mode: observer|settlement|learning|evaluator>
#   observer    light  register new opportunities and their full leverage/margin scenario universe, before any outcome exists (read-only on Fusion and Central).
#   settlement  light  settle due scenarios through the shared position-specific simulator in bounded, checkpointed batches; advance the isolated virtual portfolios.
#   learning    heavy  learning examples, mistake memory, bounded challenger lifecycle. Runs only through the shared heavy guard.
#   evaluator   heavy  the independent matched evaluation, coverage and the full snapshot publication.
# Started by a user systemd timer through ~/jev-capacity/guard (units set Slice=jevlabs.slice); safe to run by hand (recorded as MANUAL).
# ISOLATED RESEARCH ONLY. Read-only access to every other system; write access only to this engine's own state and its publish folder. Maximum leverage 20x.
#
# IMPORTANT: file descriptor 9 belongs to the shared guard (it holds the heavy flock for the lifetime of this process). Never reopen fd 9 here.
set -eu
# Startup migration protection: an existing database with pending migrations is never upgraded by an engine start (coordinated migration only). See deploy/migration_orchestrator.py.
export JEV_REQUIRE_MIGRATION_AUTHORIZATION=1
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
home=${LEVERAGE_HOME:-/home/rajan}
root=${LEVERAGE_ROOT:-$home/leverage-lab}
app=$root/current
trigger=${1:-timer}
mode=${2:-observer}
case "$mode" in observer|settlement|learning|evaluator) ;; *) echo "mode must be observer, settlement, learning or evaluator" >&2; exit 64;; esac
pub=$home/jev-lab/research/runtime/leverage-intelligence
mkdir -p "$root/state" "$root/locks" "$root/logs" "$root/artifacts" "$root/reports" "$pub"

# Landlock rules on paths that do not exist make setpriv fail, so every optional rule is added only when its path exists.
extra=""
# Fusion's own database (the opportunity source) and Central's ledger, the public marks/funding feed and the archived books Central settles on. Always read-only.
[ -d "$home/fusion-lab/state" ] && extra="$extra --landlock-rule path-beneath:read-file,read-dir:$home/fusion-lab/state"
[ -d "$home/central-lab" ] && extra="$extra --landlock-rule path-beneath:read-file,read-dir:$home/central-lab"
[ -d "$home/mark-recovery/state" ] && extra="$extra --landlock-rule path-beneath:read-file,read-dir:$home/mark-recovery/state"
[ -d "$home/paper-feed/state" ] && extra="$extra --landlock-rule path-beneath:read-file,read-dir:$home/paper-feed/state"
# Settlement recovery (recovery.py) may read the isolated depth-paper-v1 results, READ-ONLY and only in settlement mode. Its rows are accepted only when they carry the pinned worker version
# and match the scenario exactly; a recovered outcome is PARTIAL_EVIDENCE and never prospective.
if [ "$mode" = settlement ] && [ -d "$home/depth-paper-v1/state" ]; then
  extra="$extra --landlock-rule path-beneath:read-file,read-dir:$home/depth-paper-v1/state"
fi
[ -d "$home/market-archive/state" ] && extra="$extra --landlock-rule path-beneath:read-file,read-dir:$home/market-archive/state"
# The shared, hash-pinned simulation library (execution-lab/simulation and exits), loaded unmodified.
[ -d "$home/execution-lab/releases" ] && extra="$extra --landlock-rule path-beneath:read-file,read-dir:$home/execution-lab/releases"
case "$mode" in
  learning|evaluator) runtime=270; cpu=20%;;
  *) runtime=180; cpu=20%;;
esac

exec 8>"$root/locks/launch.lock"
flock -n 8 || { echo "another $mode tick is running"; exit 0; }
# --slice keeps the inner sandbox inside the shared budget; a detached job could otherwise escape the guard's accounting.
exec /usr/bin/systemd-run --user --quiet --collect --wait --unit="leverage-engine-$mode-tick" --slice=jevlabs.slice \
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
