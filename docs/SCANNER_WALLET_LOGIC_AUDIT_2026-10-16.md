# Scanner Wallet Tracking Logic & Read Consistency Audit — October 16, 2026

## Overview

A deep architectural and mathematical audit was performed on the scanner's wallet tracking logic across the Go backend (`internal/handlers/websocket/whale_positions.go`, `whale_position_sample.go`), frontend normalization and validation services (`web/src/services/whale-position-growth.js`, `whale-position-sample.js`), and scanner ranking and opportunity classification (`web/src/services/scanner-service.js`, `web/src/render/scanner.js`, `web/src/render/whale-wallets.js`).

The audit verified that wallet tracking operates consistently, stably, and without false directional claims. One presentation gap was identified and repaired: when opposing sampled whale positions demoted an opportunity to `WATCH`, the scanner badge and conflict list updated correctly, but `tacticalGuidance` lacked an explicit explanatory statement. A dedicated tactical guidance string was added and covered with regression tests.

---

## 1. How Wallet Balance and Position Holdings Are Tracked

### A. Tracked Whale Wallets (Market Participants)
1. **Quantity-Based Tracking (`szi`) Rather Than Account Equity:**
   - The scanner discovers large-trade participants (maker & taker from public prints $\ge \$100\text{K}$) and queries Hyperliquid's `clearinghouseState`.
   - It decodes `assetPositions[].position.szi` (the signed coin base quantity, e.g. BTC) rather than cash collateral (`totalRawUsd`) or account equity (`marginSummary.accountValue`).
   - **Rationale:** Cash deposits, withdrawals, and PnL fluctuations on other unrelated coins (e.g. ETH or SOL swings while scanning BTC) would otherwise fabricate false position changes.
2. **Price-Neutral Revaluation:**
   - Both initial ($b$) and final ($a$) position snapshots are valued with the **same latest mark price** ($p$):
     $$\text{longDelta} = (\max(a, 0) - \max(b, 0)) \times p$$
     $$\text{shortDelta} = (\max(-a, 0) - \max(-b, 0)) \times p$$
   - Price movements alone produce **zero** position growth.
3. **Decomposition of Additions vs. Reductions vs. Closes/Flips:**
   - Closing a short is recognized as a short reduction, **never** a long addition.
   - Flips cleanly reduce/close one side and open/add the other.
   - While display tables highlight individual additions $\ge \$50\text{K}$, **net side growth includes all sub-threshold reductions**. Multiple small position closes cannot make a contracting cohort appear as directional accumulation.
4. **Current Holdings & Concentration Display:**
   - The scanner detail exposes:
     - `Current holdings`: Aggregate exposure across all verified wallets (`Long $X · Short $Y`).
     - `Exposure coverage`: e.g. `10/10 wallets · READY`.
     - `Adding / Reducing` and `Opened / Closed / Flipped` counts.
     - `Largest addition share` and `Net without largest add` (verifying whether growth is broad or concentrated in a single wallet).
     - Inspectable address list with copyable hex addresses, signed before/after quantities, and UTC observation intervals.

### B. User's Own Connected Wallet
- The operator's personal connected wallet balance (`spotBalance`, `accountValue`, `availableMargin`) is maintained in `account-service.js` and `account-ui.js`.
- It governs ticket sizing, slider limits, and order risk. It intentionally **does not and must not** alter the scanner's market opportunity scores or ranking quality.

---

## 2. How Wallet Tracking Affects the Scanner Read

1. **Direction Qualification:**
   - A side qualifies for directional evidence if net growth is $\ge \$50\text{K}$ and at least one wallet had a $\ge \$50\text{K}$ addition on that side.
   - If one side exceeds the other by $> 25\%$, it becomes `long` or `short`; otherwise, it is classified as `mixed` or `none`.
2. **Asymmetric Conflict Guard (No Score Inflation):**
   - Matching growth (e.g. LONG setup + net LONG wallet growth) **does not** artificially pump the numeric composite score (0–100) or force an automatic promotion. This prevents a handful of prints from manipulating multi-factor quantitative scores.
   - The card displays an informative badge: `Sampled wallets net LONG growth`.
3. **Opposing Growth Forces `WATCH` State:**
   - When a setup is LONG but sampled whale wallets show qualifying net SHORT growth (or vice versa), `opposingPositions` triggers.
   - It registers `'opposing sampled whale position growth'` in `setupEvidence.conflicts` and sets `setupEvidence.hasConflict = true`.
   - In `computeScannerRankingQuality`, any active conflict demotes the opportunity from `candidate` (priority 4) to `watch` (priority 3).
   - The card displays: `MIXED · opposing sampled whale position growth · Sampled wallets net SHORT growth`.
4. **Fail-Closed Staleness Guards:**
   - Data older than 90 seconds, observation spans $< 30\text{s}$, or fewer than 2 snapshots fail closed as `stale` or `warming` without generating directional claims or false conflicts.

---

## 3. Implemented Fix: Tactical Guidance Explanation

In `web/src/services/scanner-service.js`, all other opposing signals (`opposingNews`, `opposingWeeklyCvd`, `opposingWeeklyTrend`, `hasJevFriction`, `opposingWhale`) appended explicit explanations to `tacticalGuidance`. We resolved the missing link: when `opposingPositions` is active, the scanner now appends explicit tactical context explaining the opposing net direction, dollar magnitude, and wallet count:

```javascript
if (opposingPositions && positionGrowth) {
  const oppDir = positionGrowth.direction.toUpperCase();
  const netUsd = positionGrowth.direction === 'long' ? positionGrowth.longNetUsd : positionGrowth.shortNetUsd;
  tacticalGuidance += ` Opposing sampled whale positions: net ${oppDir} growth (+$${fmtVol(netUsd)}) across ${positionGrowth.verifiedWallets} sampled wallets opposes the ${setupDirection.toUpperCase()} candidate. Directional confirmation is pending.`;
}
```

Regression coverage was added in `web/src/services/__tests__/whale-position-growth.test.js` to ensure this guidance is verified on every test run.

---

## 4. Verification & Release Status

| Suite | Status | Details |
|---|---|---|
| **Go Test Suite** | Passed | Whale position tracking, 441 signed-quantity conservation cases, sample tests, and fair polling |
| **Go Vet** | Passed | Clean across all internal packages |
| **Python Scanner Validation** | Passed | 85/85 tests passed (`scripts/scanner_validation`) |
| **Vitest Whale Tests** | Passed | 34/34 tests passed (`whale-position-growth`, `whale-position-sample`, `whale-wallets`, `whale-position-detail`) |
| **Vitest Scanner Tests** | Passed | 246/246 tests passed (`scanner-service`, `scanner-ranking`, `scanner-audit`, `scanner-repair`, `scanner-incremental`, `scanner-accuracy`, `scanner`, `scanner-background`) |
| **Production Build** | Clean | `make release`: vendored web build + codesigned `hyperliquid-server` binary |
| **Cache Cleanup** | Clean | `make clean-caches`: disposable Vite caches, `.DS_Store`, and `__pycache__` pruned |
