# Chart preparation delay audit — October 24, 2026

**Repair follow-up:** implementation and release acceptance are recorded in
[CHART_DELAY_REPAIR_2026-10-24.md](CHART_DELAY_REPAIR_2026-10-24.md). The findings
below describe the pre-repair release and retain its diagnostic evidence.

**Five scheduling/freshness edge cases reproduced.** These explain how the
previous store-local queue repairs can coexist with slow CVD recovery and
multi-second resident-chart loads. This investigation used source tracing,
read-only live requests, and temporary Go test overlays with fake upstreams.
Production sources, the binary, and port-5001 PID 57781 were not changed.

## 1. Recent-repair priority is lost at the HTTP adapter

`repairOnDemand` marks work with `recentRepairBudgetKey`, and `fetchChunked`
uses that marker for local budget admission. But `postCandleSnapshot` in
`internal/infrastructure/candlecache/fetcher.go:67` unconditionally sets
`infogovernor.Background` and acquires the background governor lane.

The production fetcher therefore reaches the transport as background work.
The process-wide limiter applies its background reserve (120 weight), rather
than the enrichment reserve (80) or visible-chart reserve (20). The diagnostic
test calls the production `NewHTTPFetcher` through `repairOnDemand`; its
observed transport lane is **background**.

Existing queue regressions used injected fetch functions, which verified local
admission but did not exercise this adapter boundary.

**Repair direction:** carry explicit consumer intent through the store,
governor, and weighted transport. Only work required by a current visible
consumer should receive that urgency; broad warming must retain background
priority and all requests must keep paying the shared weight budget.

## 2. Queued verification can be stale on arrival

`repairOnDemand` captures `endMs` and `gapGen` at `store.go:1120`, before
`fetchChunked` waits for budget/HTTP admission. That end remains fixed on the
wire and in the resulting proof. Coalescing an existing repair does not advance
its target.

The live SILVER observation provides exact evidence:

| Field | UTC, October 24 |
| --- | --- |
| Verification target | 15:49:22.162 |
| Recorded completion (`fetchedAtMs`) | 15:51:52.905 |
| Target-to-completion lag | **150.743 seconds** |
| First sampled fully enriched 4h response | 15:51:57.762 |

The proof was already older than the **120-second live freshness limit** when
it completed. A later live read can immediately require verification again,
even though the repair just consumed upstream work. Current-week closed 4h CVD
can nevertheless be correct because its buckets ended before that proof bound.

A controlled admission pause reproduced the same mechanism: an 81ms queued
wait remained embedded in the outgoing request's old target. Live timestamps
measure end-to-end delay; existing metrics cannot assign the 150.743 seconds
precisely among local admission, global admission, HTTP, and processing.

**Repair direction:** refresh/coalesce the target at actual dispatch and recheck
the required boundary after completion. Preserve gap-generation ownership,
coverage honesty, and any incremental weight charge when extending the range.
A received-at timestamp must not be substituted for actual verified coverage.

## 3. Retry backoff occupies the shared HTTP slot

`fetchChunked` holds `fetchSem` and lane admission across the entire injected
fetch call (`preloader.go:287–302`). The production fetch call includes its
whole retry loop, including **2s, 5s, and 15s sleeps** and repeated global
admission waits. During those sleeps no request is on the wire, but an urgent
repair still cannot use the slot.

A fake 503 followed by success produced HTTP order
**NORMAL → NORMAL → URGENT**. The urgent request could not run during the
normal request's retry sleep. Four 25-second HTTP attempts plus configured
backoff can occupy roughly 122 seconds before adding admission waits.

**Repair direction:** schedule individual HTTP attempts, releasing dispatch
ownership during backoff and requeuing fairly by consumer urgency. Retain
serialization, cancellation, per-attempt accounting, and bounded retry limits.
Simply increasing background concurrency would not address the ownership issue.

## 4. Stale-tail validation repeats the full resident history request

`serveStoredChartCandles` first materializes resident history, then rejects its
live-edge proof if older than two minutes (`cmd/server/chart_candles.go:84–99`).
The passthrough subsequently sends the original full requested range. It does
not synchronously verify a small suffix and then assemble the complete chart
from the already-resident history.

The isolated server-boundary probe seeded complete resident depth and a
five-minute-old proof. A **190-day / 4,560-hour** request went upstream in full.
This is additional work even when only tail verification is missing.

A current live GRAM 1h comparison measured:

| Read | Source | Total time | Decoded response |
| --- | --- | --- | --- |
| Expired proof | Upstream passthrough | **609ms** | 2,744 rows / 407,350 bytes |
| Immediate repeat | Resident store | **12ms** | Same row count and bytes |

The earlier 7.4-second browser sample did not record stage timings and changed
coin/timeframe together, so its exact breakdown cannot be recovered. This
confirmed refetch behavior adds avoidable network/admission work and makes
selection latency depend on upstream conditions.

**Repair direction:** when resident depth is complete, synchronously verify the
required suffix, merge it, and return the full requested stored chart. Include
the unfinished previous bucket and earliest unresolved gap. Missing depth or
unavailable coverage must keep the existing full-fetch/retention path. Do not
restore stale previews or weaken historical verification to make loading appear
faster.

## 5. Watchlist tail cadence depends on a blocking reconciliation pass

The coordinator executes `reconcile` synchronously. Watchlist tail refresh is
after the cold display-warming loops; deepening also occupies the same pass.
The next timer event cannot preempt an unfinished pass. A configured 60-second
interval therefore does not bound the age of a watchlist tail.

The coordinator probe held an unrelated cold warm and observed that an
already-covered active watchlist tail could not reach its refresh callback.
Active checks between items do not interrupt the item currently blocking.

**Repair direction:** bound work per pass or give covered watchlist tails a
separate cancellable/coalesced refresh schedule. Keep the admitted set,
active-timeframe scope, and shared budget; do not continuously refresh the
entire market/timeframe universe.

## Evidence, scope, and priorities

All five targeted diagnostic expectations failed against the current code,
reproducing the undesired behaviors. They are extra overlay tests, not a fresh
failure of the accepted release's committed regression suite. The final probe
run had no test panic or race report. No real upstream requests were issued by
the overlay tests; the GRAM timing pair used ordinary live candle reads.

Highest priority is end-to-end repair urgency plus fresh dispatch targets,
followed by attempt-level retry ownership. The resident-history/suffix path
addresses visible load cost, and bounded coordinator work addresses preparation
drift. Stage timing should accompany those changes so queue time, weight wait,
HTTP time, and client settlement can be distinguished in future observations.

The existing trust guards continue to matter: the sampled completed candles
matched the exchange, and unsupported CVD used fallback until repair. These
findings concern scheduling, repeated work, and freshness convergence; no new
indicator formula change is indicated.

[Machine-readable evidence and probe sources](CHART_DELAY_AUDIT_2026-10-24.json).
Overlay configuration, probe sources, and the final characterization log are
also retained in `/private/tmp/pez-delay-audit-20261024/`. The disposable Go
build cache was removed after the investigation.
