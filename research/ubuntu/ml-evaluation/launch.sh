#!/bin/sh
set -eu
export XDG_RUNTIME_DIR=/run/user/$(id -u)
export DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus
root=/home/rajan/ml-evaluation
cd "$root"
exec 9>state/run.lock
flock -n 9
/usr/bin/systemd-run --user --quiet --collect --wait --unit=ml-evaluation-cycle \
  --working-directory="$root" -p Type=exec -p RuntimeMaxSec=35 -p TimeoutStopSec=5 \
  -p NoNewPrivileges=yes -p Nice=19 -p CPUQuota=15% -p MemoryMax=128M -p TasksMax=4 \
  -p UMask=0077 -p 'SystemCallFilter=~@network-io @mount @reboot @swap @debug' \
  -p SystemCallErrorNumber=EPERM /usr/bin/setpriv --no-new-privs --landlock-access fs \
  --landlock-rule path-beneath:read-file,read-dir,execute:/usr \
  --landlock-rule path-beneath:read-file:/etc/ld.so.cache \
  --landlock-rule path-beneath:read-file:/dev/null \
  --landlock-rule path-beneath:read-file,read-dir:"$root" \
  --landlock-rule path-beneath:write-file,make-reg,remove-file,truncate,refer:"$root/state" \
  --landlock-rule path-beneath:read-file:/home/rajan/trackb-ml/state/research.sqlite \
  --landlock-rule path-beneath:read-file:/home/rajan/trackb-ml/ml/engine.py \
  --landlock-rule path-beneath:read-file:/home/rajan/trackb-ml/ml/worker.py \
  --landlock-rule path-beneath:read-file:/home/rajan/trackb-ml/ml/design.json \
  --landlock-rule path-beneath:read-file:/home/rajan/trackb-ml/moves.py \
  --landlock-rule path-beneath:read-file:/home/rajan/trackb-ml/data/candles_4h.csv \
  --landlock-rule path-beneath:read-file:/home/rajan/evaluation-lab/state/evaluation.db \
  --landlock-rule path-beneath:read-file:/home/rajan/jev-lab/research/runtime/registry/models.json \
  /usr/bin/python3 -IBS monitor.py
