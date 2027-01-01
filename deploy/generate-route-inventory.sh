#!/bin/sh
# Deterministic route-inventory procedure for the VERIFICATION PHASE. WRITTEN, NOT RUN under the testing freeze.
# The inventory is produced from the router that is actually registered (cmd/server, TestRouteInventoryMatchesTheRouter), never counted or edited by hand. Counts in release manifests and
# documents are read from the generated file (deploy/release_manifest.py), so they cannot drift from it.
#   sh deploy/generate-route-inventory.sh            # regenerate, show the difference from the committed file, then check the test and the manifest
# The RC2 entry for /api/research/release/installed was inserted by hand: the first regeneration must either leave the file unchanged or its diff is the correction to commit.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"
cp deploy/releases/route-inventory-v3.json "${TMPDIR:-/tmp}/route-inventory-v3.before.json"
UPDATE_ROUTE_INVENTORY=1 go test ./cmd/server -run RouteInventoryMatchesTheRouter -count=1
if cmp -s deploy/releases/route-inventory-v3.json "${TMPDIR:-/tmp}/route-inventory-v3.before.json"; then echo "inventory unchanged: the committed file already equals the router"
else echo "INVENTORY CHANGED: review and commit the difference"; git --no-pager diff --stat -- deploy/releases/route-inventory-v3.json; fi
go test ./cmd/server -run 'RouteInventory|EveryResearchRoute' -count=1
python3 -I deploy/release_manifest.py check
