#!/bin/sh
# Rolls the replay engine back by stopping and removing ITS OWN units and, optionally, its release link. It never touches state, publications, Track A, jev-lab or any production database.
#   rollback-replay-engine.sh            print what would be done
#   rollback-replay-engine.sh --apply    stop and disable replay-engine-* user units, remove their unit files, unlink $root/current
set -eu
home=${REPLAY_HOME:-/home/rajan}
root=${REPLAY_ROOT:-$home/replay-lab}
apply=no
[ "${1:-}" = "--apply" ] && apply=yes
for u in replay-engine-inventory replay-engine-publish; do
  for k in timer service; do
    f=$home/.config/systemd/user/$u.$k
    if [ "$apply" = yes ]; then
      systemctl --user disable --now "$u.$k" 2>/dev/null || true
      rm -f "$f"
    else
      echo "would stop, disable and remove $f"
    fi
  done
done
if [ "$apply" = yes ]; then rm -f "$root/current"; echo "rolled back; state, releases and publications were left in place"; else echo "would unlink $root/current; state and publications are never touched"; fi
