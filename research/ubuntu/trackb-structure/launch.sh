#!/bin/sh
set -eu
export XDG_RUNTIME_DIR=/run/user/$(id -u)
export DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus
root=/home/rajan/trackb-structure
exec /usr/bin/systemd-run --user --quiet --collect --wait --unit=trackb-structure-cycle \
  --working-directory="$root" -p Type=exec -p RuntimeMaxSec=95 -p TimeoutStopSec=5 \
  -p NoNewPrivileges=yes -p Nice=19 -p CPUQuota=15% -p MemoryMax=128M -p TasksMax=4 \
  -p UMask=0077 -p 'SystemCallFilter=~@network-io @mount @reboot @swap @debug' \
  -p SystemCallErrorNumber=EPERM /usr/bin/setpriv --no-new-privs --landlock-access fs \
  --landlock-rule path-beneath:read-file,read-dir,execute:/usr \
  --landlock-rule path-beneath:read-file:/etc/ld.so.cache \
  --landlock-rule path-beneath:read-file:/dev/null \
  --landlock-rule path-beneath:read-file,read-dir:"$root" \
  --landlock-rule path-beneath:read-file:/home/rajan/jev-lab/research/storage/jev_market.db \
  --landlock-rule path-beneath:write-file,make-reg,remove-file,truncate,refer:"$root/state" \
  /usr/bin/python3 -IBS worker.py
