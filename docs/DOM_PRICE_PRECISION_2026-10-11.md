# DOM price precision — October 11, 2026

NEAR's three-decimal DOM was caused by the frontend's hardcoded `0.001`
tick floor. Current public metadata supplies `szDecimals: 1` and no `tickSize`,
so loading metadata previously left that floor intact. At NEAR's sampled
`5.87205` midpoint, valid book prices have four decimal places: five significant
figures, rather than five decimal places. The midpoint itself can fall between
valid book prices.

## Exchange contract and repairs

Hyperliquid's [tick and lot size documentation](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/tick-and-lot-size)
permits at most five significant figures and `6 - szDecimals` decimal places
for perps. Integer prices are allowed regardless of digit count. This terminal
uses native and xyz perps; the spot eight-decimal rule does not apply.

- `web/src/state/coin-meta.js` now derives nominal price ticks from loaded
  size precision as `10^-(6-szDecimals)`. An explicitly supplied tick still
  overrides the derived value. Legacy defaults remain the fallback for missing
  metadata. The DOM and order helpers continue applying the price-dependent
  significant-figure restriction on top of this nominal increment.
- The same metadata lookup now preserves `szDecimals: 0`; it previously
  substituted `3`. The fetched active universe contains 101 zero-decimal assets.
- `web/src/render/dom-ladder.js` checks the highest visible price as well as
  the midpoint. It temporarily coarsens the grid when a view crosses a decade
  threshold, keeping every row selectable without changing its displayed price.
  The reproduced old `10.0055` row was rounded to `10.006` when picked.
  This also protects rows during the existing base-spacing hold interval.
- Shared tick derivation makes ticket rounding and DOM trade-price keys agree
  with the finer grid. Durable profiles retain their existing exact-price
  ownership and persisted data.

Five significant figures is a maximum. Coarser grouping can legitimately show
fewer digits. For NEAR near $5.87, the effective base tick is `0.0001`; normal
minimum automatic grouping is five ticks, or `0.0005`, with four decimal places.
Near $10 the effective base tick becomes `0.001`. High integer-priced markets
keep their full integer digits.

## Verification

Read the root README, documentation index, project status, current DOM visual
and profile implementation reports, and the latest trading repair report.
Inspected frontend metadata, formatting, ladder grouping, trade-price keys,
click-to-ticket rounding, backend metadata delivery, and exchange order-price
normalization. Backend order normalization already applies the documented
fractional-price restrictions and integer exception; no backend change was made.

Public `/info` metadata and all-mids snapshots were fetched for the native and
xyz venues. Across **292 active priced markets (178 native / 114 xyz)**, the
audit rendered **7,300 rows** and checked labels, significant figures, decimal
limits and exact ticket-rounding parity: **zero failures**. The old defaults
would have produced coarser base spacing on **172** of these markets. Delisted
and unpriced markets were excluded; all 368 metadata entries were inspected.
This is a snapshot-driven renderer audit, not a live browser stream for every
market. Its disposable snapshot test was removed after preserving the results.

Permanent regressions cover NEAR's four-decimal ladder and exact selection,
separate adjacent-price trade buckets, zero size decimals, explicit tick
overrides, the $10 boundary, and 105 grid views across size-decimal values 0–6
and 15 price magnitudes. Existing DOM scale and profile checks also pass.

- Full frontend: **188 files / 1,773 tests passed**.
- Frontend production build passed, including compressed assets.
- Entry: `/dist/main-XKGJRRZK.js`; stylesheet: `/dist/styles-CDL3EN2U.css`.
- Isolated live book scope exited **0**, with all seven gates passing:
  harness, readiness, health, book, profile checkpoint, profile restart and
  unchanged artifacts. **41 browser checks**, nine checkpoint checks and seven
  restart/archive checks passed. The browser checks include actual BTC/NEAR
  row precision and exact price selection. The NEAR screenshot was reviewed
  and visibly shows four decimal places. Receive-to-DOM p95 was **16.2 ms BTC /
  16.5 ms NEAR** with the saved 37-market watchlist.

The live runner shut down its isolated browser/server and removed its runtime.
It copied no signing credentials or bot state and submitted no trading orders.
Public-profile reset/archive was exercised only in its disposable runtime.

Refresh the browser to load the rebuilt frontend. The backend executable and
operator process were not changed by this repair.

## Requested audit cleanup

Removed recent DOM public snapshots, audit output, browser screenshots, build
and test logs, and the 20 KiB Vitest result cache. Also removed completed older
temporary Go/npm audit caches, the SDK comparison environment, diagnostic
executable, superseded scanner verification copies, historical DOM audit output,
and retired review/liquidity/scanner log files under `/private/tmp`. Process
inspection found no active audit, test or server process using these files.

The removal covered **58 targets / 11,712 files**, totaling **1,234,607,290 file
bytes** and **1,271,062,528 allocated bytes** (about **1.27 GB**). Temporary cleanup
scripts and their result file were then removed after recording these totals.

All **1,358 protected source and release files** retain their pre-cleanup hashes.
The current release resolves **43 reachable JS/CSS assets / 402 import and worker
edges**, and all **88 gzip/Brotli variants** decode exactly. Regression tests,
audit tools, linked compact JSON evidence, Markdown records, saved data,
dependencies, backend executable and prior raw hashed assets remain. No source
or build changed during cleanup; the earlier 1,773-test and live verification
results therefore apply to the same artifacts.
