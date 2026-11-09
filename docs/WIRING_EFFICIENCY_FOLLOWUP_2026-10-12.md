# Remaining bottlenecks and redundancy repairs — October 12, 2026

This follow-up implements the remaining measured scanner bottleneck identified
in the [first efficiency audit](WIRING_EFFICIENCY_AUDIT_2026-10-12.md), removes
redundant completion/render work, and verifies a freshly rebuilt release.
The comparison baseline is that audit's repaired release, not the older wiring
release; the two audits' speedups must not be added or multiplied.

## Review and implemented changes

Reviewed the origin audit, architecture, current status, scanner accuracy/source
policy, prior performance evidence, release/cleanup ownership and live runbook.
Rechecked all 53 API operations on 51 paths with no unresolved handlers or
unregistered frontend paths. Profiling the preserved source identified anchored
VWAP and weekly CVD history processing as the largest recurring scanner costs.
No Go source changes were needed in this follow-up.

| Path | Repair and preserved contract |
| --- | --- |
| Scanner source revisions and indicators | Cache forward prefix aggregates for anchored/rolling VWAP, weekly CVD and volume profiles. Add the current tail in the original arithmetic order; never subtract a retired tail. Exact comparison of all eight consumed fields still covers every source row. Interior edits or row-count changes discard aggregates. |
| Scanner windows | Share monthly/quarterly windows with 30D/90D VWAP, reducing five windows to three. Cache prefix validation and continuity, while checking source age, range proof, calendar/bucket boundaries and tail validity at each evaluation. Retain indices into the current source rather than borrowed row objects. Equivalent REST adoption cannot leave references to mutable retired rows. |
| Profile bounds, calendar anchors and irregular histories | Rebuild prefix bins when price range or bin count changes. Calendar anchors invalidate year/quarter/month/week sums. Unordered/future input falls back to the original full calculation. Original full helpers remain independent test oracles and supported fallbacks. |
| Metadata, funding and account leverage | Paint each independently completed read immediately. Suppress identical completion paints inside one request; cache-hit paints remain unconditional. Recheck captured account ownership both when painting and when returning/caching a result. |
| Ticker snapshot updates | Statically import the already-required state setter, removing a dynamic import and Promise allocation for each 24h snapshot update. |
| Rejected live candles | Merge identity rejects older buckets and lower trade counts before chart/CVD/quote/preview work. RVWAP cache, buffer and freshness advance only when its own merge accepts a change. Accepted candle enrichment and distinct source ownership remain supported. |
| Retired orderbook hook | Remove the empty scheduler, callers, exports and root compatibility binding, including a dynamic import solely used to call it. The live DOM scheduler remains active; its existing regression now exercises the real coalesced render path. |

Caches remain bounded to 131 coins and retain small aggregates, bin arrays and
window indices alongside the existing exact source scalar snapshots. No retained
normalized full histories or additional worker messages are introduced. History
corrections, newly appended rows and profile range changes still require prefix
recalculation. Exact source inspection remains linear in history size.

## Paired computation results

Three alternating-order paired runs after tests and rebuilding finished compare
preserved baseline source with final source: 38 coins × 5,000 exchange-shaped
string-valued four-hour candles, 15 warm scanner samples per case. Values are
medians across the three run medians. Other system activity was not controlled.
These measure synthetic local computation, not exchange or browser latency.

| Workload | Baseline | Final | Result |
| --- | ---: | ---: | --- |
| Changing forming-candle scanner evaluation | 126.830 ms | 22.414 ms | **5.66× faster** |
| Unchanged history scanner evaluation | 18.076 ms | 18.279 ms | Essentially unchanged; approximately 1% timing variance |

All five benchmark scenario output hashes match exactly, including closed/live
interior volume and CVD corrections. The unchanged candle-merge helper's small
timing variation is not attributed to these repairs. A run overlapping the
release build is retained as an intermediate observation and excluded from the
final comparison.

## Validation and release

- **1,829 frontend tests / 191 files pass.** Added incremental/full-calculation
  equality, calendar/malformed/unordered history, interior mutation/expiry,
  equivalent-array ownership, independent metadata completion and rejected-tick
  freshness regressions. Existing render coverage now calls the real scheduler.
- **320 differential evaluations pass** against preserved baseline source,
  comparing complete opportunity objects exactly, without tolerances. Cases
  cover dense/sparse/unordered/duplicate/malformed sources, month/week/year
  transitions, live tails, interior correction, appended rows, invalid volume,
  CVD fallback, gaps and proof expiry. The reusable runner is
  `scripts/architecture_audit/scanner_incremental_parity.mjs`.
- **746 top-level Go race tests / 22 packages pass** on a forced complete repeat.
  The initial run passes 744 tests with two unchanged freshness tests skipped
  just after a four-hour boundary; both pass after their existing fifteen-minute
  guard expires. The optional signing-export test remains opt-in.
- **Go vet**, **85 scanner Python validation tests**, and **12 smoke-harness
  tests** pass.
- Offline `make release` completes. Strict backend signature passes. Entry:
  `main-WODHRDXC.js`; CSS: `styles-CDL3EN2U.css`. All **40 reachable JavaScript
  assets / 380 import edges** resolve, down from 42 / 402; all **84 gzip/Brotli
  variants** decode exactly, down from 88. Backend SHA-256 is unchanged:
  `cb08733efc49885e792dc31c018a0dbfc110d22abc4796ac13c2080ae5997e61`.
- **All eight final live gates pass:** harness, readiness, health, recovery,
  chart, scanner, book and unchanged artifacts. Recovery passes **8**, chart
  **363**, scanner **25**, book/DOM **42** checks. The isolated release uses public
  data without copied keys/bot state. Scanner observes six minutes plus one
  minute in the background; BTC/NEAR book observations last sixty seconds each.
  All 643 frozen source/support/test hashes remain unchanged.
- The first live run passes 362 chart checks and fails one comparison between a
  retained startup snapshot of a closed four-hour candle and a later REST source
  with higher volume/trade count. An unchanged repeat reproduces it and is
  interrupted after chart verification. The smoke script now performs an
  authoritative browser repaint before comparing it with the authoritative REST
  response; the final suite passes all the original checks and exact fields.
  This tests authoritative payload adoption rather than equality across a
  cached startup snapshot and a later source revision. Both failures and the
  interrupted run remain recorded. Production source/build is unchanged by this
  harness correction; no tolerance or acceptance threshold is relaxed.

Final receive-to-DOM observations (sixty seconds per coin):

| Coin | p95 | Maximum | Measured long tasks | Watchlist |
| --- | ---: | ---: | ---: | ---: |
| BTC | 16.4 ms | 29.8 ms | 0 | 37 |
| NEAR | 16.0 ms | 28.9 ms | 0 | 37 |

The maxima are retained; a p95 pass does not mean every update paints within
one frame or establish the cause of individual outliers.

[Compact evidence](WIRING_EFFICIENCY_FOLLOWUP_EVIDENCE_2026-10-12.json) preserves
paired samples, exact differential output, test summaries, release/source
fingerprints, final live results, timing outliers and intermediate observations.
The historical source/document patch was removed during the October 15 archive
cleanup; baseline fingerprints remain in the evidence. Cleanup removes task Go/Vitest caches, raw before/after reports, preserved
source scratch and the interrupted browser profile after retaining compact
evidence and the reviewable patch. Completed file/byte counts are recorded in
evidence. Saved data, dependencies and release assets remain.

## Remaining limits

Exact all-row inspection accounts for most unchanged-source fixture work.
Moving it into a worker would require clone, ownership and input/paint evidence;
this audit does not establish that such a change would improve the release.
Cold history adoption and profile range changes still do more work than warmed
tail updates. No main-thread frame-time, overnight memory or universal optimum
claim follows from these computation tests.

The heuristic structural scan still finds 38 modules in the existing larger
import cycle; removing the retired hook does not eliminate that cycle. Upstream
feed cadence, RTT and shared REST-weight admission remain latency floors.
Public-feed smoke does not cover funded order/protection execution, OS sleep or
an overnight soak. Existing test gates and exchange admission limits are intact.

The normal launcher, saved history, settings, keys, vendor/dependencies
and old raw hashed assets for open tabs are preserved. Restart the normal
launcher and refresh to activate the rebuilt release.
