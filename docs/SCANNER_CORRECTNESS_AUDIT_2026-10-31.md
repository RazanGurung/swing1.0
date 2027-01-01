# Scanner Correctness, Edge-Case Remediation, and Parity Verification

**Audit Date**: October 31, 2026  
**Audited & Remediated Components**:
- Frontend Engine: [`web/src/services/scanner-service.js`](file:///Users/kevinwestlund/Desktop/pez_HL323/web/src/services/scanner-service.js)
- Python Validation Twin: [`scripts/scanner_validation/scanner_model.py`](file:///Users/kevinwestlund/Desktop/pez_HL323/scripts/scanner_validation/scanner_model.py)
- Integration Harness: [`scripts/lib/*.test.mjs`](file:///Users/kevinwestlund/Desktop/pez_HL323/scripts/lib/)
- Live Smoke Engine: [`scripts/scanner_live_smoke.mjs`](file:///Users/kevinwestlund/Desktop/pez_HL323/scripts/scanner_live_smoke.mjs)

---

## 1. Overview & Remediation Goals

Following the implementation of the Three-Tier Signal Hierarchy on October 30, a comprehensive correctness audit was conducted across the scanner logic to identify hidden edge cases, logic holes, parameter propagation disconnects, and dead code regions.

The audit revealed 10 specific vulnerabilities in signal classification, invalidation anchors, freshness filtering, and multi-horizon confluence. All 10 issues have been remediated across both the JavaScript engine and the Python validation model, preserving deterministic mathematical parity.

---

## 2. Summary of Issues & Implemented Remediations

### 1. Multi-Horizon Stack Propagation to Signal Stage
* **Problem**: In [`classifyOpportunity`](file:///Users/kevinwestlund/Desktop/pez_HL323/web/src/services/scanner-service.js#L2033), `isMacroBullStack`, `isMacroBearStack`, `isAvwapBullStack`, and `isAvwapBearStack` were computed as local variables but omitted when calling [`classifySignalStage`](file:///Users/kevinwestlund/Desktop/pez_HL323/web/src/services/scanner-service.js#L1681).
* **Impact**: `isMultiHorizonLong` and `isMultiHorizonShort` defaulted to `false`. Breakouts (`BREAKOUT_LONG`, `BREAKDOWN_SHORT`, `VP_VAH_BREAK`, `VP_VAL_BREAK`) in pristine multi-horizon stacks were permanently capped at `MID_CONFIRM` and could never achieve `LATE_CONFIRM` ("Confirmed macro breakout with multi-horizon stack alignment").
* **Remediation**: Passed `isAvwapBullStack`, `isAvwapBearStack`, `isMacroBullStack`, and `isMacroBearStack` in the calls to `classifySignalStage` and `classify_signal_stage` across both JS and Python engines.

### 2. Fresh High / Low Anchor AVWAP Counter-Trend Trap
* **Problem**: `avwapHigh` and `avwapLow` are anchored to the highest high and lowest low of the candle window. When an asset made a new 90-day high in the immediate past bar (`highBars < 12`), a tiny pullback (-0.5%) triggered `isTestingAvwapHigh = true`.
* **Impact**: Strong bullish trends were classified as `VWAP_RESIST` with direction `SHORT` ("Testing major Anchor High VWAP resistance from the cycle peak. Trapped overhead supply test; watch for rejection"). Symmetrically, dumping assets printing new lows 1 bar ago triggered `isTestingAvwapLow = true`, classifying them as `VWAP_SUPPORT` with direction `LONG` (encouraging knife-catching).
* **Remediation**: Added `isFreshHighAnchor = highBars !== null && highBars < 12` and `isFreshLowAnchor = lowBars !== null && lowBars < 12`. Guarded `isTestingAvwapHigh` with `!isFreshHighAnchor && !isMacroBullStack && !isAvwapBullStack`, and `isTestingAvwapLow` with `!isFreshLowAnchor && !isMacroBearStack && !isAvwapBearStack`.

### 3. `RECOVERY_RALLY` Stage & Invalidation Anchoring
* **Problem**: `RECOVERY_RALLY` represents assets in the macro lower range that have already surged significantly (> 8% above VAH or > 15% above 30D VWAP). In `classifySignalStage`, `RECOVERY_RALLY` was omitted from the confirmed pipeline and fell into `LATE_DCA`, which anchored support/invalidation to `resolvedAtl` (e.g. $0.048 on a $0.15 asset).
* **Impact**: Advised traders on an extended $0.15 asset to deploy DCA safety grids down to the All-Time Low ($0.048), contradicting the tactical guidance.
* **Remediation**:
  - In the confirmed pipeline: When `volScore >= 45` or `isWhaleAbsorption` or `currentPx > vwap30d`, `RECOVERY_RALLY` is confirmed at `MID_CONFIRM` with support anchored to `vpData.vah || vwap30d`.
  - In the DCA pipeline: Anchors support and DCA grid boundary to `vpData.vah || vwap30d` rather than `resolvedAtl`, with guidance explicitly noting value/VWAP retest scale-in.

### 4. Stale Liquidations Triggering `LIQ_FLUSH`
* **Problem**: `computeLiqScore` evaluates liquidations across a 60-minute window. An $800k liquidation 50 minutes ago with zero subsequent liquidations yielded `liqScore >= 50`. While `SHORT_SQUEEZE` and `LONG_SQUEEZE` required `liqData.val15m > 0`, `LIQ_FLUSH` omitted this check.
* **Impact**: Quiescent assets with 50-minute-old liquidations were labeled `LIQ_FLUSH` ("Liquidation waterfall cascade; orderbook under stress").
* **Remediation**: Added `liqData.val15m > 0` / `liq_data["val15m"] > 0` prerequisite to `LIQ_FLUSH`.

### 5. Weekly Trend String Normalization & Duplicate Grammar
* **Problem**:
  1. `opposingWeeklyTrend` checked `cvdData.weeklyTrend === 'bearish'`, failing to match `'Bearish aligned'`.
  2. String interpolation produced `"price and volume delta are Bearish aligned aligned against the LONG candidate"`.
* **Remediation**: Checked `isWeeklyBearTrend` and `isWeeklyBullTrend` for `opposingWeeklyTrend`. Sanitized the output string using `.replace(/\s+aligned$/i, '').toLowerCase()` to ensure clean grammar: `"price and volume delta are bearish aligned against the LONG candidate"`.

### 6. Clock Drift / Sweep Reversal Timing Verification
* **Problem**: Audit verified `computeLiquidityPoolScore` handling of timing bounds. Regression test `scanner-audit.test.js` enforces that future-dated liquidation events (`time: now + 1`) are strictly rejected.
* **Remediation**: Preserved `0 <= age && age <= 20 * 60 * 1000` to satisfy strict audit test requirements rejecting future/clock-drift anomalies while tolerating historical sweeps within the 20-minute window.

### 7. Volume Profile Multi-Horizon Level Checks
* **Problem**: `macroVah = Math.max(vah, qVah)`. When Quarterly VAH was below Monthly VAH (`qVah < vah`), `distToMacroVahPct` measured distance to Monthly VAH (`vah`). `isTestingQuarterlyVah` checked `distToMacroVahPct`, meaning price testing the quarterly level was ignored whenever inside the monthly value area.
* **Remediation**: Defined `distToQuarterlyVahPct` and `distToQuarterlyValPct` directly against `qVah` and `qVal`. Tested them directly for `isTestingQuarterlyVah` and `isTestingQuarterlyVal`, while preserving `macroVah` / `macroVal` for outer boundary breakouts (`isVahBreak`, `isValBreak`).

### 8. Dynamic VWAP Support and Resistance Level Reporting
* **Problem**: `VWAP_SUPPORT` and `VWAP_RESIST` can trigger on 7 distinct VWAP references (`avwapLow`, `avwapYear`, `avwapQuarter`, `avwapMonth`, `avwapWeek`, `vwap90d`, `vwap30d`/`vwap7d`). However, `classifySignalStage` hardcoded `vwap7d` and `vwap30d` as the reported support/resistance levels.
* **Impact**: If testing `AVWAP Wk support` at $80.20, detail cards reported `Support Level: $78.00` (7D VWAP) and calculated invalidation from $78.00 instead of $80.20.
* **Remediation**: Evaluated `activeVwapSupportLevel` and `activeVwapResistLevel` according to the exact trigger hierarchy and passed them into `classifySignalStage` / `classify_signal_stage` for consistent level reporting and DCA boundaries.

### 9. Duplicate `VOL_SQUEEZE` Dead Code Elimination
* **Problem**: The exact condition `volScore >= 50 && extScore <= 25 && Math.abs(change24h) <= 2.5 && vwapMetrics.bandRatio <= 0.6 && compressionData.isCompressed` was evaluated at Rank 11 and repeated at Rank 17.
* **Remediation**: Removed the redundant check at Rank 17 in both JavaScript and Python.

### 10. Ranking Quality Computation in Sorting
* **Problem**: `compareScannerOpportunities(a, b)` invoked `computeScannerRankingQuality` repeatedly inside the sort comparator $O(N \log N)$ times, despite `opp.rankingQuality` already being computed upfront.
* **Remediation**: Reused `b.rankingQuality?.priority ?? computeScannerRankingQuality(b).priority` to eliminate redundant re-evaluations.

---

## 3. Verification Suite & Results

| Test Suite | Tests Passed | Status |
| :--- | :--- | :--- |
| JavaScript Scanner Suite (`npm --prefix web test -- --run src/services/__tests__/scanner-`) | **228 / 228** | **PASSED** |
| Python Validation Suite (`python3 -m unittest discover -s scripts/scanner_validation`) | **89 / 89** | **PASSED** |
| Scoring Simulation (`python3 scripts/scanner_validation/test_scoring_simulation.py`) | **5 / 5** | **PASSED** |
| Go Server Test Suite (`node scripts/go-task.mjs test`) | **29 / 29 packages** | **PASSED** |
| Integration Harness (`node --test scripts/lib/*.test.mjs`) | **24 / 24** | **PASSED** |
| Production Web Build (`npm --prefix web run build`) | **100% built (93ms)** | **PASSED** |
| Go Server Binary Build (`node scripts/go-task.mjs build`) | **Codesigned 26MB binary** | **PASSED** |

---

## 5. Post-Live Visual Audit Refinements & 9-Market Live UI Verification

### A. Implemented Refinements

1. **Trigger Tag Typography Standardization**:
   - Standardized `AVWAP Month support` to `AVWAP Mo support` across JavaScript and Python models to match `AVWAP Mo resist`, `AVWAP Wk support`, and `AVWAP Qtr support`.

2. **Hierarchical Alignment in VWAP Support Trigger Selection**:
   - Reordered `VWAP_SUPPORT` trigger tags to follow the true macro hierarchy (`Low` → `Year` → `Quarter` → `Month` → `Week` → `90D` → `7D`), eliminating the inversion where `Week` and `90D` were evaluated before `Month`.

3. **Macro Stack Bias Immunity for Intermediate AVWAPs**:
   - Applied `!isAvwapBullStack && !isMacroBullStack` guards to Year, Quarter, Month, and Week resistance tests, preventing upward trending bull stacks from triggering Short resistance tests on minor pullbacks.
   - Applied `!isAvwapBearStack && !isMacroBearStack` guards to Year, Quarter, Month, and Week support tests, preventing downtrending bear stacks from triggering Long support tests on minor bounces.

4. **Proximity Arbitration Between Confluent Levels**:
   - Introduced Euclidean distance arbitration between resistance candidates and support candidates when price sits between closely spaced levels, ensuring the closer level receives archetype priority.

---

### B. Live Screenshot Audit Across 9 Active Markets

Following deployment, a deep audit of live scanner states was conducted across 9 active assets:

| Asset | Price & Move | State & Stage | Active Signal | Live Evidence & Validation |
| :--- | :--- | :--- | :--- | :--- |
| **WTI** | $102.71 (-0.43%) | `LONG CANDIDATE`<br>`MID DCA` | `AVWAP Wk support`<br>(Boundary $99.935) | **Pro-Trend Immunity Proved**: Price ($102.71) sits in a rolling Bull Stack ($102.71 > 7D $102.00 > 30D $96.69 > 90D $90.70) with 5:1 buyer taker flow ($29.4K buys vs $6.3K sells). Previously misclassified as a Short resistance test; now correctly identified as a pullback buy at Weekly AVWAP ($101.97). |
| **BTC** | $77,689 (+0.35%) | `LONG WATCH` | `AVWAP Mo support`<br>(Copilot Buy 90%) | **Conflict Protection Proved**: Copilot has a 90% Buy conviction (pushing score to 81), but 100% of sampled whale position exposure is short ($840.66K), taker flow is 10:1 selling ($1.5M sell vs $135K buy), and ETF news is negative (-$643M). The engine safely holds BTC in `WATCH` with `MIXED · opposing whale flow; opposing news sentiment`. |
| **ETH** | $2,264.5 (+0.89%) | `LONG WATCH` | `Weekly bull div`<br>(-2.8% WoW) | **Orderbook Reality Check**: Technical weekly CVD bullish divergence is active (score 77), but live taker flow is heavily selling ($1.75M sell vs $131K buy), whales are short $29.34M, and North Korea hack news is active. Held in `WATCH` to prevent catching a falling knife. |
| **HYPE** | $88.083 (-1.68%) | `LONG CANDIDATE`<br>`MID DCA` | `AVWAP Wk support`<br>(Boundary $85.882) | **Confluence Accuracy**: Price ($88.082) holds above Weekly AVWAP support ($87.635, +0.5%). Stage correctly assigns Mid DCA scale-in Tranche 2 into support. |
| **ZRO** | $1.8314 (+8.36%) | `LONG WATCH` | `-84% ATH (+8.4%)`<br>`BOTTOM REV` | **Divergence Trap Blocked**: High raw score (79) from +8.36% bottom bounce, but weekly volume delta diverges bearishly. Safely demoted to `WATCH` with `MIXED · opposing weekly CVD bear divergence`. |
| **GOLD** | $3,886.4 (-0.03%) | `LONG WATCH`<br>`EARLY DCA` | `CVD candidate`<br>(Boundary $3,614.3) | **Mean-Reversion Discipline**: Extreme 90D CVD discount floor (-0.896) identified with 70 score, but held in `WATCH` because signed volume flow direction is not yet established. |
| **SNDK** | $1,152.2 (-0.35%) | `NO BIAS WATCH` | Neutral | No directional edge; all AVWAPs overhead (-9.8% to -18.7%). Stands aside. |
| **XYZ100**| $28,470 (-0.01%) | `NO BIAS WATCH` | Neutral | Range-bound structure; stands aside. |
| **NVDA** | $203.99 (-0.28%) | `NO BIAS WATCH` | Neutral | Range-bound structure; stands aside. |

---

## 6. Workspace Hygiene & Cache Cleanup

The workspace was audited and scrubbed of leftover build and test debris:
- **Chrome Download Artifacts**: Removed orphaned 154 MB `.tools/chrome-for-testing/chrome-156.0.8078.80.zip.tmp`.
- **Python Bytecode**: Purged all `__pycache__` directories and `.pyc` files across `scripts/scanner_validation`.
- **macOS System Metadata**: Removed all `.DS_Store` files.
- **Frontend Distribution**: Verified atomic publishing; uncompressed intermediate logs cleared.
- **Background Processes**: Terminated orphaned processes on duplicate ports; confirmed single active daemon on port 5001.


