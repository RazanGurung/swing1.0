# Chart delay repair — October 24, 2026

The five cases in [the delay audit](CHART_DELAY_AUDIT_2026-10-24.md) are repaired.
Verification keeps the existing two-minute live proof limit, gap ownership,
complete-history response, shared weight accounting, and permanent-feed cap.
This changes scheduling and reuse of resident history, not indicator formulas.

## Changes

1. **Urgency survives the production HTTP adapter.** Explicit visible CVD source
   repairs retain VisibleChart through the governor and weighted transport.
   Other recent verification uses Enrichment; broad warming and background range
   consumers keep Background. Tests exercise the real production fetcher instead
   of only injected fetch functions.
2. **Live repair targets advance at dispatch.** Covered suffix warms and repairs
   refresh their target after local admission. The HTTP body is prepared again
   after global weight admission; any increased range weight is reserved before
   sending, and the body is refreshed again after that wait. The final actual
   wire target becomes the verified boundary. Fixed historical reads retain
   their original range. Arrival time never substitutes for coverage evidence.
3. **Backoff releases the fetch slot and lane admission.** The store schedules
   each retry attempt separately, retaining bounded retry delays and per-attempt
   weight/cancellation handling. A normal retry yields to an urgent repair:
   NORMAL → URGENT → NORMAL. Standalone HTTP-fetcher consumers retain retry
   behavior without acquiring a store slot.
4. **Resident depth uses synchronous suffix validation.** The HTTP boundary
   overlaps the prior bucket and earliest unresolved gap, merges REST evidence
   under the generation captured before I/O, then returns the full requested
   resident history. Missing depth uses the existing full fetch. If a changed
   gap or unsafe merge prevents full serving, both slots are released before
   one bounded full-request fallback. A metadata-only freshness preflight
   avoids copying/enriching an expired resident chart before validation.
5. **Watchlist tail refresh has an independent serial worker.** It runs against
   the bounded admitted union and active chart timeframes while cold/deepen work
   blocks elsewhere. The pinned/watchlist subset is published without metadata
   I/O, preserving active-chart warm priority even when mover discovery blocks.
   Refresh still shares the normal budget and skips unready/fresh series; the
   timer is not a universal one-minute preparation guarantee.

Slow-attempt logs now show local budget wait, fetch-slot wait, fetch duration,
and target lag. Shared transport logs identify slow weight admission. Fetch
duration includes governor/weight wait and HTTP processing; it is not an
independent network RTT measurement.

## Regression and build verification

- Frontend: **1,945 tests across 199 files passed**; frontend source unchanged.
- Final complete backend race run: **1,078 test/subtest results**, **780 top-level
  tests**, **22 packages**, no failure or race report.
- Backend vet passed.
- New regressions cover all five audit mechanisms, explicit urgency scope,
  increased global reservation, unsent reservation refund, retry cancellation
  and accounting, previous-bucket overlap, gap-generation ownership, complete
  returned history, full-request fallback, and active priority during discovery.
- `make release` completed with Go 1.26.9 and the vendored dependencies.
  Server signature verifies; **84 gzip/Brotli variants** match their originals.
  Current asset graph has **42 assets**, with no obsolete bundles.

The first full race run exposed an existing test's real-clock refill assumption
(196.029 tokens versus an expected 196 ±0.01 under CPU contention). Its clock is
now fixed; accounting expectations remain intact. The final full race run above
passed after that correction and the coordinator ordering regression.

Binary SHA-256:
`f56b4960b7ba9be9e3304c4a8ad6c189331fcbbbce5b4f989d6d13e26ba042bf`.
Frontend entry: `/dist/main-AMWOWWKU.js`.

## Additional queue repair found during live testing

The initial rebuilt release passed all nine live/integrity gates, but its new
stage logs exposed visible GRAM source work spending **127.5–130.7 seconds in
local budget admission**. This was separate from HTTP time (123–136ms); dispatch
refresh correctly prevented stale proof, but did not eliminate queue delay.

Two additional interactions were repaired before final acceptance:

- Visible repairs now have a separate local admission lane. They bypass queued
  scanner/hydration verification while keeping the same tokens and serialized
  HTTP slot. Four-dispatch fairness bounds retain turns for ordinary verification
  and background work. A visible consumer can cancel/requeue an existing lower
  priority repair flight instead of inheriting its old queue position.
- The HTTP boundary now passes actual consumer intent to store reads. Prefetch
  and scanner requests no longer schedule covered CVD renewals as visible work
  merely because they use the chart serve function. This prevents speculative
  work from filling the visible queue.

Committed regressions reproduce queued hydration promotion, verify both fairness
bounds, and prevent prefetch renewal of covered shed-feed CVD sources. The final
full race/vet run and signed rebuild include these changes. The first smoke
report remains separate from the final acceptance report.

## Live acceptance

The final isolated `live` run passed **all nine required gates**, including
unchanged release/harness fingerprints. Acceptance used port 5002 and an
isolated browser profile, with a copied candle snapshot and no copied
credentials or bot state. Funded trading was not exercised.

| Check | Final result |
| --- | --- |
| Harness tests | 19 passed |
| Readiness and health | Passed |
| History and CVD | 14 checks; 360 exchange-matching closed candles |
| Recovery fault injection | 8 gates passed |
| Browser chart acceptance | 777 checks passed |
| Scanner foreground/background soak | 26 checks passed; 32/32 ready, none pending |
| Order book | 52 checks passed |
| Release/harness artifact integrity | Unchanged |

The final history gate passed **14 checks / 360 completed candles** against the
exchange. BTC/SILVER/SP500 had fully enriched current-week completed 4h CVD at
the first observation; ETH and HYPE converged after about **17 seconds**. The
five-market batch still competes for finite tokens. This is an acceptance sample
after startup preparation, not a replay of the exact earlier SILVER incident.
Recovery fault injection passed all eight gates.

The final separate GRAM 1h 190-day request exercised suffix revalidation while
chart acceptance ran. Its counter advanced from 15 to 16. The response contained
all **2,744 resident rows / 407,331 decoded bytes**, with no gap, in **339ms**;
the immediate store read returned the same rows/size in **16ms**. The 21 sampled
completed 1h CVD buckets (excluding the two most recent closes) were already
enriched. An earlier read against the first rebuilt release returned the same
resident depth in 141ms / 15ms and matched **22 additional completed GRAM
candles** independently against the exchange. These are observed timings, not
fixed guarantees or a controlled percentage comparison across network conditions.

The final live logs show queued repair targets landing within roughly HTTP-time
of dispatch rather than inheriting the queue wait. Background history and some
multi-market visible preparation can still wait tens of seconds under shared
budget pressure; a passing smoke does not imply all preparation is instant.

## Cleanup and activation

Removed **852,706,889 bytes** of disposable Go/Vitest caches and local-storage
scratch files. The 42-asset current import graph has no obsolete bundles to
remove. Dependencies, release assets, saved application data, source review
baselines, validation logs, and evidence remain. Isolated server/browser ports
were closed by the smoke runner.

The old operator PID 57781 had exited and its launcher PID file was absent
before activation; the reason was not established. No stop signal was sent to
that process by this work. After acceptance, the normal Mac launcher rebuilt
and started **PID 68063 on port 5001**. Its binary hash exactly matches the
accepted release; the loaded executable inode matches the current file.
`/healthz`, `/readyz`, and `/health` passed, with the market websocket connected
and Bybit ready (282 topics, none rejected). The normal launcher opened the
browser and admitted all 59 markets in the current startup universe.

A read-only port-5001 smoke returned 48 BTC 1h candles with no gap and fresh
proof in 1.3ms and 0.82ms. No trading mutations were used for that smoke.
The detached normal launcher retains the ordinary `.pez-server.pid` behavior;
its output is in
`/private/tmp/pez-delay-repair-20261024/activation-launcher.log`.

[Machine-readable evidence](CHART_DELAY_REPAIR_2026-10-24.json) retains final
outcomes, source/artifact fingerprints, latency observations, and limitations.
Raw command logs live in `/private/tmp/pez-delay-repair-20261024/`.

## Operator restart and running follow-up — 10:50 Vancouver

The operator restarted through the normal Mac launcher at about 09:57. The
supplied log shows a successful build, a 6.186-second snapshot restore,
**59/59 default chart markets ready**, and both feeds connected. The initial
depth-warming pass completed immediately; later tail/reference preparation
continued under the shared budget.

The read-only check at **17:50:06 UTC / 10:50:06 Vancouver** found **PID 69006**
still running after approximately **53 minutes**. It was the same process as
the earlier approximately nine-minute check. The on-disk binary hash still
matches the accepted release above. `/healthz`, `/readyz`, and `/health` all
returned HTTP 200; the API was healthy, the market websocket connected, and
Bybit reported **282/282 topics subscribed with zero rejected**. One browser
stream client was connected.

| Read-only candle sample | Response | Rows | Completed rows with CVD |
| --- | --- | --- | --- |
| BTC 4h, preceding two days | 125.9ms | 12 | 11/11 |
| NEAR 2h, preceding two days | 130.0ms | 24 | 23/23 |
| xyz:STRC 15m, preceding two days | 127.1ms | 185 | 185/185 |

All three returned HTTP 200, strictly increasing unique candle times, no
backend-reported unresolved gap, and verification approximately 126–130ms old
at receipt. The successful `tail_revalidated` counter stood at **50**, confirming
the repaired resident-suffix path is being used during ordinary operation.

The supplied startup/switch log still contains real preparation waits. For
example, NEAR's 30m visible source waited **34.797 seconds** in local budget
admission, then fetched in **133ms** and completed with a **133ms target lag**.
This supports the fresh-dispatch repair while retaining the remaining budget
limit. Large `targetLagMs` on fixed historical background 1m reads measure age
relative to their deliberately older query end, rather than live-tail staleness.

The operator reported that chart loading appeared fixed. These follow-up
samples support that observation; they are not continuous monitoring of the
whole uptime, an independent exchange-content comparison, or a new full test
run. No source changes, rebuild, restart, or trading mutations were performed
during either read-only follow-up check. Compact results are retained in the
machine-readable evidence's `runningFollowUp` field.

## Operating limits

Requests still share finite upstream weight and wait for existing attempts.
Network outages, sleeping hardware, retention/listing limits, and rate pressure
can delay preparation. This work does not promise instant cold loads, continuously
fresh history for every timeframe, or exhaustive historical exchange parity.
