# Broader codebase cleanup — October 27, 2026

**Final follow-up:** the launcher/cache/import-cycle opportunities below are now
implemented. Full unrestricted and live verification is recorded in
[the final release report](FINAL_CLEANUP_2026-10-27.md). The original review's
scope, measurements and restrictions remain their dated record.

The initial [chart/helper pass](SIMPLIFICATION_2026-10-27.md) was not an exhaustive
audit. This follow-up reviewed additional backend, frontend, script, build and
stylesheet candidates and removed **247 more production lines**. Including two
new regression cases and a test-fixture cleanup, the net reduction is **204
lines across 15 files**. Both passes together remove **686 production lines**.

The frontend and signed backend are rebuilt. Refresh for the frontend; the
backend change activates on the next normal launcher restart. The existing
operator process was preserved.

## Implemented changes

| Area | Change and preserved behavior |
| --- | --- |
| Watchlist/hide-list persistence | A small `coin-list-store.js` factory replaces repeated loading, filtering, persistence and notification implementations. Each instance retains its own lazy cache and subscriber set. The hide list keeps its legacy-key fallback and its clear notification, including when already empty. Public module exports remain available. |
| Watchlist/hide-list tables | `controls.js` shares header, row and add-button builders. Separate sorting, dropdown events, focus behavior and list ownership remain. Actions, data attributes, labels, escaping and generated HTML match the original output. |
| Account cache | Removed unreachable JSON serialization fallback from `clonePayload`. Its top-level input is explicitly a map and `deepCloneValue` always returns a map for that case. A direct map walk preserves the existing nested-copy/type rules without pretending the fallback handled unknown nested types. |
| Browser verification tools | Scanner, recovery, primitive-paint, browser-probe and soak tools reuse `CdpSession`. Command IDs, responses, timers and disconnect rejection have one owner. The shared connector accepts a command timeout so the browser probe retains its ten-second budget. Scanner/paint requests that previously lacked deadlines now use the shared thirty-second command deadline. |
| CSS | Removed two earlier rules shadowed by identical later rules under the same conditions: automatic/manual price-input borders and mobile `.topbar-tools` visibility. Rules under different media/container conditions were retained. |
| Staticcheck fixture | Removed an overwritten context assignment in the queued-repair test. Both request lanes and all assertions remain. |

## Review coverage

The fresh inventory contains **328 production modules / 92,258 lines** in
`cmd`, `internal`, `pkg` and `web/src`, plus 320 test/fixture modules. This is a
source inventory, not a claim that every line received manual review.

The review combined parsed JavaScript import/function scans, Go function-body
comparison and dead-code analysis with test roots, Python function comparison,
CSS parsing, HTML ID checks and manual inspection of reported candidates.
The Go function scan examined 1,273 functions in 96 files containing functions;
the JavaScript scan covered 250 application/tool modules. Additional inspection
covered the Makefile, build/publication code, maintained shell scripts and both
launchers. Third-party dependencies, saved data and archived reports were not
rewritten.

No unused frontend import bindings or unreachable Go functions were reported.
The three frontend modules outside the main entry's parsed import graph are
legitimate consumers: test utilities, the compiled worker entry and the action
manifest used by verification tools. The Python scan found no exact duplicate
multi-line functions. The HTML shell has no duplicate IDs. These static checks
do not prove the absence of every redundant branch or possible optimization.

## Verification

| Check | Result |
| --- | --- |
| Full final frontend | **200 suites / 1,965 tests passed** |
| List-store differential replay | **19,200 operations / 57,648 comparisons passed**, over 48 scenarios including malformed/legacy storage, blocked reads/writes, invalid coins, notifications, unsubscription and returned copies |
| Table HTML differential | **112 comparisons passed byte-for-byte**, covering sort states, actions, attributes, labels and escaping |
| Browser event differential | **64 comparisons passed** across the four tools with event handlers; preserved diagnostics and request interception decisions |
| Shared harness tests | **20 passed**, including disconnects, late replies, event ordering and connector timeout propagation |
| Cache race regressions | Five original cases pass; **100 results pass over 20 repetitions** |
| Cache-copy differential | **1,004 payloads match** the archived implementation, including nil, empty and nested map/slice cases; the temporary comparison fixture was removed from the project after passing |
| Backend race compilation | All **29 first-party packages compile** with race instrumentation; five cache tests plus the temporary differential test executed in this invocation. This was a targeted run, not the full backend runtime suite. |
| Queued-repair fixture | **10 repeated race results passed** after the unused-assignment cleanup |
| Go vet / staticcheck | Both pass across the project |
| CSS comparison | All **951 final selector/context declaration records match**; two earlier shadowed rules removed |
| Shell/script checks | Maintained shell/Mac-launcher syntax passes; all five modified browser tools resolve their local import graphs |
| Release | Frontend and signed backend build; **86/86 current compressed assets** decode exactly |

The frontend entry is `/dist/main-3QJGGDVV.js`; stylesheet is
`/dist/styles-YBKAV3S4.css`. The current graph has 43 assets. Relative to the
first cleanup, raw assets shrink 1,460 bytes, while gzip grows 128 bytes and
Brotli grows 164 bytes. The shared list helper adds one small chunk. This is
a maintenance simplification, not evidence of improved load time or throughput.
An in-memory alternative grouping the two singleton instances did not remove
that chunk and was not adopted.

Live browser/server acceptance remains unavailable under this session's local
TCP/DNS restrictions. The [initial isolated attempt](SIMPLIFICATION_2026-10-27.md#live-check-limitation-and-final-state)
records those failures; it was not repeated merely to reproduce the same
restriction. No real-browser rendering, exchange or funded-order pass is claimed
for these changes. Earlier Python regression results remain in the initial
report; Python model code was not changed in this follow-up.

## Remaining opportunities and deliberate boundaries

1. **Windows launcher parity:** `start (Windows).bat` retains an older separate
   flow: port 5000, Go-only build, liveness polling and force-killing listeners
   found on the port. The Mac launcher instead rebuilds the release and checks
   process ownership before stopping a previous instance. Aligning these is
   worthwhile before Windows distribution, with native verification of paths,
   occupied ports, startup failure and graceful shutdown. The batch file was
   inspected but not changed or executed on this macOS host.
2. **Cold build caches:** Makefile build/test targets intentionally use temporary
   Go caches. A reusable opt-in development cache could avoid rebuilding
   dependencies on every invocation, at the cost of retained disk use. Keep
   offline toolchain selection, failed-build handling and compact-release
   cleanup consistent if that workflow is added. No timing gain was measured
   or cache-policy change made here.
3. **Frontend dependency cycle:** a fresh heuristic import inventory finds one
   strongly connected component of **38 modules**. Reducing it could clarify
   ownership, but has no demonstrated current runtime benefit. A broad rewrite
   would need initialization/lazy-loading and browser recovery acceptance that
   is unavailable in this session. The cycle count is a structural observation,
   not a reproduced defect.
4. **Similar code with distinct owners:** short overlay attachment functions,
   transport reset routines, typed order handlers and read-lock/map-copy
   getters remain explicit. Some pure research helpers also use similar
   formulas. Shared infrastructure is useful when it removes a recurring
   maintenance problem; a few similar lines do not by themselves justify more
   state callbacks, generic handlers or coupling between model owners.

The earlier sorting experiment remains rejected because it slowed ordered
history. Volume-profile input/period/POC differences, source freshness rules,
independent validation models and execution boundaries remain intact.

[Compact evidence](CODEBASE_CLEANUP_2026-10-27.json) records file hashes, test
counts and artifact totals. The source archive, previous binary, prior assets,
stylesheet backup, source patch, comparison programs and raw logs are in
`/private/tmp/pez-broad-review-20261027/`. Only disposable caches created by this
review were cleared. Saved application data and older raw lazy-load assets
remain available.
