# Cleanup and rebuild — October 11, 2026

Removed 69 unused CSS rules and 78 obsolete selectors, reducing `web/styles.css`
by 263 lines / 6,808 bytes. Removed styles belonged to the retired separate
bid/ask book and spread layouts, old deployment sizing/preset controls, drawing
group labels, cloud metrics/order visualization and unused whale/RVWAP controls.
Mixed selector lists retain their active selectors. Parsed before/after comparison
confirms every retained rule's declarations are unchanged.

Parsed 432 first-party JavaScript files, including 218 production modules.
Import/identifier and module-reference checks found no unused import bindings,
uncalled local functions or unreferenced production modules requiring removal.
Go `deadcode -test ./...` reports no unreachable functions. Test inventory found
no exact duplicate JavaScript, Go or Python test files. Maintained regression
test source remains intact; no new test files were added for this cleanup.

Removed four historical project Go/Staticcheck caches, the task Go cache,
Vitest's generated `.vite` results and Finder metadata: **3,176,620,671 file
bytes / 30,022 files**, reclaiming **3,283,402,752 allocated bytes** (about 3.3 GB).
Historical caches were under `/private/tmp`; workspace application dependencies,
saved market/account/profile data and prior raw immutable assets remain.
Temporary cleanup reports and the CSS comparison copy were removed after
recording these results.

## Verification

- Full frontend: **187 files / 1,752 tests passed**.
- Final affected DOM/design-shell checks: **3 files / 49 tests passed**.
- Go vet and Go reachability analysis pass with installed Go 1.26.9 and vendored
  dependencies. Backend source is unchanged; the Go test suite was not rerun.
- Offline `make release` rebuilt both frontend and server; strict server
  signature verification passes.
- Current entry: `main-5L34OLSQ.js`; stylesheet: `styles-CDL3EN2U.css`.
- All **42 reachable JavaScript assets / 401 import edges** resolve, and all
  **88 gzip/Brotli variants** decode exactly to their raw assets.
- Server SHA-256:
  `e2e653869859ff0822091dee9a38ca59032ba24c307bc820b55a06c28af4c8d1`.

The preceding DOM minority-side dimming is included in this release. Restart
the normal launcher and refresh the browser to activate the rebuilt release.
The operator process was not restarted; live browser smoke was not rerun for
removal of unused styles.
