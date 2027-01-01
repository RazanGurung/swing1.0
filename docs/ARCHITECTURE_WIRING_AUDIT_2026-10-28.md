# Codebase Architecture & Wiring Audit (2026-10-28)

Comprehensive audit of backend/frontend architecture, route/auth policy alignment, module dependency boundaries, and runtime stream wiring, followed by targeted repairs, release rebuild, isolated live smoke verification, and bundle/cache compaction.

## 1. Executive Summary & Measured Inventory

| Metric | Pre-Repair Baseline | Post-Repair Verified State |
| :--- | :--- | :--- |
| First-party production modules | `334` (`cmd`: `10`, `internal`: `92`, `pkg`: `2`, `web`: `230`) | `334` (`cmd`: `10`, `internal`: `92`, `pkg`: `2`, `web`: `230`) |
| First-party production lines | `92,300` | `92,308` |
| Test & fixture modules | `322` | `322` |
| Frontend static import cycles (`SCC > 1`) | `0` (`[]`) | `0` (`[]`) |
| Registered HTTP/WS operations (`cmd/server/main.go`) | `62` (`59` unique paths, `7` unreferenced `/api/copilot/*` aliases) | `55` (`52` unique paths, `0` unreferenced routes) |
| Unregistered frontend API paths | `0` (`[]`) | `0` (`[]`) |
| Unresolved backend handlers | `0` (`[]`) | `0` (`[]`) |
| Protected route policy parity (`api-route-policy.json` vs `setupRouter`) | `7` `/api/copilot/*` aliases bypassed `RequireAPIToken` | Exact `1:1` parity enforced by `TestSetupRouterProtectedRoutesMatchPolicy` |
| Reachable `web/dist` assets | `70` | `70` (`0` obsolete files, `2.6M` total including `.gz`/`.br` variants) |
| Signed release binary (`hyperliquid-server`) | `25M` | `25M` (`dd03b66ebe92e971e1062d1a77d464cf8fbe3f63e09f0dc6763d07abbb79f211`) |

## 2. Audit Findings & Implemented Repairs

### A1. Route & Auth Policy Wiring (`cmd/server/main.go`, `internal/middleware/api-route-policy.json`, `docs/API.md`)
- **Finding:** `cmd/server/main.go` registered 7 `/api/copilot/*` route aliases alongside `/api/jev/*`, whereas `internal/middleware/api-route-policy.json` only listed `/api/jev/*` in `protectedRoutes` and `loopbackRoutes`. As a result, `/api/copilot/*` had zero frontend callers (`operationsWithoutLiteralFrontendReferences: 7`) and bypassed `RequireAPIToken` when `API_AUTH_TOKEN` was configured.
- **Repair:** Removed the 7 unreferenced `/api/copilot/*` aliases from `cmd/server/main.go`, updated `docs/API.md` so `/api/jev/*` is the single documented HTTP route family (while keeping the `copilot_signal` WebSocket channel alias for compatibility), and added `TestSetupRouterProtectedRoutesMatchPolicy` in `cmd/server/architecture_repair_test.go` to enforce bidirectional parity between `setupRouter` and `middleware.ProtectedAPIRoutes()`.

### A2. Content-Security-Policy Offline Self-Containment (`internal/middleware/security.go`)
- **Finding:** `SecurityHeaders` in `internal/middleware/security.go` still included `https://fonts.googleapis.com` and `https://fonts.gstatic.com` in `script-src`, `style-src`, and `font-src` despite all UI fonts being self-hosted under `/fonts/Inter-*.woff2` and `/fonts/JetBrainsMono-*.woff2`.
- **Repair:** Restricted `script-src`, `style-src`, and `font-src` to `'self'` (with `'unsafe-inline'` on `style-src`) and added `TestSecurityHeadersCSPExcludesExternalFontCDNs` in `internal/middleware/security_test.go`.

### A3. Mainnet-Only Guard & Stale-Order Cache Deduplication (`internal/handlers/http/account_handler.go`)
- **Finding:** `GetAccount`, `GetFills`, and `GetActiveAssetData` rejected `mainnet: false` / `testnet: true` before upstream calls, but `OrderPreview` accepted a `Mainnet *bool` field without checking it. Additionally, `GetAccount` duplicated a 28-line stale-order cache fallback block across its error and empty-order branches.
- **Repair:** Extracted `requireMainnetOnly(c, mainnet, testnet)` in `internal/handlers/http/account_handler.go`, wired it into `OrderPreview` (`internal/handlers/http/account_network_repair_test.go`), and consolidated the `GetAccount` stale-order cache fallback into a single helper.

### A4. HTTP Service Error Status Classification (`internal/handlers/http/helpers.go`, `order_handler.go`, `account_handler.go`)
- **Finding:** Trading and account handlers (`CancelOrder`, `BulkCancel`, `PlaceTrigger`, `ModifyOrder`, `PlaceTwap`, `CancelTwap`, `CancelByCloid`, `BulkModifyOrders`, `ScheduleCancel`, `GetAccount`, `GetFills`, `ClosePosition`, `SetLeverage`, `UpdateMargin`, `OrderPreview`) returned blanket `500 Internal Server Error` on service errors instead of mapping rate-limit (`ErrRateLimitExceeded` -> `429`), validation (`ErrInvalidCoin`, `ErrInvalidSize`, `ErrInvalidPrivateKey`, `ErrInvalidPrivateKeyFormat`, `"TWAP duration must be"` -> `400`), and timeout (`context.DeadlineExceeded`/`context.Canceled` -> `504`) errors.
- **Repair:** Added `classifyServiceErrorStatus` and `respondServiceError` in `internal/handlers/http/helpers.go`, wired them across `account_handler.go` and `order_handler.go`, and added `TestPlaceTwapAndServiceErrorClassification` in `internal/handlers/http/trading_input_validation_test.go`.

### A5. Market-Hours Calendar Coverage Guard (`internal/services/market_hours_test.go`, `docs/FUTURE_WORK_2026-10-27.md`)
- **Finding:** `docs/FUTURE_WORK_2026-10-27.md` (`FW-01`) referenced a non-existent `internal/services/market_calendar.go` path and needed an automated test pinning the exact 2026 vs 2027 holiday coverage horizon per venue.
- **Repair:** Updated `docs/FUTURE_WORK_2026-10-27.md` to reference `internal/services/market_hours.go` and added `TestCalendarCoverageHorizonByVenue` in `internal/services/market_hours_test.go` verifying that `sse-cash` covers 2026 and fails closed in 2027 while all other 8 calendars cover both 2026 and 2027.

### A6. Frontend `market-ws.js` Dynamic-Import Race (`web/src/main.js`, `web/src/ui/tabs.js`, `web/src/ui/ticket-timeframe-runtime.js` — Closes `FW-03`)
- **Finding:** During isolated live smoke testing (`recovery_live_smoke.mjs`), rapid timeframe switching triggered `TypeError: Failed to fetch dynamically imported module: .../dist/chunks/market-ws-*.js`. Root cause: `web/src/main.js` already statically imported `subscribeMarket` and `cancelPendingRenders` from `./streams/market-ws.js`, yet `main.js` and `web/src/ui/tabs.js` still passed `() => import('../streams/market-ws.js')` into `configureMarketSession` and `createTimeframeSwitchRuntime`, and `ticket-timeframe-runtime.js` called `resolveMarketActions().then(...)` without a `.catch()`.
- **Repair:** Wired `loadMarketActions: () => ({ subscribeMarket, cancelPendingRenders })` synchronously in `web/src/main.js`, removed `import('../streams/market-ws.js')` and `import('../services/market-session.js')` from `web/src/ui/tabs.js` in favor of `ticket-timeframe-runtime.js`'s static `market-session.js` delegates (`cancelPendingMarketRenders`, `requestChartCandles`, `requestMarketSubscription`), and guarded `resolveMarketActions()` in `web/src/ui/ticket-timeframe-runtime.js`.

### A7. Stale Wallet-Comparison Revision Preservation (`web/src/services/whale-position-growth.js`, `web/src/services/__tests__/whale-position-sample.test.js`)
- **Finding:** In `normalizeWhalePositionGrowth` (`web/src/services/whale-position-growth.js`), when a coin's `sample` still had fresh per-wallet holdings (`exposureWallets > 0`) but the oldest verified comparison wallet aged past `90_000ms` (`now - raw.verifiedThroughMs > 90_000`), the early return `{ ...unavailable('stale'), sample: base.sample }` omitted `revision: raw.revision` (unlike `base` on line 26). When `scanner_live_smoke.mjs` withheld browser `trades` frames for 25s, `positionGrowth.revision` became `undefined` on that transition even though new `whalePositions` frames arrived.
- **Repair:** Preserved `revision: raw.revision` on the stale comparison return (`{ ...unavailable('stale'), revision: raw.revision, sample: base.sample }`) while keeping `isEligible: false` and `status: 'stale'`, and added a unit assertion in `web/src/services/__tests__/whale-position-sample.test.js`.

### A8. Background Rate-Limit Capacity Pre-Check (`internal/infrastructure/hlratelimit/limiter.go`, `internal/infrastructure/candlecache/budget.go`, `preloader.go`)
- **Finding:** Right after `/readyz`, startup metadata/liquidity preloads leave ~60 tokens in `hlratelimit`'s 200-token burst bucket — sufficient for `VisibleChart` (`reserve = 20`) and `Enrichment` (`reserve = 80`), but below `Background` (`reserve = 120`). Previously, a `95`-weight `Background` `1m` fetch deducted tokens from `candlecache`'s `weightBudget` and acquired `s.fetchSem` before blocking for `13.3s` inside `hlratelimit.Wait`, stalling `VisibleChart` (`BTC 5m`/`30m`) and `Enrichment` scanner repairs.
- **Repair:** Added `WaitForCapacity` and `HasCapacity` in `internal/infrastructure/hlratelimit/limiter.go` and wired them into `weightBudget.acquireWithPriority`, `weightBudget.reserveForConsumer`, and `Store.fetchRange` so `Background` callers wait for global `hlratelimit` headroom before deducting `candlecache` budget tokens or acquiring `fetchSem`, and priority lanes never yield to `Background` while `Background` lacks global limiter headroom.

### A9. Closed-Session `1m` Reference Persistence (`internal/services/mispricing.go`, `market_data_service.go`, `cmd/server/main.go`)
- **Finding:** Closed-session `1m` reference close prices (`s.mispricingRefs`) were stored only in memory, causing every server restart to re-fetch ~25 immutable `1m` session-close windows (`xyz:SMSN`, `xyz:JP225`, `xyz:KIOXIA`, etc.) at `t = 0s`.
- **Repair:** Added `SetMispricingReferencesFile` and atomic JSON persistence (`data/mispricing-refs.json`) in `internal/services/mispricing.go` and wired it in `cmd/server/main.go`.

### A10. Interval-Major Pinned Warm & Deepen Ordering (`internal/services/warmcoordinator/warmcoordinator.go`)
- **Finding:** `Coordinator.reconcile` iterated `pinned` coins coin-major (`for _, coin := range pinned { for _, interval := range c.d.CoreIntervals }`), allowing the first pinned coin with a cold `1m` series to trigger a `95`-weight `1m` sweep before other pinned coins checked `8h..5m`.
- **Repair:** Changed Tier 1 warm and Tier 4 deepen `pinned` loops in `internal/services/warmcoordinator/warmcoordinator.go` to iterate interval-major (`8h, 4h, 2h, 1h, 1d, 30m, 15m, 5m` across all pinned coins before `1m`).

### A11. Bounded Unfinalized Scanner Retries (`web/src/services/cvd-alert-monitor.js`, `web/src/services/rvwap-source-service.js`)
- **Finding:** When the initial startup `POST /api/cvd-scan` saw `finalized: false` while the backend verified the `1h` tail after snapshot restore, `cvd-alert-monitor.js` waited a full `60,000ms` (`DEFAULT_INTERVAL_MS`) before polling again, leaving scanner cards in `PROV` for up to 60s.
- **Repair:** Added bounded unfinalized retry scheduling (`[2000, 4000, 8000, 15000]`) in `web/src/services/cvd-alert-monitor.js` when any requested coin in a batch is unfinalized/pending, and updated `RVWAP_HYDRATION_MAX_CONCURRENCY` (`3 -> 4`) and `RVWAP_SCANNER_RETRY_DELAYS_MS` (`[1500, 3000, 6000, 15000, 30000]`) in `web/src/services/rvwap-source-service.js`.

## 3. Rebuild, Live Smoke Verification & Compaction

1. **Unit, Race & Static Analysis Suites:**
   - **Frontend (`vitest`):** `148` test files, `1,969` tests passed.
   - **Backend (`go test -race ./...` & `go vet ./...`):** All `21` Go packages passed race testing and `go vet`.
   - **Python & Node Harness Suites:** `166` Python tests (`scanner_validation`, `cvd_validation`, `price_projection`) and `24` Node harness tests (`scripts/lib/*.test.mjs`) passed.
2. **Isolated Live Smoke (`bash scripts/live_smoke.sh all` on port `5002`) & Live Startup Verification:**
   - `summary.json`: `"status": "passed"`, `"exitCode": 0`, all `11/11` gates passed (`harness-tests`, `web-tests`, `go-race`, `readiness`, `health`, `chart-history`, `recovery`, `chart`, `scanner`, `book`, `artifacts unchanged`).
   - `recovery`: `8/8` gates passed, `unexpectedErrors: 0`, `errors: []`.
   - `scanner`: `26/26` checks passed, including independent wallet updates while `41` browser trade frames were withheld (`independentFrames: 2`, `updatedCoins: ["BTC"]`), live wallet transition feed matching eligible source events (`transitionObservation: "observed"` for `2` BTC transitions, closing the live observation item in `FW-08`), background tab evaluation (`31/34` -> `34/34` ready), and visible candle proof (`540` rows).
   - Live terminal verification confirmed `warmcoordinator: initial warm pass complete in 0s`, `slotWaitMs: 0` across foreground/enrichment/background fetches, zero `visible_chart` slow-fetch warnings across interactive chart switches, and `0` upstream HTTP 429s.
3. **Compaction (`make compact`):**
   - Entry bundle `/dist/main-NLQTQQNS.js` (`96.7 KB` raw), stylesheet `/dist/styles-YBKAV3S4.css` (`105.3 KB` raw), `70` reachable assets in `web/dist` (`2.6M` total with `.gz` and `.br` variants), `0` obsolete bundles, `25M` signed `hyperliquid-server` binary, and all disposable caches/reports removed.
