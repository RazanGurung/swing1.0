#!/bin/sh
# Installs the Autonomous Knowledge Transfer, Promotion and Rollback Controller. NOTHING is changed unless a mode is given; the default is a dry run.
#   --dry-run               (default) print every file, directory and unit that would be created
#   --staged                copy the release to $PROMOTION_ROOT/releases/<id> and print the activation commands; no symlink, no unit
#   --transient-shadow      run ONE bounded OBSERVE_ONLY tick now under systemd-run (unit promotion-engine-tick-once), then stop; installs nothing
#   --persistent-shadow --track-a-verified   create the user timer; refused without an explicit Track A verification
#   --automatic-paper       NEVER performed by this script: enabling automatic paper promotion is a separate human decision made with
#                           `python3 -I run.py set-mode` after Track A's window, a deployment verification and Fusion's receiver being present
# Unit names start with "promotion-engine-", never "jev-": the production hash monitor treats that prefix as protected.
# No sudo, no daemon-reload outside --persistent-shadow, no crontab edit, nothing under /etc, never /etc/jev/lan.env,
# no change to Track A, jev-lab sources, the paper services or any production database. The controller starts and stays OBSERVE_ONLY.
set -eu
mode=dry-run
verified=no
for a in "$@"; do
  case "$a" in
    --dry-run) mode=dry-run;; --staged) mode=staged;; --transient-shadow) mode=transient;; --persistent-shadow) mode=persistent;;
    --track-a-verified) verified=yes;;
    --automatic-paper) echo "refused: automatic paper promotion is never enabled by an installer. Use set-mode after the documented verifications (see DEPLOYMENT.md)." >&2; exit 3;;
    *) echo "unknown option $a" >&2; exit 64;;
  esac
done
home=${PROMOTION_HOME:-/home/rajan}
root=${PROMOTION_ROOT:-$home/promotion-lab}
src=$(cd "$(dirname "$0")/.." && pwd)
id=${PROMOTION_RELEASE_ID:-$(date -u +%Y%m%dT%H%M%SZ)}
rel=$root/releases/$id
plan() {
  echo "release        $rel  (from $src, excluding tests and caches)"
  echo "state          $root/state  $root/locks  $root/logs  $root/reports   (the controller's own directories)"
  echo "publish        $home/jev-lab/research/runtime/promotion  and  .../promotion/requests   (read-only summary for the Research Lab; request files for Fusion's receiver)"
  echo "unit           ~/.config/systemd/user/promotion-engine-tick.service + .timer  (Slice=jevlabs.slice, started through $home/jev-capacity/guard)"
  echo "mode           OBSERVE_ONLY (stored in the controller's own database; no installer can change it)"
  echo "prerequisite   Fusion-lab receiver migration (fusion_promotion_requests) is deployed; otherwise requests are never consumed and automatic modes stay refused"
  echo "not installed  anything for automatic paper promotion, canary activation or real trading (none exists)"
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
    [ -x "$home/jev-capacity/guard" ] || { echo "shared execution guard missing at $home/jev-capacity/guard" >&2; exit 2; }
    systemd-run --user --unit=promotion-engine-tick-once --property=Slice=jevlabs.slice --property=CPUQuota=10% --property=MemoryMax=160M --wait --collect "$root/current/launch.sh" manual;;
  persistent)
    [ "$verified" = yes ] || { echo "refused: persistent installation needs --track-a-verified (a person has confirmed Track A's frozen window and installation restriction)" >&2; exit 3; }
    echo "persistent installation is intentionally not scripted in this release: Codex installs the user timer after the activation review" >&2; exit 3;;
esac
