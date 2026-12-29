# Registering a new intelligence engine in the Research Lab

A new engine appears in the dashboard by **adding entries**, not by editing the shared overview logic. Nothing is shown until every step below exists, so an unfinished engine can never appear as operational.

1. **Reporting directory.** The engine publishes JSON snapshots atomically to its own directory and writes `manifest.json` last, with the same `generated_at` in every file of one publication. Schema version 1.
2. **Go side** (`internal/research/`).
   - Add a directory setting `PEZ_RESEARCH_<NAME>_DIR` (default: sibling of `PEZ_RESEARCH_DIR`) in `internal/config`, a `Diagnose()` entry in `diagnostics.go`, and a fixed allowlist of section name to file name in a new `<name>.go`. Load every section through `loadConsistent`, so a half-written publication reports `degraded` instead of mixing generations.
   - Register read-only `GET` routes under `/api/research/<name>/...` behind the existing authentication group.
   - Regenerate the route inventory: `UPDATE_ROUTE_INVENTORY=1 go test ./cmd/server -run RouteInventory`, then review the diff of `deploy/releases/route-inventory-v2.json`.
3. **Frontend** (`web/src/research-lab/`).
   - `nav.js`: one nav group and its `API` URLs.
   - `pages-<name>.js`: pages built with the `ui-kit.js` helpers (`stateGate`, `tile`, `table`, `pill`, `na`). Unknown is never zero: use `na`/`ABSENT`.
   - `pages.js`: register each page with its `needs` keys. Shadow-only engines must be wrapped with the shadow banner.
   - `engine-health.js`: add the engine to the Intelligence Engines overview only when its status snapshot exists and is honest about run state.
4. **Tests.** Fixtures go under `__tests__/fixtures/<name>/` (never overwrite an existing fixture). `route-contract.test.js` fails if a URL is not in the inventory, a page needs a missing key, or a nav entry has no page.
5. **Release.** Add the directory to `scripts/make_release_manifest.py`, rebuild `web/dist`, regenerate the manifest, extend `deploy/test-intelligence-dashboard.sh` if the engine adds a protected directory.

Not included until finished: Entry/Exit Intelligence, Trade Decision Attribution, Market Regime Intelligence.
