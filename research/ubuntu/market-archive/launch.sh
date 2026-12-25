#!/bin/sh
set -eu
export XDG_RUNTIME_DIR=/run/user/$(id -u)
export DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus
root=/home/rajan/market-archive
cd "$root"
if systemctl --user is-active --quiet public-data-archive.service; then exit 0; fi
[ ! -f state/paused ] || exit 0
exec /usr/bin/systemd-run --user --quiet --collect --unit=public-data-archive \
 --working-directory="$root" -p Type=exec -p Restart=on-failure -p RestartSec=45 -p RestartPreventExitStatus=77 \
 -p Nice=19 -p CPUQuota=15% -p MemoryMax=192M -p TasksMax=24 -p NoNewPrivileges=yes -p UMask=0077 \
 -p 'RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK' -p TimeoutStopSec=8 \
 /usr/bin/setpriv --no-new-privs --landlock-access fs \
 --landlock-rule path-beneath:read-file,read-dir,execute:/usr \
 --landlock-rule path-beneath:read-file,read-dir:/etc/ssl \
 --landlock-rule path-beneath:read-file:/etc/hosts \
 --landlock-rule path-beneath:read-file:/etc/resolv.conf \
 --landlock-rule path-beneath:read-file:/etc/nsswitch.conf \
 --landlock-rule path-beneath:read-file:/etc/ld.so.cache \
 --landlock-rule path-beneath:read-file:/dev/null \
 --landlock-rule path-beneath:read-file:/dev/urandom \
 --landlock-rule path-beneath:read-file,read-dir:"$root" \
 --landlock-rule path-beneath:write-file,make-reg,remove-file,truncate,refer:"$root/state" \
 /usr/bin/node --max-old-space-size=72 archive.js
