# Chart audit repairs — October 23, 2026

All five findings in [the audit](LIGHTWEIGHT_CHARTS_AUDIT_2026-10-23.md) are repaired and validated. The rebuilt release passed the full isolated test and live-smoke suite, including unchanged-artifact verification. [Repair plan](CHART_REPAIR_PLAN_2026-10-23.md).

## Changes

| Finding | Repair and regression evidence |
| --- | --- |
| F1: projection bypasses native eviction | Detect canonical appends independently of the projected native cursor. Rebuild and shift the fractional viewport when the retained prefix changes. Tests cover three successive rollovers in both orders, native row equality, and viewport shifts. The browser fixture now checks actual library `series.data()` too. |
| F2: lost verification evidence | A per-series proof cache survives row replacement and is evicted with history. Receipt and verification clocks are separate. Diagnostics, a container data attribute, and the chart-title tooltip expose status. Stale history paints immediately, then receives an owned bounded verification retry. Tests cover stale/unknown proof, clock skew, cache replacement, retry, and selection changes. |
| F3: unproven gap recovery | Send the gap boundary in milliseconds and expand the requested range to include it. Backend store hits must have covering proof through the repair target. Empty verified sparse ranges can complete recovery. A capped response narrows coverage and reports `truncatedBeforeMs`; unavailable retention is a separate outcome. HTTP/service/stream tests reject success based on tail advance alone. |
| F4: one missing minute ignored | Verify every noncontiguous exchange bucket, including one missing minute, using calendar-aware next-open calculations. Sparse gaps require proof rather than invented candles. Stream tests cover pending, verified, and unavailable outcomes. |
| F5: exchange open overwritten | Preserve the authoritative open. A new display-only bucket starts at its first quote; exchange OHLC replaces estimated open/extrema once available. Tests cover gap preservation and estimated-to-authoritative takeover. The browser fixture checks native OHLC. |

The passthrough rechecks the store after semaphore admission so queued requests can reuse completed reads. This does not claim full cross-client single-flight coalescing. Visible/prefetch lanes remain isolated; local repair metadata is stripped from the upstream request.

The forming close and its intrabar extrema still follow quotes as an intentional display policy, described in the chart-title tooltip. Canonical candles and closed-bar indicators remain exchange-owned.

## Single-pass full chart loading improvement

Following the audit repairs, chart loading was improved so that charts load fully on initial paint rather than painting partial history and then updating candle history in the background:
- **Unified Inline Lookback Completion**: In `chart-candle-service.js`, interactive chart requests extend history to `requiredLookbackMs` inline before issuing `applyCandles`. This eliminates the two-phase load where short history was painted and then `enrichActiveChart` subsequently expanded history and re-fit the viewport.
- **Suppressed Premature Stale Paints**: Stale/incomplete cached series no longer paint prematurely while network revalidation is in-flight, preventing the visual jump where cached bars are replaced moments later by fresh server data. Fresh caches continue to paint immediately (<2ms).
- **On-Demand Infinite History**: In `chart-render.js`, scrolling towards historical bars passes `{ continueFill: false }` to `ensureHistoricalCandles`, loading single chunks as the user scrolls rather than running a continuous recursive background loop.

## 1-Minute Chart & Live-Edge Full Loading Fix (October 23, 2026 Follow-Up)

Diagnosed and resolved the root cause of "no data on 1 minute chart" and "last chunk of candle history still loads after full chart loading":
- **Degraded Snapshot Stale Tail Servicing**: Restored series from disk snapshot (`degraded = true`) whose tails were days old were improperly accepted by `ServeChartInfoRequest` because `chartRead` bypassed `liveEdgeOK`. For 1m requests where `startTime` was after the stale snapshot's last candle, `copyRangeLocked` returned 0 candles (`[]`), which was served as `X-PEZ-Candle-Store: 1`, leaving the 1m chart completely blank. For other intervals (5m, 15m, 1h), it served old candles ending days ago, causing `syncActiveVerification` to run an authoritative repair 1 second later that loaded the current tail chunk after initial chart loading.
- **Strict Live-Edge Freshness Guard**:
  - In `store.go`, `chartServable` now requires `liveEdgeOK` (`chartServable := chartRead && !authReq && liveEdgeOK`). Stale degraded series decline live-edge queries and fall through to upstream Hyperliquid.
  - In `store.go`, `copyRangeLocked` returning 0 candles for a chart read (`chartRead && len(slice) == 0`) declines serving so upstream passthrough can fetch current exchange data.
  - In `cmd/server/chart_candles.go`, `serveStoredChartCandles` enforces that resident store hits for live-edge requests (`through >= now - 2m`) must have a verified tail within 2 minutes of `now`, and rejects any empty/short payloads (`<= 2` bytes or `[]`).
- **Full Current First & Viewport Infinite Preload Guard**:
  - Initial requests to `/api/chart-candles` now always return the full, current, verified candle series on first paint.
  - `candleProofStatus(proof)` evaluates to `'verified'`, preventing `syncActiveVerification` from scheduling delayed tail repairs that previously loaded the last chunk after chart loading.
  - In `chart-render.js`, `ensureHistoricalCandles` is suppressed during default overview/auto-fit (`if (!defaultAutoFitActive) return`), preventing automatic background infinite scroll fetches on initial load.
  - In `chart-candle-service.js`, an authoritative self-healing retry is scheduled if any active chart ever receives 0 candles.

## Live follow-up repairs

The first permitted run passed the full frontend and Go race suites, recovery, scanner, and order book. Its chart gate passed 560 checks and exposed three failures, preserved in `live-initial/chart.log`.

An authoritative refresh could supersede the initial deferred overlay fit after overlays changed the shared time axis, leaving the latest ETH bar outside the default overview. Verification snapshots now retain automatic overview fitting while overview mode is active. Explicit user navigation disables that behavior. Two regression tests cover automatic refitting and manual-range preservation.

Two zoom checks observed an actual authoritative closed-candle correction during the gesture. The harness now waits for settled indicator work and retries only when independently observed input signatures or snapshot/source revisions change. Derived-value or data-call changes alone still fail. Retries are bounded. A harness regression covers that distinction.

The frontend was rebuilt after these changes, and the entire isolated suite was rerun successfully.

## Final validation

| Check | Result |
| --- | --- |
| Full frontend suite | **1,919 passed; 198 files**. |
| Full fresh Go race suite | **1,049 test/subtest passes; 755 top-level tests; 22 packages**. No failures or races. |
| `go vet -mod=vendor ./...` | **Passed**. |
| Smoke harness tests | **13 passed**. |
| Readiness and health | **Passed**. |
| Live recovery | **8 gates passed**, including subscription retry, selection churn, upstream recovery, delayed-history merge, and downstream reconnect. |
| Live chart | **563 checks passed**, including **35 native rollover/exchange-gap checks across five DPRs**. No failures. |
| Live scanner | **26 checks passed**, including a 240-second foreground and 60-second background soak. |
| Live order book | **52 checks passed**. |
| Signed release | **Passed**; server signature verified. |
| Compression | **84 gzip/Brotli variants matched** their source assets. |
| Artifacts unchanged during full validation | **Passed**. |

Earlier sandbox-only attempts could not open listeners. Once the host accepted the permission prompt, the full suite above ran outside that restriction. Those earlier failures are historical evidence, not remaining acceptance limitations.

## Release, scope, and cleanup

- Current entry: `/dist/main-6OTN5VZX.js`; stylesheet: `/dist/styles-LVH2Y4JQ.css`.
- Server SHA-256: `53a6fde0470c1f0811a97d6dc6630625a0b71117cda0a4f81b01851176f28677`.
- The frontend and signed server were rebuilt; the follow-up changed only frontend/harness code, so the signed server remained current.
- All live gates used isolated runtime/browser state without copied trading credentials or bot state. No funded trading, deployment, or orders were performed.
- The smoke runner stopped its test server and removed its temporary runtime and Go cache. Task-owned source backups, browser scratch files, and test caches were cleaned. Production persistence, dependencies, the runnable release, and retained compatibility chunks were preserved.
- Source changes and regression tests remain in the workspace. There is no `.git` repository. Initial and final logs, the initial review patch, and source fingerprints are retained for review.

## Evidence and reproduction

[Machine-readable final evidence](CHART_REPAIR_2026-10-23.json). Final gates and immutable artifact hashes: `/private/tmp/pez-chart-repair-20261023/live-permitted/summary.json`. Initial live findings: `/private/tmp/pez-chart-repair-20261023/live-initial/`.

```sh
PATH=/Users/kevinwestlund/go/pkg/mod/golang.org/toolchain@v0.0.1-go1.26.9.darwin-arm64/bin:$PATH \
GOTOOLCHAIN=local PEZ_BROWSER_HEADLESS=1 \
PEZ_LIVE_REPORT_DIR=/private/tmp/pez-chart-repair-20261023/live-permitted \
bash scripts/live_smoke.sh all
```
