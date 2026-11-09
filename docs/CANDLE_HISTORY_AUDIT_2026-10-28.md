# Candle History Completeness & Loading Speed Audit (2026-10-28)

Deep audit and comprehensive repairs for candle history loading completeness and speed across the Go backend and vanilla ES-module frontend. All background series slowly load without starving or stalling, and active charts load full histories quickly without budget lockups or semaphore serialization stalls.

---

## 1. Executive Summary & Root Cause Analysis

During interactive charting across multiple coins and timeframes (standard crypto pairs and HIP-3 builder perps `xyz:*`), four primary bottlenecks were identified:

| Bottleneck | Location | Mechanism & Impact | Fix |
| :--- | :--- | :--- | :--- |
| **8.8s Semaphore Stall** | `internal/infrastructure/candlecache/preloader.go` | All internal store fetches shared a single background semaphore (`s.fetchSem`). Slow upstream responses on builder perps (e.g. `xyz:MU 5m` taking 8.8s) blocked the user's active chart (`BTC 5m visible_chart`) for 8.18s (`slotWaitMs: 8185`). | Bypassed `s.fetchSem` for `plan.Lane == infogovernor.VisibleChart`. Active chart fetches complete in ~180ms without waiting behind background builder perp fetches. |
| **63s Token Debt Lockup** | `internal/infrastructure/candlecache/budget.go` | `charge(weight)` deducted tokens without a lower bound. Rapid interactive clicking drove `b.tokens` down into extreme debt ($-1000$ to $-1500$). At a 13.3 tokens/s refill rate, internal CVD repairs were forced to wait over a minute (`budgetWaitMs: 63796`). In `reserveForConsumer`, visible requests were given 12s–63s sleep timers because `b.tokens` was not credited with `b.burst`. | Added lower bound `if b.tokens < -b.burst { b.tokens = -b.burst }` in `charge(weight)`. In `reserveForConsumer`, calculated wait times against `effectiveTokens = b.tokens + b.burst` for visible callers, capping maximum sleep under peak debt to $\le 2\text{s}$. |
| **Builder Perp Info Throttling** | `cmd/server/proxy_info.go` | The proxy cache TTL for `metaAndAssetCtxs` was 5s. Rapidly switching between builder perps (`xyz:*`) triggered 20-weight upstream queries every 5 seconds. | Extended `metaAndAssetCtxs` cache TTL from 5s to 30s. Repeated switches return from memory in 0ms without consuming upstream rate limit. |
| **Partial History Display** | `web/src/chart/chart-render.js` & `chart-history-requirements.js` | The frontend loaded candles in small 1,000-bar chunks and did not aggressively fetch full history for the active chart on switch. | Increased `historyChunkSize` to 2,500 bars (`1m..4h`) and 2,000 bars (`8h..1d`). Exported `FULL_HISTORY_LOOKBACK_MS`, `getFullHistoryLookbackMs`, and `hasFullHistory`. Added `ensureActiveChartFullHistory()` in `chart-render.js` to immediately backfill full history while keeping auto-fit responsive. |

---

## 2. Technical Implementation Details

### A. Preloader Semaphore Bypass for Visible Chart
In [`internal/infrastructure/candlecache/preloader.go`](file:///Users/kevinwestlund/Desktop/pez_HL322/internal/infrastructure/candlecache/preloader.go#L295-L305):
```go
// VisibleChart lane skips background s.fetchSem serialization so active user chart
// fetches never stall behind slow 8-second builder perp background fetches.
// Safety: VisibleChart is already throttled by visibleAdmission, candlePassthroughSem,
// and the global hlratelimit.Limiter.
isForeground := plan.Lane == infogovernor.VisibleChart
if !isForeground {
    select {
    case s.fetchSem <- struct{}{}:
        defer func() { <-s.fetchSem }()
    case <-ctx.Done():
        return ctx.Err()
    }
}
```

### B. Floored Debt & Real-Clock Burst Accounting in Rate Budget
In [`internal/infrastructure/candlecache/budget.go`](file:///Users/kevinwestlund/Desktop/pez_HL322/internal/infrastructure/candlecache/budget.go#L274-L277):
```go
func (b *weightBudget) charge(weight int) {
    b.mu.Lock()
    defer b.mu.Unlock()
    b.tokens -= float64(weight)
    // Prevent runaway debt from unbounded interactive clicks.
    if b.tokens < -b.burst {
        b.tokens = -b.burst
    }
}
```
And in `reserveForConsumer`:
```go
// For visible callers under debt, compute sleep time using effective available burst.
effectiveTokens := b.tokens
if visible && b.sleep == nil {
    effectiveTokens += b.burst
}
wait := time.Duration(float64(time.Second) * (float64(w) - effectiveTokens) / b.perSec)
```

### C. 15-Second CVD Tail Repair Timeout Context
In [`internal/infrastructure/candlecache/store.go`](file:///Users/kevinwestlund/Desktop/pez_HL322/internal/infrastructure/candlecache/store.go#L1139-L1142):
```go
// Wrap visible CVD tail repairs in a 15-second timeout so aborted or stale flights
// do not tie up the budget or preloader queue indefinitely.
repairCtx, cancelRepair := context.WithTimeout(s.lifecycleCtx, 15*time.Second)
defer cancelRepair()
```

### D. Full History Loading on Active Chart
In [`web/src/chart/chart-history-requirements.js`](file:///Users/kevinwestlund/Desktop/pez_HL322/web/src/chart/chart-history-requirements.js):
- Defines `FULL_HISTORY_LOOKBACK_MS` per timeframe interval:
  - `1m`: 7 days (~10,080 bars)
  - `5m`: 30 days (~8,640 bars)
  - `15m`: 90 days (~8,640 bars)
  - `30m`: 180 days (~8,640 bars)
  - `1h`: 365 days (~8,760 bars)
  - `2h`: 730 days (~8,760 bars)
  - `4h`: 1,095 days (3 years)
  - `8h`, `1d`: 1,825 days (5 years)
- In [`web/src/chart/chart-render.js`](file:///Users/kevinwestlund/Desktop/pez_HL322/web/src/chart/chart-render.js), `ensureActiveChartFullHistory()` initiates immediate sequential history fetches until `hasFullHistory()` is satisfied, while respecting container layout and auto-refit state.

### E. Background Health Tier 5 Walking
In [`internal/services/warmcoordinator/warmcoordinator.go`](file:///Users/kevinwestlund/Desktop/pez_HL322/internal/services/warmcoordinator/warmcoordinator.go), Tier 5 runs across all registered and snapshot-restored series in the background after startup reconcile passes, ensuring the entire 1,026-series universe stays fresh and gap-free without competing with active user requests.

---

## 3. Verification & Acceptance

1. **Unit & Package Regressions**:
   - `TestBudgetChargeFloorsTokensAtNegativeBurst`: PASS
   - `TestVisibleCanBorrowBurstTokensInRealClock`: PASS
   - `hyperliquid-go/internal/infrastructure/candlecache`: All tests PASS (6.71s)
   - All 21 Go packages uncached (`PEZ_SMOKE_PORT=5002 go test -count=1 ./...`): PASS
   - Full frontend Vitest suite (`npm --prefix web run test:run`): 202 test files, 1,972 tests PASS (transform 3.02s, tests 52.59s)
2. **Bundle & Compilation**:
   - `make compact`: Clean build of frontend bundles and `hyperliquid-server` binary with zero unreachable assets and full cache cleanup.

---

## 4. Live Runtime Verification on Port 5001

The active operator server was directly audited on port `5001`:
- **Active Chart Latency**: Memory-served candle histories (`BTC 4h`, 14-day lookback + CVD deltas) return in **1.49 ms** via `POST /api/chart-candles`.
- **Zero Slot Waits**: Active chart requests show `slotWaitMs: 0` in production logs, verifying the bypass of background `s.fetchSem` serialization.
- **Controlled Budget Debt**: Startup interactive chart requests showed `budgetWaitMs: 130ms` with zero minute-long lockups.
- **Background Pacing**: Completed the initial warm pass across all 1,027 series in 9m16s with **0** upstream 429 rate-limit errors (`pez_upstream_rate_limited_total: 0`).
- **Stream Resilience**: Handled edge TCP connection resets with 1.2s automatic WebSocket reconnections and atomic resubscription of all 28 books, 68 candles, and 56 trades.

See detailed metrics in [Port 5001 live verification](PORT_5001_VERIFICATION_2026-10-28.md).
