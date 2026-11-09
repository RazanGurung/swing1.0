# Chart viewport and fetch simplification — October 26, 2026

**Subsequent workload investigation:** the
[candle refresh audit](CANDLE_REFRESH_AUDIT_2026-10-26.md) reproduces three
remaining demand/queue inefficiencies. The subsequent
[refresh repair](CANDLE_REFRESH_REPAIR_2026-10-26.md) implements and validates
those fixes; the evidence below describes the earlier simplification release.

Implements the bounded cleanup from the
[recent-edits review](RECENT_EDITS_REVIEW_2026-10-26.md). A recovery snapshot that
inserts a missing candle before a manually inspected window now retains the
inspected timestamps. The original five-minute backward drift reproducer now
reports zero drift at DPR 1, 1.25, 1.5, 2 and 3.

## Shared viewport policy

`web/src/chart/chart-viewport.js` captures both visible timestamp anchors with
their fractional logical offsets, then resolves those times on the changed
chart-wide timeline. Inserts inside the window can increase its logical span
while preserving both timestamp edges. Sparse rows, removed heads, prepends,
overlay-only timestamps and off-data margins use the same mapping operation.
If an edge is removed, a surviving anchor supplies its translation. If no
anchor overlaps, the native viewport fallback is left in place.

The helper replaces the controller's separate first/tail-anchor adjustment,
live-eviction shift and overlay fallback restore. The history loader keeps its
compatibility view metadata but no longer queues a competing native range.
Deferred overlay phases capture the current viewport at each frame, preserving
intervening navigation. Nested mutations restore once. Explicit user ranges,
selection changes and Fit still own their requested view. Ordinary latest-bar
updates remain `series.update`; conflation reconciliation still rebuilds the
canonical array when required by the pinned 5.2.1 library.

The expanded real-library fixture tests inserted rows before and inside the
window, simultaneous prepend/trim, sparse head eviction, off-data margins,
independent overlay timelines, native/canonical equality, and fractional
anchors across five display densities. Its standalone run passes 290 checks.

## Explicit fetch plans and proof

`FetchPlan` names the consumer lane, requested range, live/fixed behavior and
chunk limit. `FetchResult` returns candles and the actual dispatched through
boundary. `NewHTTPFetcher` performs one attempt; the store owns retries and
releases admission, HTTP and governor capacity before backoff. The production
constructor is `NewWithFetcher`; `New` retains the fixed-range callback adapter
used by existing deterministic fixtures.

Removed managed-retry, recent-repair, background-warm and mutable live-range
context keys. Cancellation, RTT deadlines and cross-layer lane metadata remain
in context. The weighted transport still refreshes live requests after final
admission and accounts for added weight. Fixed historical boundaries stay fixed.
One `tailStart` planner now serves resident preload, hydrate, visible CVD source
repair and interactive chart suffix validation. A named read purpose replaces
four positional read-mode booleans. Local background pacing, process-wide IP
accounting, bounded priority fairness, flight promotion and gap-generation
ownership remain intact; this is not a scheduler rewrite.

Production-adapter regressions check that returned proof equals the request
actually sent after admission, that fixed history does not advance, and that an
HTTP attempt does not retry internally. Existing cancellation, priority,
retention, continuity, sparse-market and suffix-only tests remain in place.

The DOM reset design is retained. Its existing flash regression now fixes
`Date` during the test and restores it afterward, so size/color assertions do
not drift with wall-clock time under compilation or browser load.

## Verification and release

| Check | Final result |
| --- | --- |
| Complete frontend suite | 1,964 tests across 200 files passed |
| Complete backend race suite | 1,099 test/subtest results, including 792 top-level tests across 22 packages, passed |
| Go vet | Passed |
| Python validation | 166 tests passed |
| Smoke harness | 19 tests passed |
| Isolated live acceptance | All nine required gates passed, including unchanged release/harness fingerprints |
| Exchange history parity | 14 checks; 360 completed OHLCV/trade-count comparisons matched |
| Recovery fault injection | All eight gates passed |
| Browser chart | 653 checks passed; one chart instance; 700 native updates; zero rejected updates |
| Scanner foreground/background soak | 26 checks passed; 32/32 markets ready, none pending at the final sample |
| Browser order book | 57 checks passed; no runtime exceptions or failed HTTP responses |
| Production artifacts | Signed stripped server verified; all 84 gzip/Brotli variants decode exactly |

The full unit/race/vet/Python suites ran separately from the `live` smoke scope.
The new frontend entry is `/dist/main-PRAJBC6A.js`. The server SHA-256 is
`aabb916f5a3f321b5446e74d2d9788db12fa34bd79ae8bfcc4d15dc854196fd3`.
The order-book screenshot was inspected, including the collapsed reset summary.

The original operator was not stopped or restarted by the agent. The user
stopped port 5001 during validation and explicitly requested it remain stopped.
Acceptance used port 5002 and an isolated browser/runtime without copied
credentials, bot state or DOM profiles. Those listeners were closed afterward.
Start the normal launcher when desired to activate the rebuilt release.

## Compact release and remaining limits

Pruned **75 obsolete bundles / 3,150,059 bytes** after live acceptance. Cleared
disposable Vitest/Python/project caches and generated validation leftovers using
the existing cleanup targets. Saved application history, DOM profiles, settings,
offline dependencies, regression tests and the runnable release remain.

The final import graph contains **42 assets**, with **zero obsolete bundles**
left. Every retained tested artifact matches its accepted hash after pruning;
the server signature still verifies. Older open tabs must refresh before lazy
loading modules from a pruned release. Port 5001 remains stopped as requested;
the task's isolated application and browser listeners are also closed.

This verifies the bounded release checks above, not funded execution, a new
overnight soak or continuously fresh history for every inactive timeframe.
Upstream budgets, network interruptions and exchange retention still apply.
[Compact machine-readable evidence](CHART_SIMPLIFICATION_2026-10-26.json)
records outcomes, cleanup totals and source/release fingerprints. Raw task
evidence is under `/private/tmp/pez-implementation-20261026/`.

Reproduction uses `npm --prefix web run test:run`, `go test -race ./... -count=1`,
`go vet ./...`, `make release`, then the isolated smoke:

```sh
PEZ_BROWSER_HEADLESS=1 PEZ_SMOKE_PORT=5002 PEZ_SMOKE_CDP_PORT=9264 \
PEZ_LIVE_REPORT_DIR=/tmp/pez-chart-simplification-reproduction \
bash scripts/live_smoke.sh live
make prune-dist clean-generated-data
```
