#!/bin/sh
# Stops ONLY the dynamic model weighting engine. All accumulated research records (state/, artifacts/, reports/, published snapshots) are kept.
#   sh rollback-dynamic-weighting.sh                 # disable the timers/units
#   sh rollback-dynamic-weighting.sh --release NAME  # additionally point `current` at an older installed release
set -eu
HOME_DIR=${WEIGHT_HOME:-$HOME}
ROOT=${WEIGHT_ROOT:-$HOME_DIR/weighting-lab}
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
REL=""
[ "${1:-}" = "--release" ] && REL=${2:?release name required}
systemctl --user stop weighting-engine.timer 2>/dev/null || true
systemctl --user stop weighting-engine.service 2>/dev/null || true
systemctl --user stop weighting-engine-tick.service 2>/dev/null || true
if [ -f "$HOME_DIR/.config/systemd/user/weighting-engine.timer" ]; then
  systemctl --user disable weighting-engine.timer 2>/dev/null || true
  rm -f "$HOME_DIR/.config/systemd/user/weighting-engine.timer" "$HOME_DIR/.config/systemd/user/weighting-engine.service"
  echo "unit files removed. Run 'systemctl --user daemon-reload' once the Track A window has ended."
fi
if [ -n "$REL" ]; then
  [ -d "$ROOT/releases/$REL" ] || { echo "release $REL not installed" >&2; exit 1; }
  ln -sfn "$ROOT/releases/$REL" "$ROOT/current.new" && mv -T "$ROOT/current.new" "$ROOT/current"
  echo "current -> $REL"
fi
echo "dynamic model weighting engine stopped; research records preserved in $ROOT/state"
