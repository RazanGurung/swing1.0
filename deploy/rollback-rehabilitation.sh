#!/bin/sh
# Stops ONLY the rehabilitation engine. All accumulated research records (state/, artifacts/, reports/, published snapshots) are kept.
#   sh rollback-rehabilitation.sh                 # disable the timers/units
#   sh rollback-rehabilitation.sh --release NAME  # additionally point `current` at an older installed release
set -eu
HOME_DIR=${REHAB_HOME:-$HOME}
ROOT=${REHAB_ROOT:-$HOME_DIR/rehabilitation-lab}
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
REL=""
[ "${1:-}" = "--release" ] && REL=${2:?release name required}
systemctl --user stop rehabilitation-engine.timer 2>/dev/null || true
systemctl --user stop rehabilitation-engine.service 2>/dev/null || true
systemctl --user stop rehabilitation-engine-tick.service 2>/dev/null || true
if [ -f "$HOME_DIR/.config/systemd/user/rehabilitation-engine.timer" ]; then
  systemctl --user disable rehabilitation-engine.timer 2>/dev/null || true
  rm -f "$HOME_DIR/.config/systemd/user/rehabilitation-engine.timer" "$HOME_DIR/.config/systemd/user/rehabilitation-engine.service"
  echo "unit files removed. Run 'systemctl --user daemon-reload' once the Track A window has ended."
fi
if [ -n "$REL" ]; then
  [ -d "$ROOT/releases/$REL" ] || { echo "release $REL not installed" >&2; exit 1; }
  ln -sfn "$ROOT/releases/$REL" "$ROOT/current.new" && mv -T "$ROOT/current.new" "$ROOT/current"
  echo "current -> $REL"
fi
echo "rehabilitation engine stopped; research records preserved in $ROOT/state"
