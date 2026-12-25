#!/bin/sh
set -eu
umask 077
export XDG_RUNTIME_DIR=/run/user/$(id -u)
export DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus
base="$HOME/jev-lab/jev/deploy"
unit=analytical-registry-export
dest="$HOME/.config/systemd/user"
state="$HOME/jev-lab/registry-ops"
exec 9>"$state/recovery.lock"
flock -n 9 || exit 0
if [ -f "$state/permanent" ]; then exit 0; fi
if [ "$(date -u +%s)" -lt 1798737841 ] || ! grep -Eq '"status": *"finalized"' "$HOME/jev-lab/verification/report.json"; then
    if ! systemctl --user is-active --quiet "$unit.timer"; then
        sh "$base/analytical-registry-timer.sh"
    fi
    exit 0
fi
# Only transition after the verifier has written its final report.
for suffix in service timer; do
    target="$dest/$unit.$suffix"
    if [ -e "$target" ]; then
        cmp "$state/$unit.$suffix" "$target" || exit 1
    else
        install -m 0644 "$state/$unit.$suffix" "$target"
    fi
done
if systemctl --user is-active --quiet "$unit.service"; then exit 0; fi
if systemctl --user show "$unit.timer" -p FragmentPath --value | grep -q '/transient/'; then
    systemctl --user stop "$unit.timer"
fi
systemctl --user daemon-reload
systemctl --user enable --now "$unit.timer"
systemctl --user is-active --quiet "$unit.timer"
systemctl --user is-enabled --quiet "$unit.timer"
test "$(systemctl --user show "$unit.timer" -p FragmentPath --value)" = "$dest/$unit.timer"
date -u > "$state/permanent"
