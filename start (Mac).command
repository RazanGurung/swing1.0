#!/bin/bash
# Double-click to build and launch the complete release.
cd "$(dirname "$0")" || exit 1
node scripts/launch.mjs
status=$?
if [ "$status" -ne 0 ] && [ -t 0 ]; then
  echo 'Launch failed. Press any key to close.'
  read -n 1
fi
exit "$status"
