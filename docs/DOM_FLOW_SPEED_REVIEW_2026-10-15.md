# Live DOM book and flow review — October 15, 2026

The live ladder already forwards best quotes, fast near-depth and deeper
snapshots without a polling delay. Active book and trade changes share one
next-animation-frame render. This review removes unnecessary flow work and
directional text, improves sparse whale visibility, and adds independent live
flow and whale rendering checks.

## Changes

- Flow ingestion appends chronological batches without sorting the entire
  retained window. Late or internally reordered batches still sort before
  expiry and capacity handling. The 12,000-print bound and exact timestamps
  remain in force.
- Removed the Flow/Whale directional labels, their 600 ms text hold, and the
  price-response row. Warming, offline, incomplete and thin/empty sample
  statuses remain. The bars update directly from the current 30-second window.
- A covered Whale meter uses full meter opacity even with only one qualifying
  print. Previously one or two prints reduced meter opacity to 35%. The thin
  sample status remains; the parent Whale row retains its normal visual style.
- Extended the maintained order-book smoke with independently deduped wire
  trades, Flow/Whale ratio comparisons, changed-meter latency, visible whale
  marker checks, and an isolated browser replay for whale thresholds, sides,
  major tier and duplicate handling.

## Fresh results

Real browser, isolated public-feed server, 36 saved watchlist symbols, 30 seconds
each on BTC and NEAR. The browser remained visible to its renderer in headless
Chromium. These are DOM-write timings, not physical screen presentation.

| Measurement | BTC | NEAR |
| --- | ---: | ---: |
| Received book/quote messages | 279 | 230 |
| Receipt to ladder mutation, p95 | 15.9 ms | 16.2 ms |
| Receipt to ladder mutation, maximum | 27.2 ms | 27.0 ms |
| Changed Flow meter receipt to DOM, p95 | 12.1 ms | 14.1 ms |
| Measured trade-driven Flow meter changes | 9 | 18 |
| Exchange timestamp age at receipt, median (book) | 282 ms | 277 ms |
| Fast depth median interval | 549 ms | 555 ms |
| Deeper depth median interval | 5.42 s | 5.34 s |
| Observed long tasks | 0 | 0 |
| Received valid public prints during measurement | 121 | 58 |
| Received individual prints qualifying as whales | 1 | 0 |
| Wire-to-meter ratio mismatches | 0 | 0 |

All **52 browser checks pass**, including live flash colors, flow ratios,
marker presence, no direction labels, price selection, profile continuity and
absence of page exceptions or failed HTTP responses. Known whale replay passes
for $99,999 exclusion, $100,001 buy and $250,001 sell markers, the larger tier,
and duplicate delivery without additional flow or marker changes. Replay is
explicitly synthetic and browser-only; it never enters the backend collector
or exchange. The browser reload discards it.

All seven runner gates pass, including profile checkpoint, restart/archive/reset
and unchanged release/harness artifacts. Profile capture has 9 passing checks;
restart/archive/reset has 7. The reviewed panel screenshot has no direction
text and keeps both pressure meters and the expanded ladder visible.

The meter timing probe only measures actual changed meter writes associated
with a pending trade batch. An unchanged rounded ratio needs no DOM mutation;
pending samples are cleared after the next render opportunity so later window
expiry is not mislabeled as delivery latency. There were insufficient changed
live Whale meter samples for a separate whale-latency percentile. The replay
verifies whale rendering on the frame path without inventing live activity.

Frontend: **1,878 tests in 194 files pass**. WebSocket and durable profile
packages pass `go test -race`. Production frontend builds successfully, and
the operator's port 5001 returns HTML identical to the rebuilt index. Refresh
an existing browser page to load the new bundle. No backend code or binary was
changed, and the operator process was not restarted.

A dense ingestion benchmark at the 12,000-print cap measures 1,000 ordered
batches in median **279.1 ms before / 6.26 ms after**, approximately **44.6×**
faster for this operation. **1,512** before/after comparisons agree across
10/30/60-second windows, late/reordered prints, overflow and expiry. This is
synthetic computation evidence, not a 44.6× end-to-end latency improvement.
The original ladder baseline was already 15.8/16.0 ms at p95; the final ladder
timings are effectively the same within normal scheduling variation.

## Whale interpretation and limits

The backend and browser consistently require **$100,000 per individual print**
for whale flow and ordinary whale markers, and **$250,000** for the major tier.
Many smaller prints totaling $100,000 do not constitute one whale print. The
Whale bar represents the latest **30 seconds**; ladder markers represent
observed session prints at visible price buckets. Marker tiers extend through
$5 million. This review does not lower thresholds to create additional signals.
Both the initial expanded run and the final run observed one BTC whale and no
NEAR whales in their respective 30-second measurement intervals.

The remaining dominant delay is upstream of the browser. Best quotes are
change-driven; fast near-depth and deeper snapshots have their own source
cadences. The official [Hyperliquid subscription documentation](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/websocket/subscriptions)
describes BBO updates on changed block quotes. The fast/deep intervals above
are directly observed rather than inferred from the documentation.

No finite test proves an absolute maximum speed or minimum latency across all
network conditions, host loads and market regimes. Receipt-to-DOM excludes
source age, and timestamp age also depends on clock alignment. The 2.5-second
grid-grouping holds stabilize the price axis; they do not buffer incoming book
or flow values. Quiet-market maintenance and flash fade timers remain separate
from the next-frame live update path. No overnight or OS sleep test is claimed.

The subsequent requested cleanup removed disposable `/private/tmp/pez-dom-speed-*`
reports and the temporary Go cache. It also pruned 27 obsolete frontend bundles
and test caches from the project. The 42 current release assets remain reachable,
all 84 compressed variants decode correctly, and retained source/release hashes
are unchanged. The [compact evidence](DOM_FLOW_SPEED_EVIDENCE_2026-10-15.json)
retains the measurements, test results, hashes and cleanup details.
An initial sandboxed live attempt could not reach readiness. A preliminary
expanded probe correctly matched flow values but misattributed unchanged meter
expiry as latency and read pooled row positions after a synthetic price move.
The corrected probe passes without changing the production render path or
loosening its 50 ms p95 acceptance threshold.
