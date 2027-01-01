# Lightweight Charts wiring and endpoint audit — October 23, 2026

**Repair update:** F1–F5 are implemented and regression-tested; the rebuilt release passed full tests and live validation. See [final repair results](CHART_REPAIR_2026-10-23.md). The audit below preserves the original pre-repair findings and evidence.

PEZ has a substantial chart integration with sensible ownership, cancellation, request prioritization, native panes, and indicator isolation. The most consequential remaining problems are consistency between projected/native/canonical candles and the loss of verification evidence between the server and the active chart. Retain the architecture and repair these boundaries before adding more chart features.

This is an audit, with no application fixes applied. Severity reflects impact and trigger conditions, rather than how frequently a scenario has been observed live. P1 means a data-integrity issue to prioritize; P2 means a narrower correctness issue or a display contract needing resolution. Two additional engineering improvements are listed separately.

## Scope and validation limits

- Installed package and local API definitions: **lightweight-charts 5.2.1**, exact-pinned. Inspected `web/node_modules/lightweight-charts/dist/typings.d.ts`, including `addSeries`, `update`, panes, primitives, and conflation options.
- Traced chart selection, snapshot fetching, cache adoption, historical prepends, market subscriptions, stream routing, live candles, quote projection, native series mutation, indicator scheduling, resize, and teardown.
- Inspected the Go candle read boundary, store coverage/verification rules, upstream fetch lanes, WebSocket candle ingestion, downstream queues, and supporting tests.
- **696 existing frontend tests passed across 55 files.** These cover chart modules, chart history/load/ownership/recovery services, candle state, and stream modules; this was a focused run, not the entire frontend suite.
- **Three temporary characterization tests passed:** discarded verification metadata, unused repair-range boundary, and the missing-minute recovery threshold. The temporary test files were removed afterward; copies and logs remain in `/private/tmp`.
- **Two direct controller reproductions passed**, demonstrating the projection/open discrepancy and skipped native head eviction. Their series double implements the documented append/replace behavior; no real browser was involved.
- **22 fresh top-level Go tests, including 49 test/subtest results, passed across three packages.** Covered chart/hydrate responses, compression, lane isolation/cancellation, candle store serving/merging, subscription recovery, and permanent refs.
- **Production chart-adapter bundle passed** in memory with the pinned-library patch plugin enabled (`write: false`); no bundle artifacts were written. This checks imports and patch applicability, not browser behavior.
- An initial broad Go invocation returned cached passes. A subsequent uncached candle-store suite reached a TCP-listener test and was blocked by the sandbox. That suite is **not** counted as a fresh full pass.
- The isolated live smoke runner passed its **12 harness tests**, then the server failed to bind `127.0.0.1:5002` with `operation not permitted`. Live endpoint responses, browser rendering, upstream latency, and current market parity remain **unverified**. The runner confirmed release artifacts were unchanged.
- The supplied workspace has no `.git` repository, so no commit-based baseline or Git diff was available.

## Findings, in priority order

### F1 — P1: projection can bypass native series head eviction

**Confirmed by direct reproduction.** Location: [lightweight-chart-series.js](/Users/kevinwestlund/Desktop/pez_HL316/web/src/chart/lightweight-chart-series.js:169).

`updateSeries` decides whether the head was evicted only when the incoming timestamp exceeds `orderingTime`. That cursor includes the latest display-only projection. If projection has already appended the next bucket, its authoritative counterpart has the same timestamp, so `appending` is false. The head-eviction reconciliation never runs even though canonical state has advanced its first timestamp and dropped an old row.

Reproduction with a two-row rolling window:

1. Load canonical/native `[t0, t1]`.
2. Project `t2` with `preserveCanonicalMeta: true`; native becomes `[t0, t1, t2]`.
3. Commit authoritative canonical `[t1, t2]`.
4. Native remains `[t0, t1, t2]`; `headEvictionSetDataCount` remains zero.

The same branch applies at the real 40,000-row cap. Repeated projection-first rollovers can retain evicted native rows until another full synchronization. Native logical indices can then disagree with canonical arrays and indicators. The debug metadata is updated from canonical state and therefore does not expose the extra native row.

**Repair:** detect canonical prefix changes independently of whether the native mutation appends. Track canonical ownership separately from the projected tail, rebuild when the retained prefix changes, and shift the viewport by the actual dropped prefix. Acceptance must compare `candleSeries.data()` with canonical times after projection-first and authoritative-first rollovers.

### F2 — P1: active chart discards server proof and records stale responses as newly verified

**Confirmed by a service characterization test.** Locations: [api.js](/Users/kevinwestlund/Desktop/pez_HL316/web/src/services/api.js:229), [chart-candle-service.js](/Users/kevinwestlund/Desktop/pez_HL316/web/src/services/chart-candle-service.js:570), [store.go](/Users/kevinwestlund/Desktop/pez_HL316/internal/infrastructure/candlecache/store.go:689).

The backend deliberately serves resident chart history immediately, including a stale/degraded tail, while scheduling repair. This is a useful latency policy. It returns `verifiedThroughMs`, coverage, gap, revision, and server-time evidence in response headers. CORS explicitly exposes these headers, and `apiJson` attaches them to the returned array.

The active chart then normalizes/merges rows into new arrays, losing those array properties. It assigns `candleIntegrity.lastVerifiedSnapshotAt = Date.now()` regardless of the proof's age and proceeds through ordinary chart-session completion. RVWAP's source service consumes this evidence; the active display candle service does not.

The probe supplied a response verified one day earlier. The committed array had no provenance, while `lastVerifiedSnapshotAt` became the current time. This does not prove a visible “fresh” badge exists; it proves that the active chart loses the evidence needed to distinguish a resident preview from verified data, and its verification diagnostic overstates freshness.

**Repair:** preserve proof in a per-series record separate from the row array. Distinguish receipt time, verified coverage, and live-tick time. Continue painting resident history immediately, but retain a stale/verifying state and schedule owned authoritative refresh when proof requires it. Do not let a recent quote or current-bucket timestamp certify earlier history.

### F3 — P1: recovery success does not establish coverage of the requested gap

**Range behavior confirmed by a service characterization test; recovery completion rule confirmed in source.** Locations: [chart-candle-service.js](/Users/kevinwestlund/Desktop/pez_HL316/web/src/services/chart-candle-service.js:427), [market-ws.js](/Users/kevinwestlund/Desktop/pez_HL316/web/src/streams/market-ws.js:249).

`requestActiveCandleRecovery` supplies `repairFromTime`, but `fetchCandles` uses it only in the deduplication key. The actual request always starts at `now - getInitialHistoryLookbackMs(timeframe)`. A gap beginning earlier than that range is excluded from the repair.

For example, a 1m repair beginning ten days earlier still requests only the configured reachable window of roughly 5,000 minutes. The probe retained the old row and current row with the intervening hole after the request. The stream repair loop's success condition checks whether the returned last timestamp exceeds `repairFromTime`; it does not require coverage evidence for the gap. Since `fetchCandles` merges cached rows into its result, this last timestamp may already have existed before the repair.

Hyperliquid exposes only its most recent 5,000 candles, so some old gaps cannot be recovered from that upstream at all. They need an explicit unavailable/truncated outcome, rather than a success counter. [Hyperliquid candle contract](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint#candle-snapshot).

**Repair:** send a normalized repair boundary and require backend coverage proof spanning the requested repair interval before clearing repair state. Distinguish verified sparse/no-trade periods from unknown gaps and retention loss. Page or use durable history where available; report exhausted retention honestly. A newer tail alone is insufficient evidence.

### F4 — P2: one absent 1m bucket is never verified by the frontend gap detector

**Confirmed by a stream-handler characterization test.** Location: [market-ws.js](/Users/kevinwestlund/Desktop/pez_HL316/web/src/streams/market-ws.js:137).

The 1m detector requires a jump greater than 2.5 intervals. A sequence from `t` to `t + 120s`, with one absent minute, therefore causes no recovery request. A `180s` jump does request recovery. Network jitter does not change the exchange-assigned bucket-open timestamps.

The backend detects a noncontiguous append and repairs its own store, which is a useful mitigation. However, its REST backfill updates the store without publishing a replacement historical snapshot to the browser. The browser also drops older-bucket candle messages. The client can retain the missing row until another snapshot fetch/recovery trigger.

Sparse markets can legitimately have no candle in that minute. The defect is leaving the absence unverified, rather than the mere existence of a gap.

**Repair:** verify noncontiguous bucket transitions using exchange calendar boundaries, then let REST coverage determine whether the absence is legitimate. Alternatively, propagate a scoped store-repair/revision notification that triggers a client snapshot. Debounce repair requests without widening the timestamp criterion.

### F5 — P2: forming candle uses a different OHLC definition from the exchange

**Confirmed by direct reproduction; existing tests explicitly require this behavior.** Locations: [live-candle-projection.js](/Users/kevinwestlund/Desktop/pez_HL316/web/src/chart/live-candle-projection.js:100), [market-price-runtime.js](/Users/kevinwestlund/Desktop/pez_HL316/web/src/streams/market-price-runtime.js:31).

For an existing forming candle with an authoritative open, projection substitutes the preceding candle's close whenever a preceding row exists. It also incorporates mid/BBO/quote extrema into its wick. This is a deliberate display policy, not an accidental mutation of canonical history.

The discrepancy is material across gaps: with previous close `100` and exchange OHLC `110/112/109/111`, a price update of `111` displays `100/112/100/111`. Canonical state remains unchanged. The resulting candle combines exchange data with a quote projection and can conceal a gap or show an extreme that was never traded. Closed-bar indicators continue using canonical data, so their inputs can differ from the visible forming candle.

For comparison, the inspected Python wrapper preserves the existing bar's open on same-bucket tick updates and initializes a new tick-built bar from its first tick price. [Wrapper implementation](https://raw.githubusercontent.com/louisnw01/lightweight-charts-python/main/lightweight_charts/abstract.py).

**Repair/design decision:** retain the exchange open once available. If continuous quote-driven candles are a desired product feature, expose their meaning clearly and keep the canonical exchange mode available. Replace an estimated new-bucket open when authoritative OHLC arrives. Change the existing projection expectations only alongside that explicit display-contract decision.

## Endpoint and wiring map

```mermaid
flowchart TD
  Selection[Coin / timeframe selection] --> Session[Owned chart session and cancellation token]
  Session --> Cache[Browser candle cache]
  Session --> Read[POST /api/chart-candles]
  Read --> Store[Backend coverage and candle store]
  Read --> Lanes[Visible / prefetch / hydrate lanes]
  Lanes --> HL[Hyperliquid POST /info]
  HL --> Store
  Read --> Normalize[Normalize and merge at commit]
  Cache --> Normalize
  Normalize --> Canonical[Canonical exchange candles]
  Canonical --> Native[Native candle series]
  Canonical --> Closed[Closed candle indicator inputs]
  Session --> Subscribe[POST /api/market-subscribe]
  Subscribe --> Stream[GET /api/market-stream]
  Stream --> Canonical
  Stream --> Quotes[Mid / BBO / price events]
  Quotes --> Projection[Display-only forming candle]
  Projection --> Native
```

Routes are registered in [main.go](/Users/kevinwestlund/Desktop/pez_HL316/cmd/server/main.go:805). Contracts below were inspected in source; live calls were blocked by the listener restriction.

| Boundary | Contract and ownership | Assessment |
| --- | --- | --- |
| `POST /api/chart-candles`, visible/default | `{coin, interval, startTime, endTime, dex?, urgency?, forceAuthoritative?, authoritative?}`; range timestamps in milliseconds; successful data is an exchange-shaped array | Correct dedicated chart boundary; validates symbol, interval, integer range, urgency, dex ownership. Four visible passthrough slots; store hits avoid upstream work. |
| Same endpoint, `prefetch` | One separate upstream slot, plus browser background admission | Good isolation of speculative reads from visible chart work. Both ultimately share upstream governance/budget. |
| Same endpoint, `hydrate` | Store-only probe; `200` data, `202` warming with `Retry-After: 1`, or `204` when the store is disabled | Good nonblocking probe. Consumers must handle these distinct success statuses; a warming response is not an empty completed history. |
| Authoritative flags | Bypass relaxed chart-read eligibility; a sufficiently eligible store response may still satisfy the request | Does **not** mean “always perform a new REST request.” Completion should depend on returned proof. |
| Response provenance | `X-PEZ-Candle-Provenance`, verified-through, max-age, live-max-age; store-hit header where applicable | Useful backend evidence, correctly exposed through CORS. F2 is downstream loss of that evidence. |
| Errors | Validation `400`; cancellation classification `499` / deadline `504`; upstream failures generally become `502`, retaining upstream status in the body | Frontend treats cancellation separately and retries transient failures. Retry pacing uses fixed ladders, not server `Retry-After`. |
| `POST /api/market-subscribe` | Client/session IDs and generation, selected coin/interval, trade coins, indicator intervals; pending/application/conflict outcomes | Strong per-client ownership and stale-intent fencing. Shared feed refs survive client churn and reconnect. |
| `GET /api/market-stream` | Downstream WebSocket with connection-scoped event dedupe; candle, quote, book, trades, and upstream state events | Dedicated market plane; reconnect/backoff and upstream-transition recovery exist. Downstream overflow closes the slow client, making loss observable through reconnection. |
| `POST /api/hl` | Compatibility/info proxy; candle reads also pass candle validation and shared passthrough machinery | Main chart client correctly uses the dedicated candle endpoint. Retain compatibility deliberately rather than introducing a second chart policy. |
| `POST /api/l2-snapshot` and streaming BBO/book | Book/quote inputs also feed the live line and projection | These are quote inputs, not exchange OHLC. Keep their semantics explicit, as F5 describes. |
| `POST /api/preload-hint` | Optional backend warm/preload boundary | Preparation path; does not certify active-chart freshness. |

The normal render path uses `setData` for snapshots/reconciliation and `update` for authoritative/projected live bars. Historical prepends restore fractional logical ranges. Coin/timeframe changes reuse the chart, recreate the main series, and retain pane layout. `chart.remove`, observer disconnects, event unsubscriptions, primitive detach hooks, and worker termination are present.

## Comparison with inspectable trading implementations

These are source/design comparisons, not claims about private exchange internals or measured competitor performance. The references have different versions and product scopes; none alone establishes production reliability.

| Reference | Verified pattern | What it means for PEZ |
| --- | --- | --- |
| TradingView official live-data example | Initial dataset followed by incremental series updates | PEZ follows the supported rendering split. Multiple full replacements for ordinary live ticks should remain exceptional. [Official live example](https://tradingview.github.io/lightweight-charts/tutorials/demos/realtime-updates). |
| TradingView official history example | Visible logical-range subscription drives additional historical loading | PEZ uses the appropriate hook and adds ownership/cancellation and fractional viewport restoration. Its recursive idle fill is more eager than the simple demo. [Official history example](https://tradingview.github.io/lightweight-charts/tutorials/demos/infinite-history). |
| TradingView v5 panes and primitives | Supported pane management and attached render extensions | PEZ's native CVD panes and primitive overlays fit the public extension architecture. Keep them rather than adding synchronization between separate chart instances. [Panes](https://tradingview.github.io/lightweight-charts/docs/panes), [primitives](https://tradingview.github.io/lightweight-charts/docs/plugins/series-primitives). |
| aggr | Historical service deduplicates identical URL requests and normalizes fetched/pending market points before chart consumption | PEZ's dedicated normalization and request dedupe are appropriate. Adopt the broader principle of an explicit normalized data boundary with coverage evidence; no need to copy aggr's exchange aggregation model. [Historical service source](https://raw.githubusercontent.com/Tucsky/aggr/master/src/services/historicalService.ts). |
| aggr library integration | Dependency pins a specific commit of a Lightweight Charts fork | Local library customization is not by itself evidence of poor engineering. PEZ's input-hash/replacement guards are useful; document and test the actual patched behavior. [aggr package manifest](https://raw.githubusercontent.com/Tucsky/aggr/master/package.json). |
| lightweight-charts-python | Separate full-data and incremental bar/tick operations; same-bucket ticks retain open, new tick-built bars start at the tick price | Useful semantic comparison for F5. Its inspected source uses older marker methods, so do not copy those API calls into PEZ v5. [Wrapper source](https://raw.githubusercontent.com/louisnw01/lightweight-charts-python/main/lightweight_charts/abstract.py). |
| OpenAlgo mobile | Documents a Flutter/WebView chart boundary, historical API input, timeframe selection, loading and retry controls; version is 4.2.1 | Useful product-integration reference, not a v5 API or latency benchmark. PEZ has more explicit candle verification machinery, but F2 shows it needs to reach the display boundary. [Implementation document](https://github.com/marketcalls/openalgo-mobile/blob/main/TRADINGVIEW_CHARTS_IMPLEMENTATION.md). |
| OakView | Documents a provider interface separating historical reads, subscriptions and chart UI | A useful modularization reference. The repository is archived, and its README mixes v5 claims with an obsolete `setMarkers` example; it is not a recommended replacement dependency. [Repository and provider contract](https://github.com/MalkinK/oakview). |

The largest professional-quality improvement is therefore an explicit series record containing bars, ownership, revision, verified coverage, and live freshness. A framework or chart-library replacement would not resolve F1–F4.

## Engineering improvements and tradeoffs

**Cold-read coalescing.** [passthroughCandleSnapshot](/Users/kevinwestlund/Desktop/pez_HL316/cmd/server/chart_candles.go:92) checks the store before entering the semaphore. It does not recheck after waiting or coalesce equivalent foreground misses across clients. Browser dedupe is per page and cannot solve this. Separate cold tabs can issue duplicate upstream requests despite the concurrency cap. Add a post-admission store recheck and cancellation-aware range/lane coalescing. This is a source-confirmed efficiency opportunity; no live rate-limit incident was reproduced.

**Measure the live mutation path separately from the render scheduler.** `bufferLiveChartCandle` immediately enters `bufferLiveCandleSync`; quote events also invoke projection immediately. The 16ms render scheduler does not batch all those library mutations. Canonical merges copy arrays, closed-candle selection scans history, and `ensureChart` can scan canvas contexts on live updates. Profile this at representative history lengths before choosing changes. Preserve canonical ingestion of every accepted event; coalesce only display work where semantics allow it. No FPS or CPU regression was established in this audit.

**Retain the build guards, strengthen their contract.** The production build changes style lookups, mark rendering, binary-search bounds, and coordinate comparators in the pinned minified library. SHA-256 and exact-target counts prevent silent patch drift. However, `docs/CHART.md` still describes only the style-lookup patch. Record all current patch targets, upstream reproduction cases, and removal criteria. Test the patched production graph in a browser at several DPRs, as the existing fixture intends. The stub sorts old updates into place and returns null for `barsInLogicalRange`, so it cannot establish real-library ordering, conflation, or history behavior.

**Update the runtime documentation.** Several file headers still state there is no mid-price projection while `market-price-runtime.js` projects it on every active price update. Also distinguish historical measurement claims in `docs/CHART.md` from currently reproducible checks. Retain prior evidence as dated evidence rather than interpreting it as a fresh pass.

## Acceptance order

1. Fix F1; verify actual native rows, canonical rows, and viewport identity at the cap for both event orders, including a history prepend during live traffic.
2. Fix F2/F3 together: carry series proof, make repair ranges explicit, and clear recovery only with covering verification or a declared retention outcome. Include stale resident responses and same-bucket reconnects.
3. Fix F4 with a sparse-market case and a deliberately missing traded minute. Prove that server repair becomes visible in the client.
4. Resolve F5's display contract and test actual native OHLC, not only canonical/debug copies.
5. Re-run isolated live/browser smoke in an environment that permits local listeners. Compare native closed candles against REST, inspect projected values separately, and exercise rapid coin/timeframe churn, sleep/wake, upstream down/up, historical navigation, resize, and multiple tabs.

Track selected-market request-to-first-paint and request-to-verified p50/p95 separately; also track setData/update ratios, repair duration/outcome, native/canonical mismatch count, duplicate upstream reads, and candle-store proof age. The current audit cannot supply live measurements for these.

## Evidence and reproduction

- [Machine-readable evidence](LIGHTWEIGHT_CHARTS_AUDIT_2026-10-23.json)
- `/private/tmp/pez-chart-audit-vitest.log`: 696 existing frontend tests.
- `/private/tmp/pez-chart-audit-go-targeted.jsonl`: fresh Go results, 49 test/subtest passes.
- `/private/tmp/pez-chart-audit-probes.log` and `/private/tmp/pez-chart-audit-gap-probe.log`: three temporary characterization tests.
- `/private/tmp/pez-chart-audit-service-probe.test.js` and `/private/tmp/pez-chart-audit-gap-probe.test.js`: saved probe sources; their relative imports assume their original service/stream test directories.
- Run `node /private/tmp/pez-chart-audit-reproduce.mjs` for the two standalone controller reproductions. Output is saved in `/private/tmp/pez-chart-audit-reproductions.json` and embedded in the evidence JSON.
- `/private/tmp/pez-chart-audit-store-fresh.log`: uncached broad store run blocked at a listener test.
- `/private/tmp/pez-chart-audit-live/summary.json` and `server.log`: isolated smoke limitation and unchanged-artifact evidence.

Focused frontend command:

```sh
npm --prefix web run test:run -- src/chart \
  src/services/__tests__/chart-candle-history.test.js \
  src/services/__tests__/candle-recovery.test.js \
  src/services/__tests__/chart-load-session.test.js \
  src/services/__tests__/chart-prefetch-ownership.test.js \
  src/state/__tests__/market-candles.test.js src/streams/__tests__
```

Fresh backend selection, using the installed Go 1.26.9 binary:

```sh
go test -mod=vendor -count=1 \
  -run 'TestServeChartInfoRequest|TestServeInfoRequest|TestMergeCandles|TestApplyWSCandle|TestChartCandleHydrate|TestCandleCompression|TestChartAndPrefetch|TestCandlePassthroughSem|TestMarketRecovery|TestAddPermanentCandleSubscriptions|TestRemovePermanentCandleSubscriptions' \
  -json ./cmd/server ./internal/infrastructure/candlecache ./internal/handlers/websocket
```
