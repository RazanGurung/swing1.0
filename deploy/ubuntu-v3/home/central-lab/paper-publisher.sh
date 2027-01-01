#!/bin/sh
set -eu
export XDG_RUNTIME_DIR=/run/user/$(id -u)
export DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus
root=$HOME/paper-lab
cd "$root"
exec 9>state/run.lock
flock -n 9
/usr/bin/systemd-run --user --quiet --collect --wait --unit=paper-lab-cycle \
  --working-directory="$root" -p Type=exec -p RuntimeMaxSec=35 -p TimeoutStopSec=5 \
  -p NoNewPrivileges=yes -p Nice=19 -p CPUQuota=15% -p MemoryMax=128M -p TasksMax=4 \
  -p UMask=0077 -p 'SystemCallFilter=~@network-io @mount @reboot @swap @debug' \
  -p SystemCallErrorNumber=EPERM /usr/bin/setpriv --no-new-privs --landlock-access fs \
  --landlock-rule path-beneath:read-file,read-dir,execute:/usr \
  --landlock-rule path-beneath:read-file:/etc/ld.so.cache \
  --landlock-rule path-beneath:read-file:/dev/null \
  --landlock-rule path-beneath:read-file,read-dir:"$root" \
  --landlock-rule path-beneath:read-file:$HOME/trackb-ml/state/research.sqlite \
  --landlock-rule path-beneath:read-file,read-dir:$HOME/market-archive/state \
  --landlock-rule path-beneath:write-file,make-reg,remove-file,truncate,refer:"$root/state" \
  /usr/bin/python3 -IBS paper.py


dest=$HOME/jev-lab/research/runtime/publish/paper_trading.json
if test -e "$dest"; then cmp -s "$dest" state/last.json || cmp -s "$dest" state/staged.json || exit 1; fi
if /usr/bin/timeout 2 /usr/bin/python3 -IBS $HOME/central-lab/display.py >state/combined.tmp; then
  mv state/combined.tmp state/staged.json
else
  cp state/report.json state/staged.json
fi
tmp=$(mktemp "$dest.XXXXXX")
install -m 644 state/staged.json "$tmp"
mv -T "$tmp" "$dest"
mv state/staged.json state/last.json
