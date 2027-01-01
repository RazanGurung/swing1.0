# Codebase Review Repairs and Live Verification — October 15, 2026

All findings from the unbiased codebase review across Go backend services and the browser frontend are implemented. Automated verification, the signed production rebuild, dist bundle pruning, live smoke test suite, and the operator's live session on port 5001 are complete and verified.

## Implemented Behavior

| Reviewed Defect | Component | Implemented Resolution |
| :--- | :--- | :--- |
| **Protection slice sharing data race** | `internal/services/order_service_protection.go` | Applied copy-on-write `attachesCopy` when updating durable and active attaches on `protectionRequest` structs in `applyAttachAttempt`. |
| **Protection state wedging on order modification** | `internal/services/order_service_protection.go` | Re-resolved `oid = s.resolveProtectionOidLocked(key, oid)` after re-acquiring `protectMu` in `applyAttachAttempt` so that order modifications during network I/O correctly track the new order ID. |
| **Premature $10 min-notional rejection on standard perps** | `internal/infrastructure/exchange/hyperliquid_execution.go` | In `PlaceBulkOrders`, evaluated unadjusted `priceForSizing` rather than market-slippage adjusted `price` against the minimum open notional gate. |
| **Missing standard perpetual asset index cache warmup** | `internal/infrastructure/exchange/hyperliquid.go` | Populated `assetIndexCache` keys (`apiURL|coin|dex`) from `standardUniverse` alongside builder perps during `WarmUpForKey`, and consulted `getStandardMetaUniverse` when `dex == ""` and standard metadata is fresh. |
| **Stale order-drop race condition on wallet switch** | `web/src/services/wallet-service.js` | Reset `AppState.account.lastOrderRevision = 0` and `AppState.account.lastAccountFetch = 0` inside `resetAccountData()` to guarantee immediate re-fetching of orders on account switch. |
| **Order classification regex divergence** | `web/src/state/account-state-orders.js` | Aligned `inferOrderTpsl` regex with canonical account state by matching `/\bstop\b|\bsl\b/`. |
| **Unbounded/unrounded TP & SL placement inputs** | `web/src/services/trading-service.js` | Validated percentage bounds ($> 0$, rejecting short TP / long SL $\ge 100\%$ where price would invert), enforced positive price checks, and rounded trigger prices to the instrument's tick size via `roundPriceToTick(rawPx, coin)` before API dispatch and locked order registration. |
| **Stuck UI button state on partial position closes** | `web/src/services/trading-service.js` | Re-enabled button (`disabled = false`, original text restored) when a position close is partial (`fraction < 1.0`) or execution leaves a residual. |
| **Blind bot polling deactivation on start** | `web/src/services/bot.js` | Replaced unconditional `disableBotStatusPolling()` with `syncBotStatusFallbackPolling()`, preserving polling fallback if starting a bot without active WebSocket streaming. |
| **Worker projection task failure in dev/test** | `web/src/chart/indicator-worker-pool.js` | Bypassed worker thread when `!COMPILED_INDICATOR_WORKER_SCRIPT` is active, returning synchronous projections directly without unhandled message exceptions. |
| **Dangling overlay primitives on series recreation** | `web/src/chart/lightweight-chart.js` | Added missing `.detach()` calls on series recreation for `candleOverlay`, `sessionVwapOverlay`, `nySessionBreakoutOverlay`, and `whaleMarkersOverlay`. |
| **Duplicate color palette editor event listeners** | `web/src/ui/color-palette-ui.js` | Guarded `installEditorHandlers()` with `editorHandlersInstalled`, resetting on teardown to prevent event stacking. |

## Automated and Build Verification

| Check | Result | Details |
| :--- | :--- | :--- |
| **Frontend Test Suite** | **194 files / 1,878 tests passed** | Full Vitest suite run with zero failures |
| **Go Race Detector** | **Pass (0 data races)** | `go test -race -count=1 ./internal/services ./internal/infrastructure/exchange` |
| **Go Vet** | **Pass** | `go vet ./...` completed with zero warnings |
| **Production Build** | **Pass** | `make release` compiled `web/dist` in 105ms + 11ms and compiled/signed `hyperliquid-server` binary |
| **Dist Pruning** | **Pass** | `make prune-dist` pruned 26 superseded bundles (951 KB), leaving 42 reachable assets |

- Current production bundle entry: **`/dist/main-DDUU56R4.js`**
- Current stylesheet: **`/dist/styles-EZH3LTCU.css`**
- Release binary SHA-256: `e928b2ba9538a9157def7f810462b7b41888cdbe8a182511bf15577dee1ade33`

## Live Smoke Suite Verification

Executed `bash scripts/live_smoke.sh live` in an isolated runtime environment with zero credential leakage:

| Gate | Status | Details |
| :--- | :--- | :--- |
| `harness-tests` | **PASSED** | Node test harness and CDP session verification |
| `readiness` | **PASSED** | Validated `/readyz` endpoint and candle snapshot restoration |
| `health` | **PASSED** | Validated `/health` endpoint and upstream connectivity |
| `recovery` | **PASSED** | Tested WebSocket reconnect, sequence gaps, and recovery deduplication |
| `chart` | **PASSED** | Tested live multi-timeframe chart rendering (`5m` through `1d`) |
| `scanner` | **PASSED** | Tested 240s live scanner ranking and market ingestion |
| `book` | **PASSED** | Tested real-time orderbook DOM ladder rendering and flash feedback |
| `artifacts unchanged` | **PASSED** | Binary and bundled asset checksums verified before and after the run |

## Operator Session Live Verification (Port 5001)

The operator started the release via `start (Mac).command` on port 5001. Live inspection of the running instance confirms:

1. **Exchange & Feed Status**:
   - `api_healthy: true`, `ready: true`, status `ok`.
   - Market WebSocket connected with 135 upstream subscriptions active, 0 shed.
   - Bybit liquidation feed connected with **281/281 topics subscribed**, 0 rejected.
2. **Candle Store & Warmup**:
   - Restored 960 series from `data/candle-snapshot.json.gz` in 13.2s; promoted 543 extended lookbacks.
   - Startup chart readiness primed default 4h chart histories across all 68 startup markets with zero wait time.
   - Initial background warm coordinator pass completed smoothly in 1m16s.
   - Auto-saved snapshot version 2 (`data/candle-snapshot.json.gz`).
3. **Client Stream Navigation & Ref Counting**:
   - Browser client `a2c435af-ed30-4f94-b3ee-f66de0327cd3` connected over WebSocket.
   - Seamless navigation across standard perps (`BTC`, `STRK`, `ZEC`) and HIP-3 builder DEX pairs (`xyz:ZHIPU`).
   - Clean timeframe transitions (`4h`, `2h`, `1h`, `15m`, `1m`) with precise reference counting (`tradeCoins=17`, `tradeRefTotal=34`, `bookRef=1`, `candleRef=1`).
4. **Mutating Route Performance**:
   - `/api/dom-profile/reset` completed HTTP 200 in 76ms.
5. **Operating System Resources**:
   - 35 open file descriptors against limit 61,440.
   - 0 signed actions in flight.
