# Wiring efficiency audit — October 12, 2026

The repaired wiring has useful ownership, cancellation, priority and render
boundaries. This follow-up removes repeated work within those boundaries and
an unnecessary dependency between public metadata and account leverage.
It preserves market data, scanner arithmetic and execution admission.

## Review scope

Reviewed the October 12 origin audit and endpoint evidence, architecture and API
contracts, current project status, October 11 execution repairs, October 4
performance/orderbook follow-ups, October 7 dashboard diagnostics/repairs,
scanner source/ranking/accuracy notes, DOM profile ownership, and the live
validation runbook. Historical timings are background rather than current
acceptance results.

Regenerated the literal/import endpoint inventory: **53 API operations on 51
paths**, no unregistered frontend paths, no unresolved handlers. Manually
reviewed shared transport and hot paths, rather than claiming another line-by-line
audit of every endpoint or production module.

| Path reviewed | Efficiency finding |
| --- | --- |
| Public HTTP reads, proxy, metadata, account refresh | Existing TTL/coalescing, session fences and priority lanes are retained. Public metadata no longer waits for account leverage. |
| Upstream market reader → downstream queues | Decode/routing is already separated from account delivery. Broadcast decoration was repeated per recipient; one immutable frame is now shared per lane. |
| Public trades → flow/replay identity windows | Expiry unnecessarily scanned and copied all retained identities after each accepted print. It now visits only the expired/protected prefix. |
| Candle snapshots/live ticks → chart, cache, RVWAP | Same-bucket merge copied the entire array twice, and shared histories were merged independently. Both costs are removed. |
| Market sources → scanner → cards | Full-history JSON signatures and repeated full-history source-window filtering consumed recurring main-thread time. Exact scalar comparisons and suffix scans replace them. |
| Book/trades/mids → price, DOM, panel scheduling | Existing animation-frame coalescing, incremental DOM writes, independent fast/deep/BBO freshness and one-second scanner evaluation bound remain useful. |
| Background hydration, public pollers, account/execution | Existing foreground/background separation, cancellation, tab leadership, bounded workers and shared exchange budget remain intact. |
| Profile/checkpoint, indicator worker, release paths | Profile checkpoint I/O is already off the trade reader; research projection work already uses the worker pool in production. Atomic publishing and compressed static assets remain intact. |

## Implemented changes

1. **Exact scanner source revisions.** Retain the eight consumed scalar values
   per row and a local revision token instead of rebuilding a large JSON string
   on every evaluation. Compare every row, including interior OHLCV and CVD
   corrections made in place. Retention is bounded to 131 coins; eviction cannot
   reuse an earlier revision. Freshness, boundary and coverage checks still run.
2. **Bounded scanner windows.** Find the required recent suffix directly,
   preserving `filter(...).slice(-N)` order even for unordered input. The five
   7D/30D/90D source windows no longer scan all 5,000 rows each time a live
   estimate changes. Candle validity checks use scalar comparisons without
   temporary field/value arrays. Scoring formulas are unchanged.
3. **Cheaper candle delivery.** Replace the forming tail with one array copy.
   When chart/cache/RVWAP share the same input array, reuse its exact merge.
   Independently enriched histories keep separate merges and CVD deltas;
   old arrays and candle rows remain unchanged.
4. **Cheaper flow replay retention.** Stop expiry after enough non-live arrival
   keys are removed; preserve protected out-of-order identities and FIFO order.
   Reuse the backing buffer and compact only when its tail runs out of space.
   Replay coverage, the 500-print live sample and 1,200-key retention are unchanged.
5. **Shared broadcast encoding.** Decorate each logical broadcast once per lane
   and enqueue the same immutable bytes for all recipients. A broadcast's
   `eventId` is shared by its recipients; targeted snapshots have their own ID.
   Trading/market sequences, recipient filtering, queue capacities, disconnects
   and backpressure remain separate. Encoding now allocates its final buffer
   directly instead of constructing an intermediate prefix string.
6. **Metadata without leverage delay.** Start metadata and account reads together,
   observe failures immediately, and paint public fields when metadata settles.
   Start a necessary funding fallback at that point as well. Leverage completion
   and later funding paint retain the captured account epoch/address checks.

## Measurements

Synthetic local computation, **not browser interaction percentiles or exchange
latency**. Three alternating-order paired runs compare preserved original source
with the final implementation. Scanner uses 38 coins × 5,000 four-hour rows with
exchange-shaped string OHLCV fields; each run has 15 warmed scanner samples and
seven 300-tick candle batches. Go uses a source overlay for the original code,
the same benchmarks, and 500 ms per case. Tests/browser activity and the operator
app were running during these observations, so absolute timings include machine
contention. Per-run samples and output hashes are retained in the evidence.

| Fixture | Before median | After median | Improvement |
| --- | ---: | ---: | ---: |
| Scanner, unchanged history | 107.87 ms | 32.48 ms | 3.32× |
| Scanner, changing live estimates | 370.91 ms | 212.01 ms | 1.75× |
| 300 forming-tail updates, 40,000 rows | 190.09 ms | 9.25 ms | 20.55× |
| 16 KiB market broadcast, four tabs | 22.42 µs | 5.79 µs | 3.87× |
| 16 KiB market broadcast, eight tabs | 52.05 µs | 7.27 µs | 7.17× |
| Flow ingestion with identity expiry | 3.03 µs | 0.54 µs | 5.61× |

Four-tab broadcast allocation falls from **73,843 to 18,432 bytes/event** and
**12 to one allocation**; eight tabs fall from **147,747 to 18,496 bytes/event**
and **25 to two allocations**. Flow remains **102 bytes/accepted print** with
zero rounded allocations/op; an intermediate implementation increased this to
156 bytes and was replaced with reusable FIFO storage.

Scanner/candle result hashes match before/after in every paired case, including
same-array interior volume and CVD corrections. A controlled navigation probe
holds the account response for 100 ms with metadata immediately available:
original first paint is approximately 101 ms; final first paint is under 1 ms
and occurs while account data is pending. Final result hashes match. This proves
removal of a dependency, not a claim about real upstream RTT.

The earlier numeric-candle fixture reported a larger live-scanner speedup
(approximately 3×). The table uses the more representative string-valued repeat.
Raw intermediate observations remain in the compact record; they are not
substituted for the final paired results.

Reproduce local computation with
`node scripts/architecture_audit/wiring_efficiency.mjs [source-root]` and
`go test ./internal/handlers/websocket -run '^$' -bench 'Benchmark(MarketFanout|FlowIdentityExpiry)' -benchmem`.
The passive [two-socket probe](../scripts/architecture_audit/market_fanout_probe.mjs)
requires a credentials-free isolated loopback server outside port 5001.

## Validation

- **1,819 frontend tests / 190 files passed.** Four frontend regressions cover
  shared/distinct candle histories, revision eviction and delayed account reads.
- **746 top-level Go race tests / 22 packages passed**, plus Go vet. Three Go
  regressions cover shared event IDs, lane separation, slow-client overflow and
  replay-retention parity across 200 protected-prefix arrangements. The existing
  opt-in signing exporter remains skipped.
- **12 smoke-harness tests passed.** The first sandbox race attempt stopped six
  packages at forbidden TCP listener creation; the unrestricted complete suite
  passed without permanent test exclusions.
- The first rebuilt release passed live recovery, chart and scanner checks.
  Its passive two-socket probe received **196 matching shared frames** across all
  five market channel types, with no mismatches or parse errors. That probe uses
  the final backend binary; the later metadata change affects only the frontend.
- **Final exact-release live verification passes all eight gates:** harness,
  readiness, health, recovery, chart, scanner, book and unchanged artifacts.
  Recovery passes **8 checks**, chart **363**, scanner **25**, book/DOM **42**.
  Scanner observes six minutes plus one minute in the background; book observes
  BTC and NEAR for 60 seconds each. All 641 frozen source/support/test hashes
  remain unchanged. No application runtime exceptions or failed HTTP responses
  occur in the live book observations.
  BTC/NEAR receive-to-DOM p95 is **16.5 / 16.0 ms** with 37 watchlist markets
  and zero measured long tasks. Observed maxima are **187.5 / 41.1 ms**;
  the BTC outlier is retained, and the p95 pass does not prove every tick paints
  within one frame or identify that outlier's cause.
- Production frontend and backend are rebuilt offline. Final entry is
  `main-LCMFHES3.js`; CSS is `styles-CDL3EN2U.css`. All **42 reachable JavaScript
  assets / 402 import edges** resolve; **88 gzip/Brotli variants** decode exactly.
  Strict server signature verification passes. Backend SHA-256:
  `cb08733efc49885e792dc31c018a0dbfc110d22abc4796ac13c2080ae5997e61`.

The [compact evidence](WIRING_EFFICIENCY_EVIDENCE_2026-10-12.json) preserves paired
benchmark samples/output hashes, final tests and release/source fingerprints,
both live summaries, DOM timing observations, the fan-out probe and intermediate
results. The historical source/document patch was removed during the October 15
archive cleanup; the evidence retains the original hashes. Changes cover ten production files, five regression/benchmark
test files and two reusable probes, plus documentation.

## Remaining performance limits

This audit initially left full live-estimate scanner computation as the next
measured hotspot. The [completed incremental follow-up](WIRING_EFFICIENCY_FOLLOWUP_2026-10-12.md)
implements forward history aggregates with exact source/boundary/ownership
verification and reports a further 5.66× improvement against this audit's release.
Its final tests, release and live results supersede the dated release details
above. Exact full-source inspection and cold-history work remain; no frame-time
or long-session memory-optimality claim follows from these benchmarks.

Upstream feed cadence, RTT and shared REST-weight admission remain latency
floors. Increasing request concurrency or treating old quotes/history as fresh
would not establish a speed improvement. The remaining 38-module import cycle
is a maintenance issue; this audit does not establish a runtime speed benefit
from replacing it. Public-feed smoke does not validate funded order/protection
execution, profitability, OS sleep or an overnight memory soak.

The normal operator process and saved data are preserved. Restart the normal
launcher and refresh to activate both rebuilt components.
