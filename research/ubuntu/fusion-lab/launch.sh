#!/bin/sh
# One bounded Fusion tick:   launch.sh <trigger: timer|manual|boot> <mode: observer|positions|analysis|evaluator>
#   observer   light  register the immutable 22-stage decisions for the new 4h slot and open the paper positions (inside the 30 minute prospective window). Never waits on heavy work.
#   positions  light  re-simulate and settle open paper positions, record equity, publish the live snapshots.
#   analysis   heavy  attribution, counterfactuals, mistake memory, bounded challenger lifecycle. Runs only through the shared heavy guard.
#   evaluator  heavy  the independent comparison with Central and every benchmark. Read-only on Fusion and Central; writes only evaluator.db and the snapshots.
# Started by a user systemd timer through ~/jev-capacity/guard (units set Slice=jevlabs.slice); safe to run by hand (recorded as MANUAL).
# AUTONOMOUS PAPER TRADING ONLY. Read-only access to every other system; write access only to Fusion's own state and its publish folder.
#
# IMPORTANT: file descriptor 9 belongs to the shared guard (it holds the heavy flock for the lifetime of this process). Never reopen fd 9 here.
set -eu
# Startup migration protection: an existing database with pending migrations is never upgraded by an engine start (coordinated migration only). See deploy/migration_orchestrator.py.
export JEV_REQUIRE_MIGRATION_AUTHORIZATION=1
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
home=${FUSION_HOME:-/home/rajan}
root=${FUSION_ROOT:-$home/fusion-lab}
app=$root/current
trigger=${1:-timer}
mode=${2:-observer}
case "$mode" in observer|positions|analysis|evaluator) ;; *) echo "mode must be observer, positions, analysis or evaluator" >&2; exit 64;; esac
pub=$home/jev-lab/research/runtime/fusion
mkdir -p "$root/state" "$root/locks" "$root/logs" "$root/artifacts" "$root/reports" "$pub"

# Landlock rules on paths that do not exist make setpriv fail, so every optional rule is added only when its path exists.
extra=""
# The five sibling engines' published, atomic, read-only snapshots (decision-time evidence), plus the Decision Evaluation research-inbox (proposals only, read-only).
for d in regime rehabilitation weighting risk-intelligence execution-intelligence decision-evaluation economics; do
  [ -d "$home/jev-lab/research/runtime/$d" ] && extra="$extra --landlock-rule path-beneath:read-file,read-dir:$home/jev-lab/research/runtime/$d"
done
# The promotion controller's request directory, READ-ONLY and only that directory (not the rest of the promotion runtime). The receiver validates every request and records each outcome in
# Fusion's own database; it never writes here. Both this and the economics snapshot above are needed: the production launcher carried the first, the alignment launcher the second.
[ -d "$home/jev-lab/research/runtime/promotion/requests" ] && extra="$extra --landlock-rule path-beneath:read-file,read-dir:$home/jev-lab/research/runtime/promotion/requests"
if [ "$mode" = observer ] && [ -d "$home/execution-lab/state" ]; then
  extra="$extra --landlock-rule path-beneath:read-file,read-dir:$home/execution-lab/state"
fi
# The shared, hash-pinned simulation library (execution-lab/simulation and exits) and Central's own pinned mechanics and ledger. Loaded unmodified, always read-only.
[ -d "$home/execution-lab/releases" ] && extra="$extra --landlock-rule path-beneath:read-file,read-dir:$home/execution-lab/releases"
[ -d "$home/central-lab" ] && extra="$extra --landlock-rule path-beneath:read-file,read-dir:$home/central-lab"
# Central's frozen forecast sources, the public marks/funding feed and the archived books Central settles on, and the validated-knowledge policy.
[ -d "$home/trackb-ml/state" ] && extra="$extra --landlock-rule path-beneath:read-file,read-dir:$home/trackb-ml/state"
[ -d "$home/trackb-structure/state" ] && extra="$extra --landlock-rule path-beneath:read-file,read-dir:$home/trackb-structure/state"
[ -d "$home/paper-feed/state" ] && extra="$extra --landlock-rule path-beneath:read-file,read-dir:$home/paper-feed/state"
[ -d "$home/market-archive/state" ] && extra="$extra --landlock-rule path-beneath:read-file,read-dir:$home/market-archive/state"
[ -d "$home/knowledge-lab/state/public" ] && extra="$extra --landlock-rule path-beneath:read-file,read-dir:$home/knowledge-lab/state/public"
case "$mode" in
  analysis|evaluator) runtime=270; cpu=20%;;
  *) runtime=120; cpu=20%;;
esac

exec 8>"$root/locks/launch.lock"
flock -n 8 || { echo "another $mode tick is running"; exit 0; }
# --slice keeps the inner sandbox inside the shared budget; a detached job could otherwise escape the guard's accounting.
exec /usr/bin/systemd-run --user --quiet --collect --wait --unit="fusion-engine-$mode-tick" --slice=jevlabs.slice \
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
