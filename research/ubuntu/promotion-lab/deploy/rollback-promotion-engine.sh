#!/bin/sh
# Removes THE CONTROLLER'S OWN units and release link. It never touches state, publications, Fusion, Track A, jev-lab or any production database,
# and it does not revert a Fusion champion: a policy change is reversed by the controller's own rollback path (or by Fusion's lifecycle), not by deleting files.
#   rollback-promotion-engine.sh            print what would be done
#   rollback-promotion-engine.sh --apply    stop and disable promotion-engine-* user units, remove their unit files, unlink $root/current
set -eu
home=${PROMOTION_HOME:-/home/rajan}
root=${PROMOTION_ROOT:-$home/promotion-lab}
apply=no
[ "${1:-}" = "--apply" ] && apply=yes
for k in timer service; do
  f=$home/.config/systemd/user/promotion-engine-tick.$k
  if [ "$apply" = yes ]; then
    systemctl --user disable --now "promotion-engine-tick.$k" 2>/dev/null || true
    rm -f "$f"
  else
    echo "would stop, disable and remove $f"
  fi
done
if [ "$apply" = yes ]; then rm -f "$root/current"; echo "rolled back; state, releases, request files and publications were left in place"; else echo "would unlink $root/current; state, request files and publications are never touched"; fi
