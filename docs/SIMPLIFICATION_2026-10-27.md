# Code simplification — October 27, 2026

Removed **439 net source lines** across nine first-party files (85 added,
524 removed). The current frontend builds successfully and passes the same
1,964 tests as the unmodified baseline. Refresh to use the rebuilt frontend;
the backend executable and running operator process were preserved.

## Changes

| Duplication | Consolidation |
| --- | --- |
| Renko, ATR, brick quantization and price rounding in both the overlay and worker module | `candle-overlay.js` imports/re-exports the existing pure worker helpers. Public overlay exports remain available. The pure algorithms are unchanged, and the entire rendering/controller section is byte-for-byte unchanged. |
| Five identical timestamp normalizers in the chart overlays | Monthly profiles, session VWAP, rolling VWAP, whale markers and liquidation clusters use the existing dependency-free `utils/candle-time.js`. Existing public exports remain available. |
| Snapshot reading/expansion and forecast summaries in both projection validators | `scripts/lib/projection-validation.mjs` owns the shared functions. Each CLI retains its own horizon selection, splits, scoring calls, model selection and promotion gates. Legacy row snapshots and columnar snapshots retain their existing behavior. |

The source edits remove duplicate implementations without adding wrappers or
dependencies. The current 42-asset production graph is **4,801 bytes smaller**
uncompressed, **1,244 bytes smaller** with gzip and **289 bytes smaller** with
Brotli. This measures bundle size, not a demonstrated runtime speedup.

## Verification

| Check | Result |
| --- | --- |
| Full frontend before and after | **200 suites / 1,964 tests passed**, both runs |
| Old synchronous calculations versus the final overlay exports | **6,259 exact comparisons passed** across 326 deterministic fixtures, including both candle field schemas, seconds/milliseconds, tiny prices, malformed rows, ATR periods, fixed/percent sizing, forming exclusions and live end times |
| Timestamp behavior | **51 exact comparisons passed**, including the millisecond threshold and invalid values |
| Projection CLIs before and after | All three report modes match exactly after excluding `generatedAt`; Markdown matches byte-for-byte. Exercised uncompressed legacy rows and gzip columnar input. Test cohorts contain 23 day-horizon observations per evaluated test model, eight week-path observations and three month-open observations. These fixtures test equivalence, not model promotion. |
| Existing Python regressions | **166 passed** |
| Existing Node smoke-harness regressions | **19 passed** |
| Production build | Passed; entry `/dist/main-Q7PCESA6.js` |
| Current compressed assets | **84/84** decode exactly to their source assets |
| Change boundary | Only the eight intended existing source files differ from the backup, plus the new helper. Backend source, maintained tests and pure worker algorithms are unchanged. |

The frontend suite includes the minified serialized/compiled worker checks and
overlay calculation, rendering and lifecycle regressions. Real-browser canvas
acceptance remains unrun as described below. No assertions or tests were removed.

## Deliberately retained differences

The synchronous and worker volume-profile implementations have different input,
period-edge and POC fallback behavior. Their similar appearance does not make
them interchangeable. Sorters also retain their different input/duplicate
policies. Overlay attachment routines keep their existing state ownership, and
the Python research oracles remain independent of the production calculations.

A candidate change sorting normalized timestamp keys improved a shuffled
4,800-row fixture by approximately 1.86×, but slightly slowed ordered/reverse
fixtures (approximately 0.97–0.98×). It was rejected because normal history is
ordered. No sorting optimization or numerical-policy change was included.

## Live-check limitation and final state

Attempted the existing isolated `live_smoke.sh chart` gate. Its harness checks
passed, but this session denied binding port 5002 (`operation not permitted`)
and could not resolve `api.hyperliquid.xyz`. The isolated server shut down and
its temporary runtime was removed. The readiness gate therefore failed;
health, chart and chart-history gates did not run. This is not fresh live
acceptance. Local health access to port 5001 was also unavailable.

The original operator remains PID 21821; it was not restarted or signaled.
The backend executable hash is unchanged. Saved settings, market/account data
and the operator's collector state were not edited. Older raw frontend assets
remain available for existing tabs through normal build publication.

[Compact evidence](SIMPLIFICATION_2026-10-27.json) records source fingerprints,
bundle totals and test results. Source/release backups, a unified source patch
and raw logs are in `/private/tmp/pez-simplification-20261027/`. Only Python
bytecode created by this verification was removed; prior caches were retained.
