# Chart rendering and loading UX audit — October 23, 2026

The integration has the right foundation: a retained chart instance, incremental live updates, canonical exchange history separate from quote projection, public pane/primitive APIs, owned cancellation, and isolated visible/background request lanes. Five verified loading/scheduling issues were repaired. After the host enabled full access, the rebuilt frontend passed fresh live chart and recovery validation, and the complete backend race suite passed.

This review extends the [earlier integrity audit](LIGHTWEIGHT_CHARTS_AUDIT_2026-10-23.md) and [repairs](CHART_REPAIR_2026-10-23.md). Those older live results describe the preceding release, not the frontend rebuilt during this review.

## Repaired findings

| Priority | Trigger and prior behavior | Repair and evidence |
| --- | --- | --- |
| P2 | Coin/timeframe UI installed any cached array before the service checked freshness/completeness. A stale or short history could paint and re-fit before the complete snapshot. | `getCachedChartCandles` now owns cache eligibility for both selection paths, fetching, and adjacent prefetch. Checks reachable depth or successful exhaustion, tail freshness, and backend evidence when supplied. Ineligible rows remain available for merging. Tests cover fresh reference adoption with zero network/snapshot writes, partial/empty/old-tail/stale-proof rejection, and coin-switch adoption. |
| P2 | A live candle arriving while a cold REST load was pending populated the active array. Session completion was correctly blocked, but rendering still exposed a one-bar chart because nonempty candles bypassed the loading overlay. | Stage cold-load ticks in the existing candle cache while the active array stays empty. REST commit reconciles those ticks; subsequent ticks immediately use normal incremental rendering. Quotes/ticket remain live. A regression failed on the previous code, then passed after repair; it also rejects a lower-trade-count tick. A service regression confirms a newer staged candle survives the first REST commit. |
| P2 | A cold builder market with no cached quote awaited metadata before requesting candles. Metadata latency/failure delayed an independent history request; a late metadata value could replace a live quote. | Start metadata alongside candle loading, with the same cancellation signal and background priority. Treat its price as an empty-display fallback. The regression observed zero candle requests while metadata was unresolved before repair; afterward history proceeds and a newer live quote wins. |
| P3 | Adjacent prefetch stopped at `1d` despite visible `1w` and `1M` tabs. Long-interval navigation unnecessarily remained cold. | Include all eleven displayed intervals in tab order. Tests verify `1d → 8h/1w`, `1w → 1d/1M`, and `1M → 1w`, alongside stale-work cancellation tests. Prefetch remains idle work with a separate background lane. |
| P3 | After flush/watchdog recovery, an old rAF callback could see a newly queued render and consume it, bypassing that request's scheduling window. | Give callbacks a render generation. A callback from before recovery cannot draw a later request. Tests exercise both flush and watchdog recovery followed by a fresh request. |

The cache check reuses the existing completeness policy, including the legacy no-proof compatibility path. It does not reinterpret unknown backend evidence as verified. Successful empty history walks still make newly listed/sparse histories reusable.

## Rendering and accuracy review

| Area | Assessment |
| --- | --- |
| Library/API | Installed `lightweight-charts` is exactly pinned to **5.2.1**. Checked its local `dist/typings.d.ts` for series, history updates, native panes, sizing, time mapping, and conflation options. |
| Native mutations | Initial loads, corrections, and structural history changes use `setData`; ordinary authoritative and projected live bars use `update`. Snapshot revisions force corrections even when first/last timestamps and row counts stay unchanged. This matches the [official update guidance](https://tradingview.github.io/lightweight-charts/docs). |
| Ownership | Coin/timeframe transitions recreate the main series while retaining the chart root. Live updates reject foreign ownership. Fetch tokens, AbortControllers, commit-time merges, history generations, and deferred-overlay ownership fence stale work. |
| Candle accuracy | Normalization rejects malformed OHLCV and creates ordered unique timestamps. Exchange state remains separate from the quote-driven forming candle. Exchange opens take over estimates; closed-bar indicator inputs exclude forming buckets using calendar-aware boundaries. |
| Dense history | Official conflation handles subpixel bars while canonical rows remain intact. Overview uses chart-wide time-to-logical mapping, accommodates overlays, and retries unavailable startup dimensions. Exact indicator samples bypass candle conflation. |
| Viewport | User gestures disable automatic overview ownership. History prepend restores fractional logical ranges; live updates preserve historical inspection. Resize uses the chart's automatic sizing and existing conflation refresh workaround. |
| Main-thread work | Expensive overlays use a shared one-unit-per-frame queue; supported heavy calculations use the indicator worker. Warm reference adoption avoids unnecessary snapshot revisions and rebuilds. |
| Lifecycle | Chart removal, observer/event cleanup, primitive detachment, deferred-work cancellation, and worker termination exist. The retained main chart avoids repeated root allocation during ordinary switching. |
| Backend | Visible/prefetch admission is separated; queued reads recheck the store. Current store hits need fresh live-edge evidence. Gap repair requires covering proof and reports retention loss separately from success. The full backend race suite passed. |
| Dependency patch | The narrow library compatibility patch is version/hash guarded. Retain that fail-closed build check and rerun real-browser conflation/zoom tests before a library upgrade. |

## History and performance limits

“Full chart” means the configured reachable display window and any retained scrollback. It does not mean unlimited exchange history. Hyperliquid exposes the latest **5,000 candles per interval** through [candleSnapshot](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint#candle-snapshot). Current visible windows are:

| Interval | Requested initial depth |
| --- | --- |
| 1m / 5m / 15m / 30m | Up to 5,000 bars, constrained by listing age and available history |
| 1h / 2h / 4h / 8h / 1d | 190 days |
| 1w | 720 days |
| 1M | 3,100 days |

Cold reads attempt missing lookback inline before committing the first snapshot. This trades some cold-load latency for a stable complete overview. Successful empty history ends the walk; failed history reads remain retryable. On transport failure or the walk's bounded guard, the existing service can still commit the available shorter result. Full completion under failed upstream requests is therefore best effort, not guaranteed.

Indicators intentionally settle after candles across multiple frames and worker jobs. Authoritative corrections can legitimately change a previously loaded chart. Documentation no longer promises a single render or unmeasured sub-2ms display latency.

During a roughly 21-second portion of the live browser run, passive diagnostics captured 274 chart phase samples and five completed selection-to-session-ready samples. The render coordinator's 33 sampled calls had a **0.5ms median / 36.3ms maximum**; main-series sync reached **18.8ms maximum**, CVD **12.5ms**, and the oscillator **14.7ms**. No tasks exceeding the browser's 50ms long-task threshold were observed in that capture window. These phase times exclude later native canvas paint and asynchronous worker completion.

The five selection-to-ready observations were **1.6ms, 1.7ms, 56.3ms, 123.4ms, and 1,908.6ms**. They include network/subscription/session scheduling and are not click-to-pixel measurements or population percentiles. The 1.9-second 1m request demonstrates why warm-cache timings must not be advertised as universal load latency. Sample aggregates are retained in the evidence file; raw temporary captures were removed during the requested cleanup.

Further performance work should be driven by repeated cold/warm request-to-candle-paint and overlay-settlement measurements across devices. Repeated theme construction and full closed-candle filtering on live ticks remain potential profiling targets; this limited capture does not establish them as bottlenecks, so they were not speculatively rewritten.

## Validation and reproducibility

Final results and artifact fingerprints are recorded in [the evidence file](CHART_RENDERING_UX_AUDIT_2026-10-23.json). The frontend was rebuilt with production dependency patching and worker compilation; all 84 gzip/Brotli variants decoded to their source assets. No Go production code changed.

The audit implementation's full frontend run passed **1,936 tests in 199 files**. The focused regression run passed **88 tests in six files**. The complete fresh backend race suite passed **755 top-level tests / 1,049 test and subtest results across 22 packages**, with no failures or races. The initial cold-tick and builder-metadata characterizations failed as expected before their fixes. Post-cleanup results follow below.

The initial isolated attempts could not bind `127.0.0.1:5002`; the old escalation policy also rejected an elevated attempt. The host subsequently enabled full access. Those restrictions are resolved, and no agent-side sandbox configuration edit was needed.

Fresh live results against the rebuilt release:

| Gate | Result |
| --- | --- |
| Smoke harness | **13 passed** |
| Readiness / health | **Passed** for both isolated runs |
| Live chart | **563 checks passed**, zero failures |
| All visible intervals | **1m, 5m, 15m, 30m, 1h, 2h, 4h, 8h, 1d, 1w, 1M** loaded valid candles and complete overviews |
| Rendering density | **200 assertions across DPR 1, 1.25, 1.5, 2, 3**, including native rollover/exchange-gap invariants |
| Interaction / lifecycle | Zoom, horizontal and vertical drag, scrollback, Fit, jump-to-live, responsive resize, and rapid selection churn passed |
| Runtime | No runtime errors, candle recovery warnings, native update failures, or application/static HTTP failures during chart smoke |
| Native chart ownership | One chart root across 36 series recreations; zero rejected updates in the final chart diagnostics |
| Live recovery | **8 gates passed**, including failed subscription, rapid selection, upstream recovery, delayed history merge, and downstream reconnect |
| Release immutability | Server/frontend artifacts unchanged during both isolated live runs |

The screenshot nonempty-output gate passed in the chart harness; no standalone screenshot was retained. Compact chart, recovery, backend race, artifact, and timing summaries remain in the evidence file. Raw temporary logs were removed during the requested cleanup; their recorded paths identify the original runs and are historical.

Reproduce the chart gate:

```sh
PEZ_BROWSER_HEADLESS=1 \
PEZ_LIVE_REPORT_DIR=/private/tmp/pez-chart-ux-audit-live-permitted \
bash scripts/live_smoke.sh chart
```

The workspace has no Git metadata, so commit comparison was unavailable. Temporary source backups, review patch, diagnostic scripts, and raw audit output were removed during the requested cleanup. Runtime persistence and trading credentials were not modified; the live runner used isolated state and cleaned up its own server/runtime.

## Cleanup follow-up

Removed legacy fallback price-range/layout/coordinate calculations, candle slicing for unused render fields, obsolete chart-layer/range plumbing, an uncalled CVD oscillator helper, and an unused API retry constant. The native renderer never consumed the fallback geometry; removing it eliminates unnecessary candle scans and allocations on scheduled draws. The obsolete pure-helper test was removed with its function; behavioral chart coverage remains.

Removed **130 obsolete hashed assets** from prior and intermediate builds (**4,958,349 bytes**). The current HTML/import graph retains **42 assets**, with no obsolete hashed files remaining. Test caches, Finder metadata, generated raw reports, temporary backups, and diagnostic scratch files were removed after consolidating results into the evidence file. Offline dependencies, current assets, saved application data, and the operator's running server/PID file were preserved.

The final frontend entry is `/dist/main-MIQZYMCH.js`. The complete frontend suite passed **1,935 tests / 199 files**; focused render/build checks passed **33 tests**, and the last API/oscillator source checks passed **35 tests**. The final rebuilt/pruned release passed **563 live chart checks**, including all visible intervals, five DPRs, interactions, and unchanged-artifact verification. All **84 compressed variants** match their source files. No Go production code changed during cleanup.

The evidence file's `cleanup` record contains current artifact/source fingerprints and removal counts. Earlier artifact hashes and temporary log paths describe the preceding audit runs. Refresh browser tabs opened before cleanup so their lazy imports use the retained current build.
