# Chart runtime review — October 25, 2026

Port 5001 passed the sampled history and browser checks. One additional
viewport defect was reproduced and repaired: a full recovery snapshot could
move a manually positioned chart forward when it removed older head bars.

## Finding and repair

`syncSeries` restored the old logical indices after a full `setData`. It
translated those indices for prepended history, but not for head eviction.
When a capped snapshot dropped three bars, the inspected timestamps advanced
by three bars. The live-tick eviction path already handled this correctly.

Full snapshots now anchor to the retained previous tail when the previous head
is gone, translating the fractional logical range by the actual row-index
difference. This handles sparse data without assuming a fixed number of
buckets elapsed. Pending explicit viewport requests retain ownership; when no
anchor overlaps, there is no claim to preserve unavailable timestamps.

Two new unit cases cover one-bar and three-bar removal with sparse history.
The real-library fixture additionally checks visible timestamps, fractional
indices, and native/canonical row equality at DPR 1, 1.25, 1.5, 2 and 3.
Before the repair, all ten new viewport assertions failed: three removed 5m
bars moved the visible window by 15 minutes. After the repair, all **217**
fixture checks and all **22** series-controller tests passed.

Changed implementation: `web/src/chart/lightweight-chart-series.js`.
Regression coverage: its existing test suite and
`scripts/lib/chart-stability-fixture.mjs`.

## Port-5001 observations

The existing operator, PID **69006**, had approximately 24 hours of wall-clock
process lifetime. Its executable SHA-256 is unchanged from the accepted
October 24 release:
`f56b4960b7ba9be9e3304c4a8ad6c189331fcbbbce5b4f989d6d13e26ba042bf`.
Health and readiness passed, the market websocket was connected, and all
**282/282** Bybit liquidation topics were subscribed with none rejected.
Wall-clock process lifetime does not establish uninterrupted awake streaming.

The read-only history gate passed **14 checks**. **360** completed native
BTC/ETH/HYPE candles across 15m, 1h and 4h matched Hyperliquid in OHLCV and
trade count. All five sampled markets reached complete current-week closed
4h CVD enrichment. BTC, ETH and HYPE were already enriched. SILVER initially
had 40/40 fallback buckets and converged at the next approximately five-second
sample; SP500 converged at approximately ten seconds. These observations show
on-demand healing, not continuous background freshness for inactive markets.

An isolated browser checked GRAM 1h, BTC 15m, SILVER 4h, SP500 4h, BTC 1m,
BTC 1w, BTC 1M and BTC 1h, both before and after the frontend rebuild. The
pre-build selections settled in **272–1,131ms**; post-build observations were
**336–4,353ms**, with isolated-server preparation also running. These are
selection-to-ready samples with warmed history, not cold-load benchmarks or
controlled before/after performance measurements. The code change addresses
viewport correctness, not loading speed.

Both browser passes found ordered unique canonical rows, one chart instance,
zero rejected updates, no runtime exceptions and no failed HTTP responses.
In the pre-build final ten-second sample, native updates increased **14 → 93**
while `setData` remained **18**, row count remained **4,560**, and the visible
logical range remained **0–4,564**. The chart, RVWAP, CVD/oscillator and order
book were also inspected in a screenshot.

The operator process and its browser session were preserved. Test browsers
used separate profiles. No trading mutations were issued.

## Release and remaining verification

Frontend rebuilt to `/dist/main-72RBQ5KS.js`. The current import graph resolves
and all **84** gzip/Brotli variants match their originals. Previous raw assets
remain available for open tabs. Backend source and executable are unchanged;
refresh the page to load the repaired frontend.

The complete backend race run passed **1,078 test/subtest results**, including
**780 top-level tests across 22 packages**. Backend vet passed.

The final frontend suite passed **1,947 tests across 199 files**. The ordinary
chart smoke passed **578 checks**, including all visible intervals, zoom/pan,
overlays, manual navigation, rapid selection churn and the five-DPR fixture.
The foreground/background scanner soak passed **26 checks**, finishing with
**22/22** markets ready and none pending. Fault injection passed **8 recovery
gates**, including delayed history ownership, subscription failure and socket
replacement.

The final isolated acceptance completed with **all nine required gates
passed**, including unchanged release/harness fingerprints. Order-book
acceptance passed **52 checks**, with no runtime exceptions or failed HTTP
responses. The isolated server and browser listeners were closed after the
run; port 5001 remained on PID 69006 and passed final health/readiness.

An additional HYPE pass checked anchored CVD across eight intervals in both
directions and compared common completed levels. Its first run passed 791
checks but failed the no-runtime-errors gate on a dynamic import of the
optional `trading-service-FLUSCPKR.js` module. That module and its companion
imports recorded no response bytes/status in that browser; a direct probe
returned HTTP 200. The cause was not established. The instrumented repeat
passed **all 792 checks**, with no runtime exceptions or failed static loads.
Ordinary superseded candle fetches were canceled as expected. The first
failure is retained in `hype-chart.log`; it is not counted as a clean pass or
explained away as a confirmed harness defect. No speculative loader change
was made from this single observation.

Between the two port-5001 metric snapshots, the resident-suffix success counter
advanced by **10**. No HTTP 429/5xx or candle passthrough-error counter increased.
Lifetime counters already contained 17 chart 502 responses and one `/api/hl`
502 before this interval; their historical causes were not available in the
operator's terminal output. The statement above covers the sampled interval.

## Limits and evidence

This is a bounded runtime and source review, not a proof that every future
edge case is absent. Shared upstream budgets, exchange retention, hardware
sleep and transient network faults still bound preparation. Funded execution
and a new overnight soak were not exercised.

Raw evidence: `/private/tmp/pez-chart-review-20261025/`. This includes the
before/after viewport reproductions, real-library fixture output, complete
frontend/backend logs, operator browser/history snapshots, release checks and
isolated smoke reports. The earlier interrupted smoke preparations were not
acceptance runs; the final run uses the `accepted/` directory.
Compact outcomes and fingerprints are retained in
[the machine-readable evidence](CHART_RUNTIME_REVIEW_2026-10-25.json).

The subsequent [compression cleanup](COMPACT_CLEANUP_2026-10-25.md) stopped the
operator and removed those disposable raw reports. Compact evidence remains.
