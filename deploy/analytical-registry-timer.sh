#!/bin/sh
# Starts the read-only registry exporter on a transient user timer (every 5 minutes).
# A transient unit adds no unit file and needs no systemd daemon-reload, so no existing timer is re-evaluated.
# It is lost on reboot; see systemd/README.md for the persistent variant.
set -eu
JEV=${JEV:-/home/rajan/jev-lab/jev}
OUT=${OUT:-/home/rajan/jev-lab/research/runtime/registry}
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
if systemctl --user is-active --quiet analytical-registry-export.timer; then
  echo "analytical-registry-export.timer is already active"; exit 0
fi
mkdir -p "$OUT"
exec /usr/bin/systemd-run --user --unit=analytical-registry-export --on-calendar='*:0/5' \
  --timer-property=AccuracySec=30s --timer-property=RandomizedDelaySec=20s \
  -p Nice=19 -p CPUQuota=15% -p MemoryMax=128M -p TasksMax=8 -p RuntimeMaxSec=60 -p NoNewPrivileges=yes -p UMask=0077 \
  --working-directory="$JEV/research/registry" \
  /usr/bin/python3 -I -B export_registry.py --ml-root /home/rajan/trackb-ml --validation-root /home/rajan/track-b-validation \
  --structure-root /home/rajan/trackb-structure --out "$OUT"
