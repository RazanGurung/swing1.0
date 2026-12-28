#!/bin/sh
# Removes THE CONTROLLER'S OWN units and release link. It never touches state, publications, Fusion, Track A, jev-lab or any production database,
# and it does not revert a Fusion champion: a policy change is reversed by the engine's own rollback path (or by Fusion's lifecycle), not by deleting files.
#   rollback-economics-engine.sh            print what would be done
#   rollback-economics-engine.sh --apply    stop and disable economics-engine-* user units, remove their unit files, unlink $root/current
set -eu
home=${ECONOMICS_HOME:-/home/rajan}
root=${ECONOMICS_ROOT:-$home/economics-lab}
apply=no
[ "${1:-}" = "--apply" ] && apply=yes
for k in timer service; do
  f=$home/.config/systemd/user/economics-engine-tick.$k
  if [ "$apply" = yes ]; then
    systemctl --user disable --now "economics-engine-tick.$k" 2>/dev/null || true
    rm -f "$f"
  else
    echo "would stop, disable and remove $f"
  fi
done
if [ "$apply" = yes ]; then rm -f "$root/current"; echo "rolled back; state, releases, request files and publications were left in place"; else echo "would unlink $root/current; state, request files and publications are never touched"; fi
