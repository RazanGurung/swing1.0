# Dashboard Api Compatibility

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written.

All dashboard API keys map to routes in `deploy/releases/route-inventory-v3.json` (185 routes, including `/api/research/release/installed`). The Go test `route_inventory_test.go` compares the inventory with the router and the vitest `route-contract.test.js` compares the frontend map; both are NOT_RUN_TESTING_FREEZE. The release entry was inserted by hand and must be regenerated with `UPDATE_ROUTE_INVENTORY=1` after the freeze if the test reports a difference.
