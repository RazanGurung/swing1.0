#!/bin/sh
readonly service_home="${HOME:?}"
set -eu
cd "$service_home"/depth-paper-v1
exec /usr/bin/setpriv --no-new-privs --landlock-access fs \
 --landlock-rule path-beneath:read-file,read-dir,execute:/usr \
 --landlock-rule path-beneath:read-file:/etc/ld.so.cache \
 --landlock-rule path-beneath:read-file:/dev/null \
 --landlock-rule path-beneath:read-file,read-dir:$PWD \
 --landlock-rule path-beneath:write-file,make-reg,remove-file,truncate,refer,read-file,read-dir:$PWD/state \
 --landlock-rule path-beneath:read-file,read-dir:"$service_home"/central-lab \
 --landlock-rule path-beneath:read-file,read-dir:"$service_home"/execution-lab/releases \
 --landlock-rule path-beneath:read-file,read-dir:"$service_home"/leverage-lab/releases \
 --landlock-rule path-beneath:read-file,read-dir:"$service_home"/leverage-lab/state \
 --landlock-rule path-beneath:read-file,read-dir:"$service_home"/market-archive/state \
 --landlock-rule path-beneath:read-file,read-dir:"$service_home"/paper-feed/state \
 --landlock-rule path-beneath:read-file,read-dir:"$service_home"/mark-recovery/state \
 /usr/bin/python3 -IBS "$PWD/worker.py"
