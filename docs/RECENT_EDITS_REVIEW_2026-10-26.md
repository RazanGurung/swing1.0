# Recent edits review — October 26, 2026, evening

**Implementation follow-up:** the viewport defect and bounded fetch cleanup are
addressed in [the October 26 implementation record](CHART_SIMPLIFICATION_2026-10-26.md).
This review retains the original pre-repair observations and failed assertion.

The running release on port 5001 passes the existing chart/history checks, but
the additional review reproduces one viewport defect. A blanket approval of all
recent chart recovery cases would therefore be premature. Application source,
release files, server process, reset settings and trading state were preserved.

There is no `.git` directory in this workspace. Scope was established from
source timestamps and the October 23–26 repair/review records: chart continuity,
CVD recovery, watchlist preparation, dispatch/retry changes, snapshot viewport
restoration, and the universal DOM reset schedule and collapsed summary.

## Confirmed finding: recovery can still move an inspected chart

**P2 — `web/src/chart/lightweight-chart-series.js:314–338`.** Full snapshot
restoration chooses the old first candle as its anchor unless the snapshot
trims the head. With the first candle unchanged, inserting a previously missing
interior candle yields a shift of zero. Every visible candle after that
insertion now has a different logical index, so restoring the old indices moves
the user's inspected timestamps.

A browser-only probe bundles the actual controller and the installed production
lightweight-charts 5.2.1 build through the release's patch plugin. It starts with
100 five-minute candles minus row 10, positions the chart at logical
`30.25–60.75`, then applies the complete recovery snapshot with `force: true`.

| Observation | Before recovery | After recovery |
| --- | --- | --- |
| Logical range | 30.25–60.75 | 30.25–60.75 |
| Visible first timestamp | 1700015700 | 1700015400 |
| Visible last timestamp | 1700025000 | 1700024700 |
| Result | Inspecting original timestamps | Both endpoints moved backward 300 seconds |

The result reproduces at DPR 1, 1.25, 1.5, 2 and 3. Native candle rows correctly
contain all 100 candles; the defect is viewport ownership, not OHLC corruption.
The normal recovery path commits repaired interior buckets with a snapshot
revision, which forces this controller path. Manual navigation disables the
default overview refit. The older-history loader's separate pending range does
not cover ordinary authoritative recovery snapshots.

This is an isolated deterministic reproduction, not an assertion that the
operator visibly encountered this case during the live check. The existing
578-check browser gate passes because its snapshot regression exercises head
trimming, not an inserted interior bucket before a manually inspected window.

## Simplification assessment

### 1. Give viewport restoration one owner

This is the first change worth making. Viewport policy is currently spread over
the history loader's prepend adjustment, `syncSeries` head/tail anchors,
`updateSeries` eviction shifts, overlay fallback restoration, and the final
chart coordinator's fit/pending-range decisions.

Introduce one chart-level capture/restore operation for full data mutations.
Before mutation, capture actual visible time anchors, their fractional logical
offsets, and whether the user is inspecting history, following the live edge,
or requesting an explicit overview/range. After the candle and overlay series
finish changing the shared time scale, resolve retained anchors with the public
`timeToIndex` API and restore once. Explicit Fit/range requests retain priority.
If an anchor was evicted, apply an explicit clamp/fallback policy.

Capturing both edges also makes the policy for inserts *inside* the visible
window explicit: preserving both timestamps may require a different number of
visible bars. Capture chart-wide indices rather than assuming candle-array
indices equal the shared time scale; overlays can contribute additional times.

That operation should replace the existing per-path adjustments. Adding another
`interiorInsertion` branch would leave the same ownership problem in place.
Retain and extend the existing real-browser fixture with insertions before and
inside the window, simultaneous prepend/trim, independent overlay timestamps,
evicted anchors, pending explicit ranges, and fractional/off-data margins.

The official [time-scale documentation](https://tradingview.github.io/lightweight-charts/docs/time-scale)
confirms that logical indices refer to the combined time scale and can be
fractional. Switching to `setVisibleRange` alone loses off-data margins because
it clamps to existing timestamps. The
[time-scale options](https://tradingview.github.io/lightweight-charts/docs/api/interfaces/TimeScaleOptions)
only make `shiftVisibleRangeOnNewBar` govern new bars while the last bar is
visible; it does not solve recovery insertion or head removal.

### 2. Make candle fetch intent and outcomes explicit

The October 24 changes address real requirements: freshness must describe the
range actually sent after admission, retry backoff must release dispatch
capacity, and resident history should only require a suffix revalidation.
Those behaviors should stay.

The implementation now distributes these decisions among
`preloader.go:283`, `fetcher.go:20`, `fetcher.go:96`,
`hlratelimit/limiter.go:241`, and the interactive chart passthrough. Private
context flags select managed retries, background warming and recent repair;
a mutable context-carried range returns the actual dispatched end time.

A bounded cleanup would introduce a typed fetch plan containing consumer,
fixed-versus-live range, bounds and retry policy, plus a result containing rows
and the actual verified bounds. Share one HTTP-attempt function and give each
scheduled operation one retry owner. Retain the weighted transport's final
admission/weight reconciliation and return dispatch provenance explicitly.
Context still carries cancellation, deadlines and cross-layer lane metadata.
[Go's context guidance](https://pkg.go.dev/context#WithValue) supports explicit
parameters for optional function behavior rather than private mode switches.

Extract one pure suffix planner used by preload, targeted repair and interactive
tail revalidation. Each needs to include the uncertain seam and preceding
unfinished bucket, preserve gap-generation ownership, and respect retention.
`serveVerifiedInfoRequest` also takes four adjacent booleans at `store.go:678`;
a named read policy would make permitted combinations reviewable.

Do this incrementally against the existing cancellation, fairness, dispatch
freshness and production-adapter regressions. Keep the local background budget
and process-wide limiter: they enforce different limits. Hyperliquid documents
a [shared 1,200-weight-per-minute IP budget](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/rate-limits-and-user-limits)
and [only the most recent 5,000 candles](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint#candle-snapshot).
Removing those controls or treating missing retained history as complete would
change correctness, not just simplify code.

Plain [`singleflight`](https://pkg.go.dev/golang.org/x/sync/singleflight) only
suppresses duplicate calls. It does not by itself merge larger requested
ranges, promote a queued background flight for a visible consumer, or preserve
independent caller cancellation. Replacing all flight state with it is not an
equivalent cleanup. A larger scheduler rewrite is not justified by this review.

### 3. Keep the DOM reset design substantially as it is

This feature already follows the desired approach. Both manual and scheduled
reset paths call `resetLocked` (`domprofile/persist.go:356`); the scheduled path
rechecks the boundary under the existing commit locks. It reuses the checkpoint
worker for quiet markets instead of creating per-market timers/subscriptions.

Revision-checked policy changes, generation high-water marks, predecessor
revisions, archive-before-publication and the durable first-full-frame flag
address separate delivery and persistence guarantees. They are not redundant
guards that can safely be deleted. No reset-schedule correctness defect was
reproduced. The live operator currently selects **daily UTC, revision 4**; BTC's
current generation starts at the latest UTC midnight. The profile honestly
reports existing collection gaps; this is not a completeness certificate for
all prior collected volume.

Do not replace native updates with full snapshots on every tick. The
[series API](https://tradingview.github.io/lightweight-charts/docs/api/interfaces/ISeriesApi)
distinguishes latest-bar updates from full replacement. The locally installed
5.2.1 implementation and the
[pinned upstream data layer](https://github.com/tradingview/lightweight-charts/blob/v5.2.1/src/model/data-layer.ts)
explicitly reject historical updates with conflation enabled. The existing
canonical rebuild for that case remains necessary unless the rendering design
changes and is measured independently.

## Verification

Live review used PID **90470**, whose loaded executable inode matches disk.
Binary SHA-256:
`f6c52a6a51165d5a4fabf21e480c6553df1ae20515c1c18ac61328823cd2db5d`.
The served module `/dist/main-SQXEH2NN.js` matches disk bytes.

| Check | Outcome |
| --- | --- |
| Port 5001 health/readiness | HTTP 200; API healthy; Hyperliquid connected; 282/282 liquidation topics subscribed, zero rejected |
| Live history/CVD | 14/14 checks; 360 completed candles matched exchange OHLCV/trade counts |
| Live browser chart gate | 578 passed; one chart instance; 1,076 native updates; zero rejected updates |
| New interior-insertion viewport probe | Reproduced 300-second backward drift at all five DPRs |
| Complete Go race suite | Passed all 22 packages containing tests |
| Go vet | Passed |
| Smoke harness suite | 19 passed |
| DOM ladder suite repeated alone | 46 passed; initial full-run flash assertion failure retained |
| Complete frontend suite | 1,951 passed, 1 failed across 199 files; the sole failure is the flash assertion below |

The initial flash failure occurred at `dom-ladder.test.js:547`: a 300ms-old
print's alpha was **0.13**, below the expected **0.14** minimum. The test uses
real `Date.now()` against a 1.2-second fading window, and backend race
compilation and browser checks ran concurrently with the suite's early files.
Its isolated repeat passed all 46 tests. Timing sensitivity is a plausible
explanation, not a proven root cause. A deterministic clock in the existing
flash test would make its intended size/color assertions independent of machine
scheduling. The failed full-run result must not be relabeled a pass.

BTC had enriched CVD on the first history sample. ETH/HYPE converged around ten
seconds later and SILVER/SP500 around fifteen seconds later. These reads
exercise on-demand source recovery; they do not establish continuous freshness
for inactive charts.

Raw evidence and the standalone viewport reproduction are in
`/private/tmp/pez-review-20261026-evening/`.
[Compact evidence](RECENT_EDITS_REVIEW_2026-10-26.json) includes the reproduction
source so it survives removal of temporary logs. No reset-policy write, funded execution, server restart, or production
refactor was performed. Checks are bounded observations; no new overnight soak
or exhaustive market/history acceptance is claimed.
