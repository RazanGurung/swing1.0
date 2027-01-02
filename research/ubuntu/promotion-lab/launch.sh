#!/bin/sh
# One bounded promotion-controller tick:   launch.sh <trigger: timer|manual|boot>
# The controller mode is stored in its own database and is OBSERVE_ONLY until a person changes it with `python3 -I run.py set-mode`; this script cannot change it.
# Started by a user systemd timer through ~/jev-capacity/guard (the unit is placed in jevlabs.slice); safe to run by hand (recorded as MANUAL). NEVER named jev-*: Track A is protected.
# PAPER RESEARCH ONLY. Read-only access to every other lab; write access only to the controller's own state and the publish/request folder Fusion's receiver reads.
#
# IMPORTANT: file descriptor 9 belongs to the shared guard. Never reopen fd 9 here.
set -eu
# Migration protection is enforced inside the database module (migrate), not here: an existing database with pending migrations is never upgraded by an engine start or a direct call. See deploy/migration_orchestrator.py.
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
home=${PROMOTION_HOME:-/home/rajan}
root=${PROMOTION_ROOT:-$home/promotion-lab}
app=$root/current
pub=$home/jev-lab/research/runtime/promotion
mkdir -p "$root/state" "$root/locks" "$root/logs" "$root/reports" "$pub" "$pub/requests"

extra=""
# Read-only sources, each added only when its path exists (a Landlock rule on a missing path makes setpriv fail).
# decision-evaluation/state, leverage-lab/state and the published leverage-intelligence folder are read by the Evidence Integrity providers (which count revisions and compare the leverage summary with its
# database); rehabilitation-lab/state by the knowledge receipts and the autonomy gate. All READ-ONLY and each a single directory; none grants write access, and no code directory of another engine is granted
# (the code directories named in config.py are used only by the autonomy executor, which is disabled by default and is not part of this tick).
for d in "$home/fusion-lab/state" "$home/depth-evidence-v1/state" "$home/jev-lab/research/runtime/decision-evaluation" "$home/jev-lab/research/runtime/replay" "$home/central-lab/state" \
         "$home/decision-evaluation/state" "$home/leverage-lab/state" "$home/rehabilitation-lab/state" "$home/jev-lab/research/runtime/leverage-intelligence"; do
  [ -d "$d" ] && extra="$extra --landlock-rule path-beneath:read-file,read-dir:$d"
done

exec 8>"$root/locks/launch.lock"
flock -n 8 || { echo "another controller tick is running"; exit 0; }
exec /usr/bin/systemd-run --user --quiet --collect --wait --unit="promotion-engine-tick" --slice=jevlabs.slice \
  --working-directory="$root" -p Type=exec -p RuntimeMaxSec=90 -p TimeoutStopSec=10 \
  -p NoNewPrivileges=yes -p Nice=19 -p IOSchedulingClass=idle -p CPUQuota=10% -p MemoryMax=160M -p TasksMax=4 \
  -p UMask=0077 -p 'SystemCallFilter=~@network-io @mount @reboot @swap @debug' -p SystemCallErrorNumber=EPERM \
  /usr/bin/setpriv --no-new-privs --landlock-access fs \
  --landlock-rule path-beneath:read-file,read-dir,execute:/usr \
  --landlock-rule path-beneath:read-file:/etc/ld.so.cache \
  --landlock-rule path-beneath:read-file:/dev/null \
  --landlock-rule path-beneath:read-file:/proc/meminfo \
  --landlock-rule path-beneath:read-file,read-dir:"$root" \
  --landlock-rule path-beneath:write-file,make-reg,make-dir,remove-file,truncate,refer,read-file,read-dir:"$root/state" \
  --landlock-rule path-beneath:write-file,make-reg,make-dir,remove-file,truncate,refer,read-file,read-dir:"$root/locks" \
  --landlock-rule path-beneath:write-file,make-reg,make-dir,remove-file,truncate,refer,read-file,read-dir:"$root/reports" \
  --landlock-rule path-beneath:write-file,make-reg,make-dir,remove-file,truncate,refer,read-file,read-dir:"$pub" \
  $extra \
  /usr/bin/python3 -IBS "$app/run.py" --root "$root" --home "$home" tick
