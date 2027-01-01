#!/bin/sh
set -eu
export XDG_RUNTIME_DIR=/run/user/$(id -u)
export DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus
cd /home/rajan/paper-feed
exec 9>state/lock
flock -n 9
exec systemd-run --user --quiet --collect --wait --unit=paper-feed-cycle --working-directory="$PWD" -p RuntimeMaxSec=58 -p TimeoutStopSec=1 -p NoNewPrivileges=yes -p Nice=19 -p CPUQuota=15% -p MemoryMax=96M -p TasksMax=4 -p UMask=0077 /usr/bin/python3 -IBS collect.py
