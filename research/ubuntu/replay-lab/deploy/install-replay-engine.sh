#!/bin/sh
# Installs the Historical Replay engine. NOTHING is changed unless a mode is given; the default is a dry run that only prints the plan.
#   --dry-run              (default) print every file and unit that would be created
#   --staged               copy the release to $REPLAY_ROOT/releases/<id> and print the activation commands; no symlink, no unit
#   --transient            run one inventory task now under systemd-run (unit name replay-engine-inventory-once), then stop; installs nothing
#   --persistent --track-a-verified   create the user timers (never before Track A's frozen window has been verified by a person)
# Unit names do NOT start with "jev-": the production hash monitor treats that prefix as protected. No sudo, no daemon-reload outside --persistent, no crontab edit,
# nothing under /etc, never /etc/jev/lan.env, no change to Track A, jev-lab, the paper services or any production database.
set -eu
mode=dry-run
verified=no
for a in "$@"; do
  case "$a" in
    --dry-run) mode=dry-run;; --staged) mode=staged;; --transient) mode=transient;; --persistent) mode=persistent;; --track-a-verified) verified=yes;;
    *) echo "unknown option $a" >&2; exit 64;;
  esac
done
home=${REPLAY_HOME:-/home/rajan}
root=${REPLAY_ROOT:-$home/replay-lab}
src=$(cd "$(dirname "$0")/.." && pwd)
id=${REPLAY_RELEASE_ID:-$(date -u +%Y%m%dT%H%M%SZ)}
rel=$root/releases/$id
units="replay-engine-inventory replay-engine-publish"
plan() {
  echo "release        $rel  (from $src, excluding tests and caches)"
  echo "state          $root/state  $root/locks  $root/logs   (the replay lab's own directories)"
  echo "publish        $home/jev-lab/research/runtime/replay   (read-only summary for the Research Lab)"
  for u in $units; do echo "unit           ~/.config/systemd/user/$u.service + .timer  (Slice=jevlabs.slice, heavy work only through $home/jev-capacity/guard)"; done
  echo "not installed  worker, parity and evaluator timers: those tasks are not implemented as scheduled tasks yet"
}
case "$mode" in
  dry-run) plan; echo "dry run: nothing was changed";;
  staged)
    plan
    mkdir -p "$rel"
    (cd "$src" && tar --exclude='tests' --exclude='__pycache__' --exclude='state' --exclude='releases' --exclude='*.pyc' -cf - .) | (cd "$rel" && tar -xf -)
    echo "staged $rel. To activate: ln -sfn $rel $root/current   (not done here)";;
  transient)
    [ -d "$root/current" ] || { echo "no $root/current: stage and link a release first" >&2; exit 2; }
    systemd-run --user --unit=replay-engine-inventory-once --property=Slice=jevlabs.slice --property=CPUQuota=20% --property=MemoryMax=384M --wait --collect "$root/current/launch.sh" manual inventory;;
  persistent)
    [ "$verified" = yes ] || { echo "refused: persistent installation needs --track-a-verified (a person has confirmed Track A's frozen window and installation restriction)" >&2; exit 3; }
    echo "persistent installation is intentionally not scripted in this release: Codex installs the two user timers after the activation review" >&2; exit 3;;
esac
