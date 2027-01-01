# Candle refresh workload audit — October 26, 2026

**Implementation follow-up:** all three findings are now addressed. See
[repair and rebuilt-release validation](CANDLE_REFRESH_REPAIR_2026-10-26.md).
The investigation below records the original baseline and overlay evidence.

Investigated the repeated background/scanner renewal waits after the
[viewport/fetch simplification](CHART_SIMPLIFICATION_2026-10-26.md). Three
controlled reproductions identify avoidable work. The first has a small
candidate fix validated through Go overlays. No application source, release
artifact, exchange budget, user setting or running process was changed.

Comparison with the source snapshot taken before the simplification confirms
that these three scheduling behaviors were already present. They were not
introduced by the explicit fetch-plan refactor.

## 1. Closed-history reads renew an unnecessary forming tail

`candlecache/store.go:735` computes `healTail` using the two-minute live-tail
policy. `ServeClosedInfoRequest` can return valid closed history while also
calling `scheduleTailRepair`, because the subsequent guard excludes scanner
reads but not closed reads. For a shed 1h feed, each later scan after that
two-minute expiry can repeat the REST request even though the closed hour is
already finalized.

The caller in `cmd/server/cvd_scan.go:211` already checks whether the current
hour boundary has been finalized and explicitly requests hydration when it
has not. Its compact monitor polls every 60 seconds in batches of at most 40;
the polling itself is not the defect.

A controlled fixture holds the closed-hour boundary constant and models three
successive live-tail expiry cycles with an already-finalized proof. The current
code performs **three upstream fetches**. A temporary overlay adding
`policy.purpose != closedRead` to the `healTail` predicate performs **zero**.
The candidate also passes **273 existing race test/subtest results** in
`internal/infrastructure/candlecache` and `cmd/server`. The new candidate probe
passes separately. These are fixture results, not a measured production speedup.

**Recommended change:** keep closed-bar finalization with the closed-bar caller;
do not let a closed read implicitly demand a fresh forming candle. Preserve
explicit hydration on a new boundary, missing coverage and actual gaps. Keep
the compact poll and versioned enrichment updates: independently repaired CVD
sources can change a result without changing its closed 1h timestamp.

This has the highest likely benefit. As an illustration, 50 affected shed 1h
series renewed every two minutes spend about **500 weight/minute in base
requests alone**, versus about **17 weight/minute** for hourly finalization.
That scenario is not a measurement of how many current series take this path.
Hyperliquid documents a shared 1,200-weight/minute IP limit, a 20-weight base for
these info reads, and extra candle-response weight per 60 rows. The application's
local candle allowance is 800/minute.
[Official rate-limit contract](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/rate-limits-and-user-limits).

## 2. Queued repairs do not recheck satisfied work before dispatch

`repairWithContext` plans a range before waiting; `fetchRange` refreshes its
live end timestamp, but does not inspect whether another path has already
verified that requested range. Coalescing only covers calls sharing the repair
flight; an interactive passthrough or a concurrent depth warm can satisfy its
goal independently.

The probe blocks local repair admission, queues a repair, then merges an
authoritative response that covers the complete requested range and clears its
gap. Releasing admission still produces **one redundant upstream fetch**.

**Recommended change:** revalidate a typed repair requirement against current
proof after queue admission and before dispatch. If satisfied, return an
explicit reused/skipped result, refund the unused reservation exactly once,
and release every admission/HTTP slot. Preserve the actual verified boundary;
do not manufacture proof from arrival time or treat an empty response as a skip.
Check gap-generation ownership, coverage, required closed-bar finalization and
the consumer's freshness policy before deciding work is redundant.

## 3. Same-priority coalescing loses an earlier queued range request

In `store.go:1124`, an existing flight only folds `min(fromMs, flight.from)`
into replacement work when a visible request promotes lower-priority work.
An equally urgent caller with an earlier required start simply returns.

The probe queues a two-hour repair, records a newly discovered six-hour gap,
then submits that earlier range at the same priority. The eventual request
still starts **four hours too late** for the newly requested seam. The
generation guard correctly retains the unresolved gap, so this is extra work
and slower convergence rather than false verification. Another repair is needed.

**Recommended change:** accumulate desired range bounds on the existing flight
regardless of whether its priority changes. Replan queued work before charging
and dispatching it. If demand changes after dispatch, recheck proof on completion
and issue only the remaining necessary work. Range expansion must pay added
weight and respect chunk caps. Preserve cancellation and the existing bounded
priority fairness.

Fixes 2 and 3 should share one dispatch-planning checkpoint. Separate timers or
another queue would add ownership complexity. Standard
[`singleflight`](https://pkg.go.dev/golang.org/x/sync/singleflight) suppresses
duplicate calls; it does not merge changing range requirements or decide that
another path has already satisfied a queued operation.

## Runtime evidence and scope

The running operator is **PID 17937 on port 5001**. Health and readiness passed;
Hyperliquid was connected and Bybit reported 282/282 topics, none rejected.
The executable matches the accepted simplification release:
`aabb916f5a3f321b5446e74d2d9788db12fa34bd79ae8bfcc4d15dc854196fd3`.

Over approximately **290 seconds**, metrics advanced by 10 compact CVD scan
requests and 270 store-served CVD series reads. The local budget histogram
recorded 194 additional completed wait observations and approximately 4,194
aggregate waiting seconds. Wait observations are not upstream-request counts;
concurrent queued jobs accumulate overlapping wait time. These counters alone
cannot assign all traffic or latency to one source. No newly increased HTTP
error/rate-limit counter was observed in that interval.

All three expectations fail against the unchanged implementation in isolated
mock-upstream probes. Those are new characterization failures, not a claim that
the previously accepted regression suite failed. The closed-policy candidate
passes its new probe and affected existing suites, but remains a temporary
overlay. The other two changes remain design recommendations. No release was
rebuilt, deployed, restarted or subjected to a new full acceptance run here.

The implementation order should be the closed-read ownership correction first,
then the combined queued-flight requirement/revalidation change. Keep the
current freshness deadlines, request budgets, concurrency limits and alert
thresholds; fix the unnecessary demand before tuning capacity.

[Compact evidence and probe sources](CANDLE_REFRESH_AUDIT_2026-10-26.json).
Raw tests, candidate overlay, logs and metrics:
`/private/tmp/pez-refresh-investigation-20261026/`.
