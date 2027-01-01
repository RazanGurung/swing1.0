# Dashboard Api Compatibility

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written. Production observations are supplied by Codex (read-only) and are marked as such.

All 46 dashboard API keys resolve to routes in deploy/releases/route-inventory-v3.json; the fixed-path strings in research-lab.js were compared with it by text analysis. Four path prefixes that take a trailing key (decision-evaluation/detail, execution/trade, fusion, leverage) are templates, not routes. The inventory entry for /api/research/release/installed was inserted by hand and is NOT independently confirmed; `deploy/generate-route-inventory.sh` regenerates the file from the registered router in the verification phase, and release manifests read their counts from that file, not from text.
