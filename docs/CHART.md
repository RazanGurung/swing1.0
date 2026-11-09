# Chart Runtime

**October 28 candle history & speed repairs:** visible chart fetches bypass
background semaphore serialization (`s.fetchSem`), eliminating 8s stalls behind
slow builder perps. Token budget debt is floored at `-burst` with real-clock burst
borrowing, eliminating 63s lockups. Frontend loads 2,500-bar chunks and immediately
backfills complete history on the active chart via `ensureActiveChartFullHistory()`.
See [audit and implementation details](CANDLE_HISTORY_AUDIT_2026-10-28.md).

**October 27 dependency boundaries:** chart-label commands are supplied by
bootstrap through synchronous bindings; ticket intents have a narrow synchronous
surface. Read-only display helpers no longer pull execution/orchestration into
the chart import graph. Static ESM cycles are eliminated, while facade exports,
state ownership and dispatch timing remain. See
[final cleanup and verification](FINAL_CLEANUP_2026-10-27.md).

**October 27 simplification:** overlays share the existing timestamp utility;
synchronous Renko/ATR calculations reuse the pure worker helpers with their
public exports preserved. Calculation parity and full frontend regressions pass.
See [scope, rebuild and validation limits](SIMPLIFICATION_2026-10-27.md).

**October 26 refresh scheduling:** closed reads leave forming-tail renewal to
explicit consumers. Queued tail repairs share accumulated range demand and
recheck proof after local admission and the HTTP slot; independently satisfied
work refunds its reservation, while earlier demand is replanned at the correct
weight. See [implementation and release checks](CANDLE_REFRESH_REPAIR_2026-10-26.md).

Current Lightweight Charts adapter, switch/overlay lifecycle, and indicator
rendering contracts. Module ownership and candle-store rules stay in
[ARCHITECTURE.md](ARCHITECTURE.md). Operator checks live in
[LIVE_VALIDATION_RUNBOOK.md](LIVE_VALIDATION_RUNBOOK.md).

**Library:** `lightweight-charts` **5.2.1**, exact-pinned in `web/package.json`
and statically imported from `web/src/chart/lightweight-chart-core.js`.
Production never loads a runtime vendor script. The in-memory stub is
test-only and requires `__PEZ_LIGHTWEIGHT_CHARTS_TEST_STUB__`.

**Viewport ownership (October 26):** `chart-viewport.js` preserves both visible
timestamp anchors and their fractional logical offsets across full series
mutations. Main-series recovery/eviction, overlay fallback and deferred overlay
phases share this policy; the history loader no longer queues a second native
range based on prepend counts. Native chart-wide indices account for times
contributed by overlays. A lost edge follows a retained anchor; when no anchor
survives, the native fallback is retained. Explicit Fit, selection changes and
queued user ranges retain ownership. Deferred phases capture the current
viewport each frame so intervening user navigation is respected. Ordinary
latest-bar updates remain incremental. See
[implementation and release verification](CHART_SIMPLIFICATION_2026-10-26.md).

**Runtime review (October 25):** full recovery snapshots now preserve a manual
viewport when older head bars are removed, using a retained timestamp anchor
and actual row-index translation. The real-library fixture verifies visible
timestamps, fractional ranges and native rows across five display densities.
See [the running-server review](CHART_RUNTIME_REVIEW_2026-10-25.md) for findings,
release validation and bounded-observation limits. The rebuilt entry is
`/dist/main-72RBQ5KS.js`; older entry names below refer to their dated releases.

**Delay scheduling repair (October 24):** repair urgency now survives HTTP and
weighted transport admission. A current visible CVD source repair uses the
visible-chart lane and a separate local admission lane, other targeted
verification uses enrichment, and broad warming stays background. A visible
consumer can promote a queued lower-priority flight; prefetch reads retain
background CVD intent. Four-dispatch bounds protect ordinary verification and
background work. Store fetch retries release local admission and the
HTTP slot during backoff and pay for each attempt. Live suffix targets advance
after local and global queue waits, reserving any added global response weight
before dispatch; proof records the actual requested boundary, not receipt time.
When the entire requested chart depth is resident, the HTTP boundary verifies a
bounded suffix and assembles the full chart from memory. It overlaps the
preceding bucket and earliest gap, owns the pre-I/O gap generation, and falls
back to a full request if the merged store cannot safely serve the original
range. A metadata preflight avoids enriching a known-expired cache first.
One serial watchlist tail worker now progresses independently of cold/deepen
passes, retaining admitted-market and active-timeframe bounds. Tail work still
shares the normal budget, so the timer is not a universal latency guarantee.
See [implementation and acceptance](CHART_DELAY_REPAIR_2026-10-24.md).

**Continuity and source recovery follow-up (October 23):** a narrow REST suffix
cannot verify an older unfinished candle or skipped interval; the store retains
that boundary until a covering repair completes. Visible store reads also
schedule targeted repairs for covered but unhealthy CVD sources. Budget-lane
admission stays held through the HTTP attempt, preventing a backlog of normal
HTTP work ahead of recent verification. Backfill queue entries coalesce per
series and skip work already repaired elsewhere. Shared budget accounting,
serialized background HTTP, and bounded fairness remain. The new live
`chart-history` gate checks exchange content and source convergence alongside
browser acceptance. The signed rebuild passed the full frontend/backend race
suites, 14 history checks (360 exchange-matching closed candles), all eight
recovery gates, 777 chart checks, 26 scanner checks, and 52 book checks. Visible
consumers own priority renewal; broad warming does not refresh the shed-feed
universe through that lane. See [repairs and verification](CHART_EDGE_REPAIR_2026-10-23.md).

**Watchlist history follow-up (October 23):** background history coverage and
recent candle freshness are separate. A complete snapshot could leave HYPE 15m
with yesterday's tail because depth-only warming skipped it. The coordinator
now refreshes admitted watchlist charts at clients' active timeframes, before
bulk deepening, using the shared background budget and suffix fetches. It skips
fresh tails and pauses speculative refresh during upstream disconnection.
The 64 permanent-feed cap stays in place; arbitrary timeframe switches can
still need REST while preparation catches up. Startup readiness covers default
4h display history and its CVD sources, rather than all timeframes' fresh tails.
Sparse/closed markets reuse recent backend coverage evidence even when their
last actual trade is old, and avoid redundant inline history walks. Blank charts
retry transient transport/HTTP 500 failures as well as startup/throttle errors;
superseded selections and rejected requests do not start those retries.
Hover preparation now converts coin/timeframe arguments into the candle
service's options object, preserving its background flag instead of reloading
the active chart. Cached revisits paint immediately, then schedule eligible
missing-CVD upgrades without restarting the cold-source grace period.
See [findings and validation](CHART_WATCHLIST_FOLLOWUP_2026-10-23.md).
The rebuilt follow-up passed **1,945 frontend tests**, the complete backend
race/vet checks, **777 expanded live chart checks**, and **8 recovery gates**.
The current frontend entry is `/dist/main-AMWOWWKU.js`.

**Latest rendering UX audit (October 23):** coin selection, timeframe selection,
fetching, and prefetching now share `getCachedChartCandles` eligibility. Stale or
partial caches remain merge bases while complete, fresh caches paint immediately.
Live ticks arriving before a cold chart's initial history are staged in cache,
then reconciled at REST commit; quotes and the ticket continue updating.
Weekly/monthly tabs now participate in adjacent prefetch. Builder metadata runs
alongside candle loading and cannot overwrite a newer live quote. Render callbacks
from before a flush/watchdog recovery cannot consume a newer render request.
Fresh validation passed 1,935 frontend tests after dead-code cleanup, the full backend race suite,
563 live chart checks across all visible intervals and five DPRs, and eight
live recovery gates. Server/frontend artifacts remained unchanged during validation.
See [audit and current validation](CHART_RENDERING_UX_AUDIT_2026-10-23.md).

**History loading contract:** `fetchCandles` attempts the reachable required
lookback inline before `applyCandles`. This avoids routine partial-history
expansion; it is not a promise of one render or a fixed latency. Short listings,
retention limits, and failed history requests can yield less data. Authoritative
repair can change historical candles later. Indicators deliberately finish in
subsequent frames after candles paint.
The infinite history loader passes `{ continueFill: false }` on viewport scroll,
fetching older historical chunks on-demand as the user pans rather than triggering
a continuous background auto-fill loop.

**Latest integrity repairs (October 23):** canonical head eviction works when
projection opens the next bucket first. Active display candles retain backend
proof separately from rows; receipt, verification, and quote freshness are
distinct. Recovery sends its actual gap boundary and requires covering evidence,
including sparse empty ranges. Capped responses identify unavailable older
coverage. Every noncontiguous bucket is verified, including one missing minute.
Forming candles retain their exchange open; before exchange data arrives the
first quote is an estimate. Quote-driven close/extrema stay display-only.
Authoritative refreshes retain default overview fitting while respecting manual
navigation. Zoom invariance is tested against stable authoritative inputs.

The preceding repair release passed **1,919 frontend tests**, the full fresh Go race
suite (**1,049 test/subtest results, 22 packages**), vet,
**8 recovery gates**, **563 chart checks** across five DPRs,
**26 scanner checks**, and **52 order-book checks.** The
signed rebuilt release remained unchanged throughout validation. See
[final repair results](CHART_REPAIR_2026-10-23.md) and
[the original audit](LIGHTWEIGHT_CHARTS_AUDIT_2026-10-23.md).

**Latest chart loading repairs (October 23):** single-pass full chart loading implemented.
Interactive requests load full lookback history before initial paint, eliminating the two-phase
"paint partial then update history" jump. Fixed 1m chart data delivery and delayed last-chunk
tail loading: backend `ServeChartInfoRequest` now requires `liveEdgeOK` so stale snapshot
restorations (e.g. 4-day-old series) decline live-edge queries and passthrough directly to
Hyperliquid for a current snapshot. Store responses
with 0 candles or stale live tails (>2m) decline serving. In `chart-render.js`, background infinite
scroll preloading is suppressed during initial overview/auto-fit so the live edge displays
immediately without follow-up history shifts.

**Historical performance repair (October 20):** interactive chart loading latency
reduced from 2s–7s to 2ms–5ms. In-memory store serves resident history immediately
via `ServeChartInfoRequest` (<5ms) while `scheduleTailRepair` heals unverified or
shed-feed live tails asynchronously in the background. On the frontend, `applyCandles`
optimistically paints resident browser cache on coin/timeframe switch, eliminating
loading freezes while tail revalidation runs concurrently. Rate-limiter starvation
completely eliminated across all timeframes. All 194 frontend test suites (1,893
tests) and Go test suites pass.

**Previous stability repair (October 15):** exact indicator samples bypass candle
conflation; responsive resizing refreshes candle aggregation through the public
API without changing the viewport or reloading data. RVWAP/AVWAP centers and
bands, CVD/oscillator series and week-path quantiles retain their true points.
Stale resize callbacks are ignored and failed repaint restores automatic sizing.
All 1,876 frontend tests and 528 live chart checks pass, including 165 rendering
assertions across five DPRs. See [repair and evidence](CHART_STABILITY_REVIEW_2026-10-15.md).

**Previous visual change (October 10):** lower-timeframe RVWAP continuation rays,
offscreen center labels and visible-ray autoscale pass 1,752 frontend tests,
63 focused checks, signed rebuild, compression verification and **363 isolated
live chart checks**. The tightly zoomed 5m browser view confirms dashed rays
and center labels when the source endpoints are offscreen; 1h rays and native
4h rendering also pass. See [implementation and evidence](RVWAP_CONTINUATION_2026-10-10.md).

**Latest verification (October 5):** 1,637 frontend tests, all eight live recovery
gates, 341 chart checks and the production build pass after recovery fixes.
Updated permissions resolved the initial listener/DNS block. See
[recovery verification](RECOVERY_REPAIR_2026-10-05.md).

**Previous verification (October 3):** 1,603 frontend tests and 341 live chart checks pass; the current [verification record](FINAL_VERIFICATION_2026-10-03.md) tracks the full live gates. The earlier [architecture audit](ARCHITECTURE_AUDIT_2026-10-03.md) records the preceding repair stage. The price-projection chart requests `currentMonthOnly`, keeping complete analogue/calibration history while skipping invisible output months. Its measured model speedup is 5.19× with identical current-month output; the final UI performance gate is tracked separately. Worker teardown now cancels pending jobs/timers, releases blob resources, and prevents stale fallbacks. Earlier isolated release evidence remains in [September repair validation](ARCHITECTURE_REPAIR_VALIDATION_2026-09-28.md). Default landing timeframe is **4h**, shared by the frontend history requirements and backend chart requirements. Readiness for the default startup chart does not imply complete deep history or scanner hydration.

The production missing-bar workaround guards internal style lookups, mark rendering, binary-search bounds, and coordinate comparators. General null assertions remain intact; `web/lightweight-charts-build.mjs` verifies the exact 5.2.1 input hash and each replacement target. `getChartDebugState()` exposes rejection reasons (`missingSeries`, `invalidInput`, `ownerTransition`, `ordering`, `fallbackFailure`) so ownership guards are distinguishable from malformed data or failed recovery. Worker CSP permits self/blob workers. The October 3 live-smoke repairs move the price occupancy map and two-week projection model calculations into the indicator worker; stale results are discarded after a source, chart, or visibility change. Other active overlay/profile calculations retain their existing execution paths. Fills rendering reuses a date formatter instead of constructing one for every row.

The build bundles the worker entry and embeds its complete body in the hashed
frontend. Source-only consumers keep synchronous fallbacks. The old serialized
helper declarations also retain their emitted names: handwritten aliases failed
after production minification. Regression checks compare all five bundled job
types with their source helpers. See [final verification](FINAL_VERIFICATION_2026-10-03.md)
for the current live results.

Time-axis ticks use the supported `tickMarkFormatter` callback with a bounded
Intl formatter cache. Labels match the pinned library across locales, date
input shapes and timezone/DST changes. Rolling VWAP sums evict with a cursor,
release expired objects immediately and retain the previous summation order.
These changes preserve numerical outputs; live performance acceptance remains
separate from parity tests.

Adjacent-timeframe prefetches share the active selection’s abort signal through
idle callbacks, admission waits, transport and history extension. A superseded
selection cannot continue speculative work or commit a late aborted response.
A later visit creates fresh ownership and still warms its neighbors. Scanner
hydration retains its independent ownership.

The resize smoke distinguishes fractional logical bounds from visible candle
time endpoints. Installed Lightweight Charts 5.2.1 floors/ceils the former; an
epsilon change across an integer may include one adjacent timestamp without
moving the viewport. The harness accepts only that case with unchanged history;
real pan, zoom or unexplained endpoint movement still fails.

Backend warm recovery preserves coverage-ready restored history and verifies
its uncertain suffix, instead of re-fetching the full lookback under the same
flight needed by scanner source renewal. Missing coverage or unknown proof still
requires full fetching. Existing freshness/verification eligibility rules remain.
Broad startup/display warming uses normal budget admission even for short
suffixes, leaving the bounded priority lane available for targeted scanner
verification and recent gap repairs. Both lanes pay the same shared tokens.
Startup readiness checks coverage and gaps without renewing every restored
tail. Visible reads and scanner hydrate probes request tail verification as
needed; they never treat old REST proof as fresh.
Sufficient scanner history can renew its tail proof while a deeper retention
warm is queued. One coalesced verification may accompany that warm, sharing
the token budget and serialized HTTP lane.

History commit ownership includes live data freshness: initial snapshot and
background history extension merge the current cache/canonical series at commit
time. Bars added or updated during the request, at or after its starting bucket,
are retained unless snapshot trade/volume counters prove newer data. Older
completed bars still accept authoritative repairs. Regression tests cover a
new live bucket, same-bucket OHLCV/trade count/CVD, a genuinely newer response,
and delayed background extension. Upstream down/up now forces the active
history repair even when the display bucket has not changed.

Startup begins an owned chart session before dispatching the initial REST snapshot. A live candle cannot complete that pending snapshot; the matching request token owns the loading-to-ready transition. This also makes initial readiness diagnostics agree with the visible chart.

Closed CVD enrichment requires full REST range coverage. A nullable delta means coverage is insufficient; chart and stream follow the same rule. External ETF proxy liquidation prices cannot create index clusters. Existing overlay algorithms and scanner weights are unchanged.

---

## v5 invariants (do not regress)

These match the official v5 skill and the pinned 5.2.1 typings.

| Rule | PEZ contract |
|------|----------------|
| `chart.addSeries(ImportedType, options, paneIndex)` | No v4 `addLineSeries` / `addCandlestickSeries` |
| `series.setMarkers` | Unused. CVD resets are a data series, not markers |
| `setData` vs `update` | Canonical snapshots use `setData`. Ordered live-tail uses `update` |
| Time is UTC **seconds** | `>= 100_000_000_000` is milliseconds → divide by 1000. One threshold everywhere (chart adapters, CVD family, RVWAP source) |
| Whitespace | `{ time }` only. Never `value: null` |
| No `timeScale.timezone`; no chart `watermark` | Theme options only |
| Primitives | `IPrimitivePaneRenderer` + `useBitmapCoordinateSpace`. `zOrder` is a **method**. `positionsLine` / `positionsBox` are **not** in 5.2.1 — do not invent them |
| One `createChart` | Page lifetime. Coin/TF changes recreate the main series, not the chart |
| Chart accessibility | The library pane-layout table is presentational; the adapter uses public `chart.chartElement()` to set its role |
| Logical range | Capture `getVisibleLogicalRange` before canonical `setData`; restore after. History prepend shifts the **fractional** range by `addedCount` |
| Indicator rendering | Exact RVWAP/AVWAP, CVD/oscillator and week-path series use `conflationThresholdFactor: 0`; candles retain conflation. Browser smoke measures rendered time/price anchors, not only stored values |
| Overlay scales | CVD / oscillator use custom ids `cvd` / `cvdOsc`. The CVD distance oscillator operates as a price-distance-from-CVD-baseline inefficiency detector with PineScript-aligned scaling (`cvd_scale = 0.25`), rolling peak amplitude denominator (`ta.highest(math.abs(raw_dist), dist_lookback)` where `dist_lookback = max(ratio_len, 50 bars)`), configurable lookback (3D/10D/20D/30D/90D, default 30D), reference bounds at `±1` and `0` baseline, and pane stretch factor set to 50% of the weekly CVD pane (`0.3333` vs `0.6667`). Manual AVWAP and RVWAP share candle `right` (no `autoscaleInfoProvider`). Session VWAP, NY breakout boxes, volume profile (visible range default, quarterly, monthly) with LVN zones, liquidation clusters, whale markers, and candle overlays (Heikin Ashi & Renko canvas primitives) render on the candle chart without expanding its autoscale. Occupancy map is a primitive (no autoscale). 2-week-path fans return `null` from `autoscaleInfoProvider` so wide bands cannot squash candles |
| Crosshair recovery | Never clear crosshair on normal ticks or mutations so cursor lines and price/time labels persist when the mouse stops. `web/lightweight-charts-build.mjs` supplies `lightweightChartsNullSafetyPlugin` to guard `barStyleFnMap` against null bar references during conflation/churn. If `update()` or `setData()` ever throws (e.g. hover races with churn), `mutateOverlaySeries` catches the error, calls `clearCrosshairPosition()`, and rebuilds/retries with `setData` and restores the range |
| `series.data()` | Production pointer-move helpers must not call it (5.2 maps the whole series) |
| Historical `update(..., true)` | Never. 5.2 rejects it with conflation enabled |
| `createChart` on 0×0 | Do not. Retry only when the container layout changes |
| `IChartApi.resize()` | No-ops while `autoSize` is on. Ordinary geometry changes use the library's observer; the app observer refreshes the existing conflation smoothing option and notifies overlays. Resume recovery retains autoSize off → `resize(w,h,true)` → on |
| Container resize auto-fit | `onChartResize` in `lightweight-chart-core.js` notifies subscribers on container dimension shifts. `lightweight-chart.js` hooks `refitOverviewIfUserHasNotPanned()` on resize so hiding/showing News, Trade, or Scan expands or contracts the overview range to fill the new container space without leaving voids |
`positionsLine` / `positionsBox` stay out until a library bump actually exports
them. Primitive snap is `media × pixelRatio` inside `useBitmapCoordinateSpace`.

---

## Switch and overlay lifecycle

Coin and timeframe switches must paint candles first, then overlays, then
(on a requested complete-history overview) re-fit.

1. **RVWAP 4h source starts with the switch.** `switchCoin` and
   `prefetchAdjacentTimeframes` call `scheduleActiveRvwapHydration(coin)` as
   soon as the destination pair is current. Display-candle neighbours stay
   idle work. The dedicated source is 4h / 600 days (`rvwap-source-service.js`);
   display candles never feed the RVWAP math.
2. **Candle `setData` is the first paint.** Overlay rebuilds (RVWAP, manual
   AVWAP, session VWAP, NY breakout boxes, visible/quarterly/monthly volume profile with LVN zones,
   liquidation clusters, whale markers, projections, CVD, oscillator) are
   `scheduleDeferredIndicatorSync` frame-sliced whenever
   `indicatorCandles.length > 0` and the LC test stub is **off**. Unit tests
   keep the stub inline so jsdom does not need to drain rAF. One test unsets
   the stub to cover the production deferral path.
3. **Overview always re-fits after overlay phases** on a pair/TF reset.
   Overlay attach can add logical indexes. Treating that shift as a user pan
   left 4h/8h/1d/1M zoomed incorrectly.
4. **Fresh complete cache is a no-op.** UI cache adoption and the service use
   `getCachedChartCandles`, including backend proof when available. If
   `AppState.market.candles` already **is** that eligible cache array,
   `fetchCandles` skips `applyCandles` (no `candleSnapshotRevision`
   bump). Live ticks `update()` / `updateLast` via `mutateOverlaySeries` and
   do not reschedule overlay `setData` unless that live `update()` fails.
   Unchanged 4h RVWAP source skips the live overlay write.
5. **RVWAP phase order.** RVWAP is the first deferred overlay. Multi-preset
   `setCandles` still frame-slices only when
   `enabledLookbacks.length > 1 && source.length >= 2_000`.

jsdom does not drain `requestAnimationFrame`. Do not remove the test stub
gate to “make tests look like production”; cover deferral with the one
explicit unset-stub test instead.

---

## NY session breakout boxes

`web/src/chart/ny-session-breakout.js` extracts the breakout-box portion of
the supplied Pine indicator. The opt-in **NY breakout boxes** control is under
Chart indicators → Other overlays. It tracks the high and low of Monday–Friday
09:30–16:00 in `America/New_York`, including daylight-saving changes. After
the session ends, a red box starts on the first bar whose high exceeds that
session high; an aqua box starts on the first bar whose low breaks its low.
Each side retains one box until the next NY session, expanding its price edge
on later breaks and following the off-session bars horizontally, as in Pine.

The overlay uses the displayed chart candles, including the live bar. Its
range therefore has the same chart-timeframe resolution limit as the supplied
Pine logic; candle intervals that do not align with 09:30 or 16:00 can include
price action across a session boundary. The colors are independent entries
in Settings → Colors (**NY Breakout Above** and **NY Breakout Below**), retained
by saved palette templates. The fill and border use the source's 85% and 70%
transparency. The chart primitive is attached to the candle series and adds
no logical time points or price autoscale range.

The October 2 screenshot comparison showed corresponding large red boxes at
nearly the same vertical extents: 327–507 vs 329–510 pixels on the first major
breakout, and 155–278 vs 154–273 on a later breakout. The chart sizes and
price scales differ, so these screenshots establish visual agreement rather
than exact candle-by-candle parity. Unit coverage checks NY daylight saving,
weekdays, both breakout sides, live drawing, palette updates, and detach.

---

## RVWAP visible extent (intentional clip)

RVWAP **values** are a fixed rolling window on the 4h/600-day source. Zoom
does not recompute them.

`projectRowsToDisplayAxis` (`vwap-bands.js`) **clips** plotted rows to
timestamps that already exist on the loaded display series (low TFs) or to
coarse buckets (`8h`/`1d`/`1w`/`1M`). **Omitted** `displayCandles` still
means “use the source axis.” An **explicit empty** display array returns
no rows — dumping 600d of 4h times onto a sparse `1M` series inserts extra
logical indexes and breaks Fit/overview. On 1m/5m/15m/1h the loaded display
depth is far shorter than 600 days (Hyperliquid 5000-bar cap: 1m ≈ 3.5d,
5m ≈ 17d, 15m ≈ 52d). Left-edge scrollback prepends more display bars, so
more 4h rows become eligible and the line’s visible left end **steps
backward**.

That clip is required. Plotting the full 4h span on a 5m chart would insert
extra times that are not on the candle series. Lightweight Charts then
treats those times as extra **logical indexes**, which breaks history-prepend
`addedCount` range shifts.

**Do not implement “full-span RVWAP on low TFs.”** If the visible left end
matters on a given timeframe, load more display history (scrollback) or use
a coarse TF. Matching source depth to display depth would only shorten the
backtest; it is not a substitute.

### Lower-timeframe confirmed-value extensions (October 10)

On `1m`/`3m`/`5m`/`15m`/`30m`/`1h`/`2h`, dashed horizontal rays extend the latest
confirmed centerline and enabled band boundaries to the right price scale.
The computed source value remains at its original closed 4h candle's opening
timestamp. For example, at 15:55 UTC the 08:00–12:00 source value is still
plotted at 08:00; its dashed continuation makes that held level visible beside
the current candle. No additional band fill is drawn in the continuation.

`vwap-bands.js` caches the latest calculated source row before display clipping.
The existing candle-attached primitive draws the rays without adding data rows
or logical indexes. Native candle paints and pan/zoom/resize update their
geometry; an unchanged source still skips indicator ingestion and series writes.
The primitive adds enabled continuation values to candle autoscale only when
the visible range reaches their source timestamp. Older historical windows do
not show or scale to the latest rays. Center labels use candle coordinates so
they survive a viewport entirely beyond the final RVWAP point; historical
inspection uses the historical series value. Native labels remain on 4h and
coarser charts. Empty display axes, warmup and teardown cannot inject rays.

This adapts TradingView's [Partial Price Line example](https://tradingview.github.io/lightweight-charts/plugin-examples/plugins/partial-price-line/example/)
and [5.2.1 Trend Line autoscale example](https://github.com/tradingview/lightweight-charts/blob/v5.2.1/plugin-examples/src/plugins/trend-line/trend-line.ts)
using the installed 5.2.1 public API, without an added toolkit dependency.
See [implementation and verification](RVWAP_CONTINUATION_2026-10-10.md).

---

## Drawings and future whitespace

Placement (`pxToPoint`) and reverse mapping (`logicalIndexForTime`) share
`barInterval()`: selected-timeframe seconds, last-two-bar gap **only** for
calendar `1M`. A sparse last candle must not stretch future drawings on
render, hit-test, or drag. Production `getBarTimes` uses canonical last/prev
times, not `series.data()`.

---

## History windows

The persistent candle cache is also bounded: hourly pruning trims each series
to its registered lookback plus seven days of slack and at most 6,000 candles;
snapshot saves independently enforce the same count cap. Seven-day idle eviction
removes unused series. This is a rolling history policy, not a fixed total byte
budget. See [the running-release retention review](RUNNING_RELEASE_FOLLOWUP_2026-10-27.md)
for saved-cache counts and measured startup/read timings.

Display lookbacks (`chartrequirements` and
`web/src/chart/chart-history-requirements.js`) are the 190-day
indicator-stable window for `15m`/`30m`/`1h`/`2h`/`4h`/`8h`/`1d` (90d
viewport + 90d CVD oscillator + volume profile with 70% Value Area contrast shading & 3 tiered POCs), then
`ReachableLookbackMs` clamps to Hyperliquid’s 5000-candle retention.

| TF | Reachable depth (cap) |
|----|------------------------|
| 1m | ~3.5d |
| 5m | ~17d |
| 15m | ~52d |
| 30m | ~104d |
| 1h+ (declared 190d) | min(190d, 5000 bars) |

In-memory prepend cap is 40,000 bars. A live append that evicts the oldest
bar rebuilds via `setData` and shifts the window by the dropped count.

CVD enrichment is backend-owned and gated by `CvdEnabled`: **1m / 1w / 1M
never receive composite `cvdDelta`**. Nil means fall back to per-bar
directional delta, never serve `0`. Cross-TF identity holds only for
enriched buckets. Harness: `scripts/cvd_validation/`.

---

## Historical Whale Markers

The historical kernel parses baseline OHLCV/trade-count inputs once and limits
cluster comparisons to neighboring candidates. Marker outputs remain exact:
32 regression tests and 73 before/after comparisons passed, including numeric
strings, fallback aliases and 5,000 candles. The offline kernel fixture measured
8.15× faster; browser acceptance is recorded separately in
[final verification](FINAL_VERIFICATION_2026-10-03.md).

The **Whale Markers** indicator (`whale-markers.js`) visualizes graded
volume and price-action signals inferred from candles. These circles are
historical candle signals, not identified individual trade executions:

- **Historical Data Stream:** Evaluated strictly across completed historical
  candles (`indicatorCandles` via `selectClosedCandles`), strictly omitting
  the live/forming bar. Only when a bar completes and enters history does it
  become eligible.
- **Price & Time Coordinates:** Plotted at `time = candle.t` (in seconds) and
  typical price `price = (h + l + c) / 3` (HLC3), falling back to `c`.
- **Pure Ticker-Relative Liquidity & Volume:** No hardcoded arbitrary USD dollar floors.
  Statistical volume qualification ($Z_V$, RVOL) and circle sizing are evaluated 100%
  relative to each specific ticker's own liquidity distribution and rolling 60-bar
  historical baseline (~10 days on 4H). High-cap assets (e.g. BTC, ETH) and lower-cap
  altcoins receive identical, proportional footprint fidelity without starving altcoins
  or flooding high-cap charts.
- **Chart Selectivity:** The visible overlay requires at least 3.0x relative volume
  against that ticker's rolling 60-bar baseline. The pure marker model accepts an
  optional `minRvol` filter and defaults it to zero; the chart overlay sets it to
  `3.0`. All three circle grades, size ranges, and side colors remain in use.
  The floor is applied before cluster selection. On the saved 83-market 4H
  snapshot, it reduced candidates from 11,896 to 7,382 (about 38%).
- **Statistical & Order Concentration Filtering:** Evaluated against a rolling 60-bar baseline:
  - **Volume Z-Score:** $Z_V = (\text{notional} - \overline{\text{notional}}_{60}) / \sigma_{\text{notional}}$.
  - **Relative Volume:** $\text{RVOL} = \text{notional} / \overline{\text{notional}}_{60}$.
  - **Average Trade Notional (ATN) Surge:** $\text{ATN} = \text{notional} / n$. Trade concentration ratio $\text{TSR} = \text{ATN} / \overline{\text{ATN}}_{60}$ highlights unusually large average trades; candle aggregates do not identify individual traders.
  - **Tape Speed:** Trade count ratio $\text{tapeSpeedRatio} = n / \overline{n}_{60}$.
- **Structural Level Confluence:** Evaluated over a 15-bar swing window:
  - **Liquidity Sweeps / SFP:** Piercing beyond 15-bar swing extremes and closing back inside ($h > \text{priorHigh} \land c < \text{priorHigh}$ or $l < \text{priorLow} \land c > \text{priorLow}$).
  - **Absorption Climax Wicks:** Heavy upper/lower rejection wicks ($\ge 35\%$ of bar range) at range extremes.
  - **Effort vs. Result:** High volume with narrow price spread compression ($\text{barRange} \le 0.75\times \text{avgRange}$) indicating passive limit absorption.
  - **Volatility Breakouts:** Range expansion breaking 15-bar consolidation extremes ($\text{barRange} \ge 1.4\times \text{avgRange}$).
- **3-Tier Graded Classification Hierarchy (`WHALE_GRADES`):**
  - **Grade 1 (Active Institutional Whale):** Structural action with solid relative volume ($Z_V \ge 2.0\sigma \land \text{RVOL} \ge 1.8\times$, or $\text{RVOL} \ge 2.2\times$, or tape acceleration $\text{tapeSpeedRatio} \ge 2.0 \land \text{RVOL} \ge 1.8\times$, or block trade density $\text{TSR} \ge 1.4\times \land \text{RVOL} \ge 1.8\times$), or pure volume surge ($Z_V \ge 2.5\sigma \land \text{RVOL} \ge 2.4\times$). Renders as an elegant clean ring ($r \approx 3.5\text{px} \dots 4.3\text{px}$, $\alpha = 0.16$, thin 1.0px stroke, strictly NO text badge, NO dashed halo). Sizing scales with $\text{RVOL}$.
  - **Grade 2 (Major Whale):** $Z_V \ge 2.8\sigma$ and $\text{RVOL} \ge 2.8\times$ with structure, or heavy volume blowout ($Z_V \ge 3.2\sigma \land \text{RVOL} \ge 3.0\times$). Renders with a solid inner core + outer concentric ring ($r \approx 5.5\text{px} \dots 6.8\text{px}$, $\alpha = 0.22$, 1.2px stroke, strictly NO text badge, NO dashed halo). Sizing scales with $\text{RVOL}$.
  - **Grade 3 (Apex / Mega Climax Whale):** Ultra-rare institutional volume blowout ($Z_V \ge 4.2\sigma \land \text{RVOL} \ge 4.0\times$) or significant surge ($Z_V \ge 3.6\sigma \land \text{RVOL} \ge 3.4\times$) with structural sweep, absorption, or breakout. Renders with an outer dashed radiant accent halo + solid core ($r \approx 8.5\text{px} \dots 10.5\text{px}$, strictly NO text badge to maintain 100% price action and wick visibility). Sizing scales with $\text{RVOL}$.
- **Contextual Order Flow Polarity (Passive Limit Absorption vs. Distribution):**
  - **Capitulation Lows / SFP Springs:** Lower wick rejection ($\ge 35\%$ of candle range) or SFP swing-low spring ($l < \text{priorLow} \land c > \text{priorLow}$) is classified as **Bullish Cyan (`isBuy = true`)**, accurately capturing institutional passive limit absorption even when retail taker delta is heavily negative ($\text{cvdDelta} < 0$).
  - **Blow-Off Tops / SFP Upthrusts:** Upper wick rejection ($\ge 35\%$ of candle range) or SFP swing-high sweep ($h > \text{priorHigh} \land c < \text{priorHigh}$) is classified as **Bearish Red (`isBuy = false`)**, accurately capturing institutional passive limit distribution even when retail taker delta is heavily positive ($\text{cvdDelta} > 0$).
  - **Delta Divergence Fallback:** Directional delta divergence applies when supported by candle wicks ($\text{cvdDelta} > 0 \land c < o \implies \text{Sell}$, $\text{cvdDelta} < 0 \land c > o \implies \text{Buy}$).
- **Dominant Climax Pinpointing & Cascade Collapse:**
  - Multi-bar liquidation or momentum cascades collapse to the single dominant climax bar within a $\pm 3$-bar window (`DEFAULT_CLUSTER_RADIUS = 3`, `DEFAULT_MIN_BAR_DISTANCE = 2`) ranked by composite `peakScore` (tier grade, volume Z-score, RVOL, and structural interaction).
  - Eliminates "bead necklace" clutter on trends while allowing distinct swings and structural rotations to print.
  - On higher display timeframes, multiple 4H signals projected into one candle collapse to its highest-scoring footprint. At any zoom level, overlapping visible rings are suppressed in screen space, keeping the stronger signal.
- **Independent Python Reference Model & Validation Suite:**
  - Complete Python reference implementation in `scripts/whale_validation/whale_model.py` and unit tests in `scripts/whale_validation/test_whale_markers.py`.
  - Continuous cross-language validation asserting 100% parity against the live JavaScript engine (`whale-markers.js`) over real 4H candle snapshots.
- **4H Continuous Anchor Hydration:** `hasEnabledRvwap()` in `rvwap-source-service.js` maintains continuous 4H candle hydration whenever `whaleMarkersVisible === true`, guaranteeing multi-timeframe stability across lower display timeframes even if RVWAP line overlays are toggled off.
- **Clean UI & Background z-Order:**
  - Simple checkbox toggle (`#whaleMarkersCheck`) inside the `IND` popover without threshold dropdowns.
  - Series primitive `zOrder: () => 'bottom'` guarantees candlesticks, wicks, and bodies render cleanly in front of whale markers without obstruction.
  - Translucent fill and crisp stroke maintain full visibility of price action.
- **Multi-Timeframe Coordinate Alignment & Enclosing Macro Projection:**
  - **Lower Timeframes (e.g. 4H anchor -> 15m, 1h):** Refines (time, price) coordinates via binary search to the single highest-volume climax bar within the 4-hour window, preserving the 4H macro institutional notional, grade, and signals.
  - **Higher Macro Timeframes (e.g. 4H anchor -> 8h, 12h, 1d, 1w, 1M):** Deterministically projects 4H signals onto their enclosing macro candles (`findEnclosingCandle`: $t_{\text{candle}} \le t_{\text{signal}} < t_{\text{candle}} + \Delta t_{\text{macro}}$), selecting the highest-scoring signal per display candle and preserving its original HLC3 price and grade.
  - **Exact TimeScale Coordinate Resolution:** Renderer draws at exact bar indices (`timeScale.timeToIndex(timeSec, false)`), completely eliminating false clamping to index 0 on historical range ends or across exchange maintenance gaps.
- **Zero Autoscale Distortion:** Custom series primitive renderer in bitmap space (`useBitmapCoordinateSpace`) returning `null` from `autoscaleInfo()`. Includes viewport logical range culling (`ts.getVisibleLogicalRange()`).

---

## Candle Overlays (Heikin Ashi & Renko)

The Candle Overlay system renders alternative candle representations directly atop or in place of native candlesticks on the main chart pane.

- **Architecture:** Implemented in `web/src/chart/candle-overlay.js` (`createCandleOverlay`) as a custom Lightweight Charts v5.2.1 series primitive attached to the main candlestick series (`series.attachPrimitive`).
- **Bitmap Coordinate Space:** Renders in canvas bitmap space via `useBitmapCoordinateSpace`, applying DPR scaling and snapping coordinates to physical pixels for crisp wicks, brick borders, and projection dashes without sub-pixel blur.
- **Autoscale Neutrality:** Returns `null` from `autoscaleInfo()`, ensuring vertical price scale autoscale calculation remains anchored to native series prices without scaling distortion.
- **Z-Ordering:** Declares `zOrder() { return 'top'; }` to render crisply above series bodies while respecting drawing tool interactions.
- **Overlay Modes:**
  - `off`: Detaches the primitive, restoring standard native candle rendering.
  - `heikin-ashi`: Canonical smoothing formula ($O_{HA} = (O_{prev} + C_{prev})/2$, $C_{HA} = (O + H + L + C)/4$, $H_{HA} = \max(H, O_{HA}, C_{HA})$, $L_{HA} = \min(L, O_{HA}, C_{HA})$). Renders high-contrast bullish cyan (`#22cce6`) and bearish coral (`#ff5050`) fills with crisp 1px borders and centered wicks (`showWicks: true` default). Semi-translucent body fill (0.85 opacity when underlying candles are visible) preserves underlying candle structure for direct comparison.
  - `renko`: Authentic Renko horizontal step staircase sequence with continuation multi-brick expansion and standard 2-brick reversal rule.
    - **Symmetrical Initial Direction:** Evaluates the first brick symmetrically from baseline price ($close \ge ref + brickSize \implies UP$; $close \le ref - brickSize \implies DOWN$), preventing directional bias.
    - **Strict Closed-Bar Confirmation & Zero Repainting:** Renko bricks are confirmed exclusively on closed bars (`closedCandles: indicatorCandles`). Intraday price oscillations inside the unclosed forming candle cannot produce phantom bricks that disappear upon price pullbacks, guaranteeing 100% determinism and zero repainting across any ticker and timeframe. When `closedCandles` is explicitly empty (`[]`, e.g. newly listed assets before first bar close), zero bricks are produced rather than falling back to unclosed forming noise. Dynamic sizing calculations (`computeATR` with `excludeForming: true`, percent mode anchored to the latest closed bar) freeze `brickSize` against live tick noise so historical brick geometries never shift.
    - **Live Edge Shelf & Future Projections:** For visual continuity down to the live edge, `options.liveTime` extends the confirmed brick shelf horizontally across consolidation and the unclosed forming candle (`lastTime = Math.max(candleTime, liveTime)`). Forward-looking dashed trigger projection lines display exact pending continuation and 2-brick reversal price thresholds strictly for the active forming bar (`lastItem.bIdx === bricks.length - 1`); when scrolling back to historical periods, viewport culling prevents projection lines from rendering across past history.
    - **Quantized Step-Index Grid & Microcap Float Epsilon Tolerance:** Quantizes all baseline, continuation, and reversal price boundaries via `roundPrice(currentStep * brickSize, brickSize)` and tracks integer step indexes, completely eliminating IEEE 754 precision drift. Threshold comparisons incorporate relative floating-point epsilon tolerance (`EPS = Math.max(1e-15, brickSize * 1e-6)`) down to 1e-15, ensuring deterministic boundary crossing for microcap assets without premature trigger artifacts.
    - **Cross-Timeframe & Cross-Coin Update Isolation:** `updateLast` enforces strict identity verification on both `coin` (`coin && state.coin && coin !== state.coin`) and `timeframe` (`timeframe && state.timeframe && timeframe !== state.timeframe`), rejecting out-of-order in-flight ticks from prior selections and preventing time-scale contamination.
    - **Flat Candle & Zero ATR Fallback:** In `computeATR` and `computeATRPure`, if price is completely flat (`avgTr <= 0`), the calculation automatically falls back to `Math.max(1e-8, fallbackPrice * 0.002)`, preventing runaway brick counts.
    - **Candle-Time & Price Scale Locking, Zero-Stacking Non-Diagonal Architecture:** Renko bricks are strictly anchored to their originating candle's logical coordinate (`candleLeftPx = Math.round(xStart * hpr - defaultBarWidthPx / 2)`), preventing coordinate accumulation across historical candles and eliminating horizontal drift. The live edge brick strictly tracks the live forming candle without being pushed into future blank space. For multi-brick candles ($M > 1$), each candle column renders its established (final) brick level with full horizontal block width (`widthPx >= defaultBarWidthPx`), completely eliminating diagonal staircases and vertical stacking while strictly preserving time-scale synchronization with underlying base candles and Heikin Ashi. Multi-brick vertical price transitions are bridged orthogonally by the vertical connector step line linking prior close to new open. When price consolidates across candles, bricks extend horizontally as price shelves strictly abutting subsequent bricks (`rightPx = nextNominalLeft`).
    - **Orthogonal Step Connectors & Borders:** Uniform rectangular bricks with crisp 1.5px solid borders, 0.75 body opacity, and strictly vertical step connector lines linking prior closes to subsequent opens at the exact shared interface.
    - **Brick Sizing Modes:**
      - `atr`: Dynamic brick size derived from 14-period Average True Range (`computeATR`, `excludeForming: true`) with data-field normalization (`t, o, h, l, c` and `time, open, high, low, close`), price-based fallback for zero-range bars, and safety sanity floor. To ensure historical brick invariance across separate loadings and prevent dynamic recalculation drift as new closed candles arrive or viewport windows shift, `brickSize` is quantized by default (`quantize: true`) to the nearest standard 1-2-5 engineering series step (`quantizeBrickSize(val)`: `[1, 2, 2.5, 5, 10] * 10^exp`). This stabilizes the brick size across volatility regimes while keeping step increments aligned to standard market tick increments.
      - `percent`: Percentage of last closed candle price (default 0.25%, with preset options 0.1%, 0.25%, 0.5%, 1.0%), with optional quantization to round ticks.
      - `fixed`: Absolute USD dollar amount with custom user-input field.
    - **Web Worker Calculation Parity & Helper Injection:** Indicator offloading via `computeRenkoBricksPure` in `indicator-worker-code.js` maintains 100% mathematical and structural parity with main-thread `computeRenkoBricks` (multi-brick reversal loops, intraIndex tracking, wick extremes, and shelf extensions). All helper dependencies (`quantizeBrickSizePure`, `computeATRPure`, `roundPricePure`, etc.) are injected into `INDICATOR_WORKER_SCRIPT`, ensuring background worker threads execute reliably without reference errors or silent fallbacks.
    - **Brick Options:**
      - Default `showWicks: false` ensuring Renko displays authentic rectangular bricks rather than traditional candles (can be toggled on).
      - Next-brick upward and downward projection dashed lines with trigger prices for the active live forming bar only.
  - `both`: Renders Heikin Ashi smoothed trend bars and Renko price bricks simultaneously on the same canvas primitive. Preserves an ergonomic visual hierarchy by rendering the smoothed Heikin Ashi bodies beneath the sharp Renko brick boundaries and orthogonal step lines, enabling confluence analysis between trend momentum and price-action structure.
- **Dimming Controls Across All Series:**
  - **Base Candle Visibility & Contrast Control:**
    - `dimmed`: Default mode when an overlay is active. Base candles render with interactive user-controlled contrast (`#candleOverlayContrastSlider`, 10%–80%, default 50%) and crisp matching borders (`borderVisible: true`), preventing dark muddy smudges and providing clear visual separation between the overlay and the underlying price wicks and open/close levels.
    - `hidden`: Native candlestick series colors are set to `transparent`, leaving only the overlay visible on the chart.
    - `normal`: Standard native candlestick opacity (100%).
  - **Heikin Ashi Dimming:** Independent `dimmed` checkbox (`#heikinAshiDimmedCheck`) and interactive opacity slider (`#heikinAshiOpacitySlider`, 5%–100%, default 50%). When dimmed, body fill uses slider alpha, while borders and wicks scale proportionally (`alpha * 1.35`, capped at 1.0) for crisp edges.
  - **Renko Dimming:** Independent `dimmed` checkbox (`#renkoDimmedCheck`) and interactive opacity slider (`#renkoOpacitySlider`, 5%–100%, default 50%). When dimmed, brick fill uses slider alpha, while borders, wicks, step connectors, and projection lines scale proportionally (`alpha * 1.35`, capped at 1.0).
  - **Dim All Convenience Toggle:** Panel header action button (`#candleOverlayDimAllBtn`) that toggles dimming across all three series concurrently: sets base candles to `dimmed` (or `normal` if undimming) and toggles both Heikin Ashi and Renko `dimmed` flags simultaneously.
- **UI & Lifecycle Integration:**
  - Toggle button (`#candleOverlayToggleBtn`) positioned directly to the left of `#drawingToggleBtn` in `.panel-controls`. Displays current active overlay mode (`Overlay: Off`, `Overlay: Heikin Ashi`, `Overlay: Renko`, or `Overlay: Both`).
  - Popover surface (`#candleOverlayPanel`) managed through standard app popover lifecycle (`closePopoversExcept`). Dynamically shows relevant configuration sections for Heikin Ashi, Renko, or both when `'both'` mode is selected.
  - **Synchronous Series Synchronization:** `candleOverlay.setCandles(nextCandles, coin, timeframe, { closedCandles })` executes synchronously inside `syncSeries` immediately after `series.setData(...)`, eliminating the 10-frame delayed animation queue in `overlayPhases` to guarantee zero visual lag and prevent stale candles or race conditions during rapid timeframe and coin switching.
  - **Live Update & Cross-Coin Protection:** Streaming ticks route to `candleOverlay.updateLast(candles, coin, timeframe, { closedCandles })` with strict coin-tag verification (`coin !== state.coin`) to discard inflight ticks from previous markets.
  - **Selective Recompute vs Redraw:** `setOptions` differentiates mathematical parameter changes (triggering `recompute()`) from visual-only adjustments (`opacity`, `dimmed`, `showWicks`, `contrast` which trigger instantaneous `redraw()`).

---

## Liquidation Clusters

The **Liquidation Clusters** indicator (`liquidation-clusters.js`) visualizes resting stop orders, structural leverage pools, and exchange forced liquidation cascades directly on the main chart pane:

- **Cross-Timeframe Invariance & Canonical 2h Resolution:**
  - Real-world resting stop orders and forced liquidations exist at absolute price and time coordinates in the derivatives market; they do not shift when a trader switches timeframes.
  - The calculation engine computes clusters from a **canonical 2-hour candle resolution** (`candleCache.get(coin + ':2h')`). If the 2h cache is still warming or unavailable, intraday timeframes ($\le 2\text{h}$, such as 1m, 5m, 15m, 1h) are dynamically aggregated via `resampleCandlesTo2h(candles)` into aligned 2-hour OHLCV buckets.
  - Cached canonical clusters are preserved across timeframe changes via `canonicalClustersByCoin`, guaranteeing identical price levels, notional numbers, and tier distributions whether viewing a 1-minute, 15-minute, 2-hour, or daily chart.
- **Fixed 21-Day Horizon & Realistic Time Decay:**
  - Employs a fixed 21-day time horizon (`lookbackHorizonSec: 21 * 86400`) rather than arbitrary bar counts, preventing daily charts from looking back months into irrelevant historical price regimes ($58k, $62k).
  - Open interest accumulation decays exponentially based on a 72-hour half-life (`positionTimeDecay`), with an asymptotic decay floor of `0.05` allowing ancient levels to naturally expire.
  - For macro timeframes ($> 2\text{h}$), turnover rates are normalized by `durationRatio = Math.max(1, barSec / 7200)` to prevent 24-hour daily volume from inflating candidate notionals by $12\times$.
- **2D Canvas Cloud Geometry:**
  - Rendered via a custom Lightweight Charts series primitive in canvas bitmap space (`useBitmapCoordinateSpace`).
  - Replaces intrusive full-width horizontal lines with organic 2D price and time clouds.
  - Inception point is pinned to the exact historical time and price area where leverage was opened or structural swing formed.
  - **Active Clouds:** Extend horizontally from origin to the right edge of the chart (`canvasW`).
  - **Cleared / Swept Liquidity:** When price subsequent to inception trades through a level, `clearTime` is recorded and the cloud cleanly terminates at that bar's coordinate, illustrating historical liquidity clearance without cluttering current price action.
- **Minimalist Ergonomic Stacked Badges:**
  - Redundant "Long" and "Short" text prefixes are omitted; direction is indicated cleanly via theme palette colors (Bullish Cyan `#22cce6` for short liquidations / buy stops, Bearish Coral `#ff5050` for long liquidations / sell stops).
  - Compact vertical badge design stacks the leverage tier on top and notional value below (e.g. `50x` / `$12.4M`, `25x` / `$33.1M`, `Pool` / `$70.5M`, `• 50x` / `$2.5B`), reducing horizontal chart footprint and preventing candle obstruction.
  - Vertical anti-collision spacing guarantees stacked badges never overlap or clip outside chart viewport bounds.
- **Cumulative Liquidity Heatmap Profile:**
  - Situated cleanly in the right margin to the right of the current forming bar (`heatmapX0 = Math.max(currentBarX + 20px, canvasW - 140px)`).
  - **Thermal Cumulative Bars:** For each active cluster, renders a horizontal thermal gradient bar extending rightward proportional to running cumulative notional $\text{cumNotional} / \max(S, L)$. Color scales thermally (Cyan for shorts, Coral for longs) with a glowing leading-edge tip and cumulative value badge (`Σ$XX.XM`).
  - Active clouds seamlessly transition into the right-hand cumulative heatmap profile, while swept/cleared levels remain bound to their historical crossing candle. The current price level remains clean and unobstructed without distracting delta widgets or percentage overlays.
- **Zero Price Scale Distortion:**
  - Primitive implements `autoscaleInfo() { return null; }`, ensuring chart auto-scaling is determined 100% by native price candles without squishing the vertical axis.
- **Sub-Bar Self-Mitigation Immunity & Bar-End Boundary Condition:**
  - Intraday sub-bars within the same canonical 2-hour bucket cannot prematurely clear the swing point being formed in that same interval.
  - All clearance loops enforce `const barEndTime = barTime + barSec; if (skT < barEndTime) continue;`, guaranteeing clearance evaluation occurs strictly on bars after the swing window completes.
- **Reference Time Anchoring for Invariant Decay:**
  - Cluster age decay $\exp(-\Delta t / \tau)$ anchors to canonical working candle completion time (`opts.referenceTime || workingCandles[workingCandles.length - 1].t`), eliminating false notional divergence across 15m, 1h, and 2h charts.
- **Cascade Leverage Tier Preservation:**
  - Spatial center-of-mass clustering preserves the highest leverage tier across merged candidates (`Math.max(matchedCluster.leverageTier || 0, candidate.leverageTier)`), ensuring critical high-leverage (50x/100x) cascade trigger risks are never masked by wider lower-leverage levels.
- **Deterministic Ladder Sorting:**
  - Top active and cleared ladders strictly enforce active-first, highest-notional sorting across all list sizes, preventing non-deterministic visual order when cluster counts are below ladder thresholds.
- **Mathematical Validation & Cross-Language Parity Harness:**
  - Validated by standard-library Python reference model and test suite in `scripts/liquidation_validation/`:
    - `liquidation_model.py`: Pure mathematical reference implementation of resampling, swing detection, leverage distance estimation, exponential decay, sweep clearance, center-of-mass spatial aggregation, and ladder diversity selection.
    - `test_liquidation_clusters.py`: 16 unit tests verifying all mathematical formulas, boundary conditions, edge cases (flat candles, zero volume, negative spreads), and exact cross-language differential parity against the Node.js JavaScript engine (`web/src/chart/liquidation-clusters.js`).
    - `run_audit.py`: Multi-scenario audit runner verifying 100% cross-timeframe invariance, notional realism ($1.7M–$24M), and ladder directional isolation.

### Mathematical Correctness & Live Verification Findings

A complete mathematical audit verified the implementation logic across 6 core pillars, confirmed by both the Python differential test harness and live production browser execution:

1. **Exact Cross-Timeframe Resolution Invariance:**
   - Real derivatives liquidation pools exist at invariant price and time coordinates regardless of chart timeframe.
   - For all intervals $\le 2\text{h}$ (`1m`, `5m`, `15m`, `30m`, `1h`), raw candles are deterministically resampled into canonical 2-hour buckets:
     $$t_{\text{bucket}} = \left\lfloor \frac{t_{\text{sec}}}{7200} \right\rfloor \times 7200$$
   - Audit runner confirmed **100% numerical identity** (7/7 clusters, coordinates, and notionals) between raw 15m feeds and 2h feeds.
2. **Bar-End Boundary Sweep Clearance:**
   - Intraday sub-bars within the same canonical interval cannot self-mitigate the swing extreme being established during that bar.
   - Enforced boundary condition across all four clearance loops:
     $$\text{skT} < \text{barTime} + \text{barSec} \implies \text{continue}$$
   - Cleared liquidity zones cleanly freeze and terminate at the exact historical bar crossing (`clearTime`), while active pools extend continuously to the live edge.
3. **Decoupled Exponential Age Decay & Duration Normalization:**
   - Age decay $\exp(-0.69315 \cdot \Delta t / \tau)$ with a 72-hour half-life ($\tau = 259,200\text{s}$) anchors strictly to calculation end time (`opts.referenceTime || workingCandles[-1].t`), preventing false drift on timeframe switches.
   - Macro timeframes ($> 2\text{h}$) normalize volume turnover by $\text{durationRatio} = \max(1, \text{barSec} / 7200)$, preventing 24-hour daily volume from inflating candidate notionals by $12\times$.
4. **Center-of-Mass Spatial Aggregation with Saturation Damping:**
   - Merges candidate levels within adaptive ATR grouping tolerance ($0.15\% \dots 0.80\%$) via center-of-mass weighting:
     $$P_{\text{cluster}} = \frac{P_{\text{old}} \cdot N_{\text{old}} + P_{\text{cand}} \cdot N_{\text{inc}}}{N_{\text{old}} + N_{\text{inc}}}$$
   - Overlapping estimated volume applies marginal saturation damping ($35\%$ rate above $\$50\text{M}$ notional), eliminating runaway multi-billion-dollar phantom clusters in consolidation ranges.
   - Preserves highest leverage tier across merged candidates ($\max(\text{tier})$), preventing $50\text{x}$ immediate cascade risks from being masked as lower leverage.
5. **Balanced Multi-Tier Ladder Diversity:**
   - Prevents clustering monoculture where pure notional sorting would select 5 distant $10\text{x}$ levels and hide immediate $50\text{x}$ cascade triggers.
   - Dedicated selection hierarchy per side: (1) Top confirmed execution / swing pool $\to$ (2) Nearest $50\text{x}$ $\to$ (3) Nearest $25\text{x}$ $\to$ (4) Highest remaining notional $\to$ (5) Recent swept zones.
6. **Live Production Empirical Validation (BTC ~$84.3k Live Session):**
   - **Monotonic Cumulative Heatmap Profile:** Live cumulative sums strictly expand outward from current market price ($84,266$):
     - **Short Liquidity (Resistance above market):** $\$85.0\text{k}$ ($50\text{x}$ / $\$20.0\text{M}$, $\Sigma\$20.0\text{M}$) $\to$ $\$86.0\text{k}$ ($25\text{x}$ / $\$8.9\text{M}$, $\Sigma\$29.0\text{M}$) $\to$ $\$87.5\text{k}$ ($50\text{x}$ / $\$103\text{M}$, $\Sigma\$132\text{M}$) $\to$ $\$92.5\text{k}$ ($10\text{x}$ / $\$62.3\text{M}$, $\Sigma\$194\text{M}$) $\to$ $\$95.0\text{k}$ ($10\text{x}$ / $\$27.5\text{M}$, $\Sigma\$221\text{M}$).
     - **Long Liquidity (Support below market):** $\$83.0\text{k}$ ($50\text{x}$ / $\$62.4\text{M}$, $\Sigma\$62.4\text{M}$) $\to$ $\$82.7\text{k}$ ($50\text{x}$ / $\$14.3\text{M}$, $\Sigma\$76.7\text{M}$) $\to$ $\$80.5\text{k}$ ($25\text{x}$ / $\$40.1\text{M}$, $\Sigma\$117\text{M}$) $\to$ $\$76.5\text{k}$ ($10\text{x}$ / $\$107\text{M}$, $\Sigma\$224\text{M}$) $\to$ $\$75.0\text{k}$ ($50\text{x}$ / $\$119\text{M}$, $\Sigma\$343\text{M}$).
   - **Anti-Collision & Autoscale Neutrality:** Dense dual $50\text{x}$ clusters near $\$83\text{k}$ separated vertically with zero text collision; price axis autoscale governed 100% by native candles without vertical scale compression (`autoscaleInfo() => null`).

### Fluid Full-Page Layout & Dead Space Prevention
- **Root Element 100% Geometry Protection:**
  - Lightweight Charts by default stamps fixed pixel heights onto its root container `div.tv-lightweight-charts` whenever `autoSize` is temporarily cycled for forced paints (`forceChartRepaint()`). Re-enabling `autoSize: true` leaves this inline height stamped in place.
  - `#uplot-chart .tv-lightweight-charts` is enforced with `position: absolute !important; inset: 0 !important; width: 100% !important; height: 100% !important;` in `styles.css`.
  - `fillChartHost()` in `lightweight-chart-core.js` clears any stamped pixel styles on both container and `chart.chartElement()`, resetting width and height to `100%`.
  - Toggling market movers (`applyMoversCollapsed()` in `layout-prefs.js`) dispatches a window `resize` event, triggering immediate synchronous dimension recalculation across all layout observers.
  - Multi-pane stretch factors (Candles: 2.0, CVD: 0.6667, CVD Oscillator: 0.6667) and the bottom-pane height distributor (`_adjustSizeImpl`) dynamically fill the container down to the time axis with 0px dead space across window collapses and panel toggles.

---

## Bump checklist (`lightweight-charts` past 5.2.1)

```sh
cd web && npm install --save-exact lightweight-charts@X.Y.Z
npm run test:run
```

Then re-check:

1. Primitive `zOrder` still a method (not a property).
2. Whether `positionsLine` / `positionsBox` now exist in typings — only then
   consider using them.
3. `update(..., true)` still rejected with conflation, or newly allowed.
4. `IChartApi.resize()` still no-ops while `autoSize` is on.
5. Overlay `update()` while the crosshair is hovering (`Value is null`).
6. Whitespace still `{ time }` only.
7. `make release` + isolated `:5002` `node scripts/chart_live_smoke.mjs`
   (do not disturb a live `:5001` user session).

---

## Isolated chart smoke

Never point the harness at a funded production window.

```sh
# Isolated server on :5002 with a copied snapshot, empty bot-state, no key.
# Then:
node scripts/chart_live_smoke.mjs
```

The harness launches Opera with an isolated profile when `:9222` is down and
stops it on exit. `PEZ_CDP_URL=""` selects Safari WebDriver.
`PEZ_CDP_NO_LAUNCH=1` requires an already-running debugger.

Acceptance: `"ok": true`, `chartCreateCount === 1`, `rejectedUpdateCount === 0`,
no `[chart] series.update() failed`. After 1m pane attach wait out the 600ms
resize guard before price-pick (harness already waits).

Use the **default** candle weight budget on isolated smoke. Setting
`PEZ_CANDLE_PRELOAD_WEIGHT_PER_MIN=50` on a snapshot that misses the admit
set is a ~15 minute REST wait, not the normal few-minute run.
