#!/bin/sh
set -eu
umask 077
export XDG_RUNTIME_DIR=/run/user/$(id -u)
export DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus
root=/home/rajan/jev-lab/history
cd "$root"
exec 8>state/launch.lock
flock -n 8 || exit 0
[ ! -f state/paused ] || exit 0
snap=$root/../runtime/candle-snapshot.json.gz
pin=state/pin-$(stat -c '%d-%i' "$snap").gz
if [ ! -e "$pin" ]; then ln "$snap" "$pin"; fi
[ "$pin" -ef "$snap" ] || exit 1
case "${1:-}" in
 seed) set -- --landlock-rule path-beneath:read-file,read-dir:"$root/../backups" --landlock-rule path-beneath:read-file:"$root/../jev/data/candle-snapshot.json.gz" /usr/bin/python3 -IBS history.py seed;;
 "") set -- /usr/bin/python3 -IBS history.py;;
 *) exit 2;;
esac
exec /usr/bin/systemd-run --user --quiet --wait --collect --unit=btc-eth-history \
  --working-directory="$root" -p Type=exec -p RuntimeMaxSec=240 -p TimeoutStopSec=5 \
  -p NoNewPrivileges=yes -p Nice=19 -p CPUQuota=20% -p MemoryMax=256M -p TasksMax=5 \
  -p UMask=0077 -p 'SystemCallFilter=~@mount @reboot @swap @debug' \
  -p SystemCallErrorNumber=EPERM /usr/bin/setpriv --no-new-privs --landlock-access fs \
  --landlock-rule path-beneath:read-file,read-dir,execute:/usr \
  --landlock-rule path-beneath:read-file:/etc/ld.so.cache \
  --landlock-rule path-beneath:read-file,read-dir:/etc/ssl \
  --landlock-rule path-beneath:read-file:/etc/hosts \
  --landlock-rule path-beneath:read-file:/etc/resolv.conf \
  --landlock-rule path-beneath:read-file:/etc/nsswitch.conf \
  --landlock-rule path-beneath:read-file:/dev/null \
  --landlock-rule path-beneath:read-file,read-dir:"$root" \
  --landlock-rule path-beneath:read-file:"$snap" \
  --landlock-rule path-beneath:write-file,make-reg,remove-file,truncate,refer:"$root/state" \
  "$@"
