#!/bin/sh
# Stops ONLY the entry and exit intelligence engine. All accumulated research records (state/, artifacts/, reports/, published snapshots) are kept.
#   sh rollback-execution-engine.sh                 # disable the observer and analysis timers/units
#   sh rollback-execution-engine.sh --release NAME  # additionally point `current` at an older installed release
set -eu
HOME_DIR=${EXECUTION_HOME:-$HOME}
ROOT=${EXECUTION_ROOT:-$HOME_DIR/execution-lab}
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
REL=""
[ "${1:-}" = "--release" ] && REL=${2:?release name required}
for u in execution-engine-observer execution-engine-analysis; do
  systemctl --user stop "$u.timer" 2>/dev/null || true
  systemctl --user stop "$u.service" 2>/dev/null || true
done
systemctl --user stop execution-engine-light-tick.service execution-engine-heavy-tick.service 2>/dev/null || true
removed=0
for u in execution-engine-observer execution-engine-analysis; do
  if [ -f "$HOME_DIR/.config/systemd/user/$u.timer" ]; then
    systemctl --user disable "$u.timer" 2>/dev/null || true
    rm -f "$HOME_DIR/.config/systemd/user/$u.timer" "$HOME_DIR/.config/systemd/user/$u.service"
    removed=1
  fi
done
[ "$removed" -eq 1 ] && echo "unit files removed. Run 'systemctl --user daemon-reload' once the Track A window has ended."
# the shared guard, jevlabs.slice and other members of the shared budget are never touched here
if [ -n "$REL" ]; then
  [ -d "$ROOT/releases/$REL" ] || { echo "release $REL not installed" >&2; exit 1; }
  ln -sfn "$ROOT/releases/$REL" "$ROOT/current.new" && mv -T "$ROOT/current.new" "$ROOT/current"
  echo "current -> $REL"
fi
echo "entry and exit intelligence engine stopped; research records preserved in $ROOT/state"
