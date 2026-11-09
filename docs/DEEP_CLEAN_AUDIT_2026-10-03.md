# Deep clean audit — October 3, 2026

**Report cleanup (October 3, 2026):** Generated reports, profiles, patches and audit snapshots were removed. This document preserves historical work and results; raw artifacts are no longer available. See [final verification](FINAL_VERIFICATION_2026-10-03.md).

Confirmed cleanup was needed and is implemented. Source changes remove **569 net
lines across 46 files** (101 added, 670 removed), excluding documentation and
generated release assets. The production frontend and signed backend are rebuilt.

## Scope and method

Reviewed the first-party Go and frontend trees: 90 production Go files and 205
JavaScript modules at baseline, plus tests and the HTML/CSS shell. Third-party
`vendor` and `node_modules`, persisted account/market data and historical reports
were outside the removal scope. Two small shared modules bring the frontend
source count to 207.

The audit combined parsed JavaScript import/identifier and duplicate-function
analysis, esbuild's production import graph, Go reachability with and without
test roots, Go AST duplicate-body checks, repository-wide caller searches,
manual review and before/after tests. A source snapshot was taken before editing
because this workspace has no Git metadata. The source patch and snapshot were
used for review and rollback verification before their later report cleanup.

## Changes

| Finding | Cleanup and behavior protection |
|---|---|
| 40 unused frontend import bindings in 18 files | Removed unused bindings; independently checked that every previously reachable browser module remains reachable. All reviewed source imports now have identifier uses. |
| Retired LIQS panel still had toggles, window bindings, delegation, state and CSS | Removed the entire obsolete panel path. Liquidations remain in the scanner's FEEDS view and active data streams. Mobile book flex remains 100%, matching the old default `liq-hidden` rule. Removed the duplicate scanner-hidden CSS declaration. |
| Unused drawing placement map and scanner/ticket locals | Removed the drawing-tools copy of the placement map, unused macro-midrange/current-coin calculations and unused DOM lookup closures. Canonical drawing placement stays in drawing-model; selected coins still obey both scanner liquidity floors. |
| Identical candle timestamp functions and Heikin Ashi calculations | Six consumers share the existing UTC-second normalization semantics through a dependency-free utility. The candle overlay reuses the worker's identical pure Heikin Ashi implementation. Existing exports remain available. Serialized source worker execution was checked for all three calculation types. |
| Identical CVD input helpers | Both indicator adapters share sorting, enriched duplicate preference and last-time extraction. Other sorters retain their different duplicate/input policies. Removed an unused CVD timeframe map and an unreachable empty-array branch. |
| Identical nested-trigger/trigger-price parsing | Account display and order reconciliation share the existing order helper implementations. Their differing TP/SL inference rules remain separate. |
| Uncalled account-runtime coin-wide removal method | Removed `MarkCoinOrdersRemoved` and its never-populated `removedCoins` map, cleanup and read guards. Active order-ID removal, TTL suppression and reconciliation remain covered by the account/order suites. |
| Unused leverage cache and price-cache expiry surface | Removed the unused leverage-cache implementation/port and price-cache `IsExpired`/TTL constructor argument. Price-cache `Get` never consulted that TTL, so its behavior is retained. The active account-scoped frontend leverage cache is unaffected. |
| Uncalled backend wrappers and old declarations | Removed both historical `BroadcastToClients` wrappers, `OrderService.PlaceTriggers`, three unused order models and four unused error sentinels. Active scoped broadcasts, trigger placement and API request/result contracts remain. |
| Uncalled, untested reference-harness methods | Removed `ChunkStore.GetChunk`, `ListChunks`, the unused KV-cache evaluator/result and unused sample pricing variables. The tested reference harness and active Jev trading service remain. |
| Duplicated REST allowance literal | Derived sustained allowance from the existing official allowance minus burst. Values remain 1000/200; limiter tests pass. |

## Verification

| Check | Result |
|---|---|
| Unmodified frontend baseline | 167 files / 1,587 tests passed |
| Unmodified available Go baseline | 590 top-level tests passed |
| Final full frontend | **167 files / 1,585 tests passed** |
| Final available Go race suite | **588 top-level tests passed**; one optional exporter skipped |
| Final touched Go packages after reference cleanup | 17 additional race tests passed |
| Python scanner / CVD / Jev / whale / liquidation | **66 / 15 / 40 / 6 / 16 passed**, 143 total |
| Go vet / staticcheck | Passed |
| Go deadcode with test roots | No unreachable functions reported |
| Go identical-body scan | No identical multi-statement functions with matching signatures reported |
| Frontend parsed unused-import scan | Zero unused bindings found |
| Before/after helper checks | **189 comparisons passed**, including 5,000 generated candles and serialized source worker execution |
| Production frontend / signed backend builds | Passed |
| Final release graph / compressed variants | 48 reachable assets / 96 variants verified |
| Final source / release fingerprint comparison | Matches the passing audit |

The frontend total drops by two because tests for the retired LIQS toggle/setter
were removed. The Go total drops by two because tests for unused price expiry and
leverage cache were removed. No active regression assertion was weakened.

The initial unrestricted Go invocation reproduced the existing sandbox listener
failures. The available suite excludes the same **42 TCP-listener-dependent
tests** as the preceding audit; their source remains enabled and compiled.

## Deliberately retained code and limits

The UI action manifest is unreachable from the app entry because it supports
tests and the browser performance harness. Test reset functions, diagnostic
exports, the tested Jev engineering reference harness and standalone research
validation exports also have legitimate non-runtime consumers. Compatibility
aliases still used by callers were retained.

Similar overlay lifecycle functions capture different chart/series state.
Watchlist and hide-list functions own separate persistence/subscriber state.
Timestamp variants accepting different input shapes and sorters with different
duplicate policies were not combined. Standalone projection model helpers remain
independently usable by their validation scripts. These are not interchangeable
implementations merely because their bodies look similar.

Static reachability is conservative around reflection, runtime bindings and
dynamic imports; passing it does not prove the absence of every possible dead
branch. The existing large import cycle remains separate architecture work.
Later live testing repaired production worker minification, moved both projection
models to a bundled worker and reduced duplicate chart/layout work. The original
source archive reproduced the worker bug, confirming it predates this cleanup.

Initial live attempts hit listener/DNS restrictions and rejected escalation;
those failures are summarized in the final verification record. After Ask for approval enabled
execution, the complete Go suite passed all 630 top-level tests, chart acceptance
passed 341 checks and scanner acceptance passed 13 checks. The current complete live run
passed readiness and every interaction/warm-switch latency budget but failed
heap growth, its 50ms long-task limit and an upstream-response gate. Verified performance repairs include
exact-parity whale calculations, tick formatting and rolling-window eviction. See [final verification](FINAL_VERIFICATION_2026-10-03.md)
for the latest outcome and disposable-file/report cleanup.

The [live smoke runner](../scripts/live_smoke.sh) executes the complete Go race
suite, readiness/health, chart/UI/scanner acceptance and a five-minute soak.
It uses isolated persistence and browser profiles; funded exchange execution
is not covered. Failed runs retain their failures and mark unreached gates
`not-run` rather than certifying earlier results.
