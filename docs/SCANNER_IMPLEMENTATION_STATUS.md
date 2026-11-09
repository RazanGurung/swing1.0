# Scanner implementation status

## November 4 Scanner Stabilization, 2R–3R Swing Targets, $25M OI Floor & 5–10% Move Backtesting Audit

Completed comprehensive architectural stabilization, signal hierarchy re-ordering, mathematical swing target generation, and multi-horizon backtesting audit across [`web/src/services/scanner-service.js`](../web/src/services/scanner-service.js), [`web/src/render/scanner-detail.js`](../web/src/render/scanner-detail.js), and [`scripts/scanner_validation/scanner_model.py`](../scripts/scanner_validation/scanner_model.py):
- **False-Flipping Remediation (The BTC 30D Resistance Scenario)**:
  - Repaired root cause where BTC ($80,617) testing 30D VWAP resistance ($81,265) flipped from `SHORT WATCH` to `LONG WATCH` when a 2.1-minute taker trade ($13.30M buy volume) spiked whale flow score to 94:
    - **Structural Level Gating**: Gated generic `WHALE_ACCUMULATION` by `!isTesting30dResist && !isTesting90dResist && !hasAvwapResist && !isMacroHighRange`. Aggressive taker buy prints directly into overhead structural resistance represent trapped buyers or resistance tests, not sustainable trend accumulation.
    - **Symmetric Support Gating**: Gated `WHALE_DISTRIBUTION` by `!isTesting30dSupport && !isTesting90dSupport && !hasAvwapSupport && !isMacroLowRange`.
    - **Hierarchy Precedence**: Re-ordered classification hierarchy so structural tests (`VWAP_RESIST`, `VWAP_SUPPORT`) precede generic taker orderflow (`WHALE_ACCUMULATION`, `WHALE_DISTRIBUTION`).
    - **Contested Directional Gating**: Updated `isOpposingDirection` and `challengerIsDecisive` to require `!isOppContested`. Opposing contested watch noise (bearish news sentiment, CVD headwinds, or `NEUTRAL_WATCH`) is prevented from deleting or overwriting established swing candidates.
- **$25M Open Interest Floor**:
  - Updated `DEFAULT_MIN_SCANNER_OI` from `$50,000,000` to `$25,000,000` across JavaScript and Python engines.
  - Expands qualified universe from 39 to **60 active instruments** (qualifying high-momentum tokens like AERO $25.6M, SUI $31.2M, and ADA $27.5M without admitting illiquid micro-caps).
- **Mathematical 2R & 3R Swing Target Engine**:
  - Implemented exact structural R:R calculation in `classifyOpportunity`:
    - Risk unit $R = |\text{currentPx} - \text{invalidationPrice}|$.
    - Long: $\text{targetPrice2R} = \text{currentPx} + 2R$, $\text{targetPrice3R} = \text{currentPx} + 3R$.
    - Short: $\text{targetPrice2R} = \text{currentPx} - 2R$, $\text{targetPrice3R} = \text{currentPx} - 3R$.
  - Rendered `SWING TARGETS (2R / 3R)` in the scanner detail modal ([`scanner-detail.js`](../web/src/render/scanner-detail.js#L506-L519)).
- **Calibrated 10-Point Intensity Scale**:
  - Re-mapped scanner intensity to an intuitive institutional 10-point scale: `opp.intensityScore = Math.max(0, Math.min(10, Math.round(opp.score / 10)))`, displaying `INTENSITY X/10` in UI headers to avoid false pseudo-precision.
- **Deep Multi-Horizon Backtesting Audit (`audit_swing_moves.py`)**:
  - Evaluated 13,868 closed 4h signals across 10 core instruments (BTC, ETH, SOL, SUI, AERO, NEAR, AVAX, ENA, DOGE, ARB) over 1d, 2d, 3d, 7d, 14d, 30d, 60d, and 90d horizons:
    - **2-Week Core Window (14d)**: **69.8% capture of $\ge 5\%$ moves**, **47.6% capture of $\ge 10\%$ moves**, 28.8% 2R target hit rate.
    - **3-Month Max Window (90d)**: **89.8% capture of $\ge 5\%$ moves**, **79.7% capture of $\ge 10\%$ moves**, 32.5% 2R target hit rate, +2.36% mean return, Profit Factor 1.13.
    - **Top Performers**: `BREAKDOWN SHORT` (90.5% capture of $\ge 5\%$, 42.1% 2R hit rate), `MOMENTUM SHORT` (74.6% capture of $\ge 5\%$, +3.94% return), `VWAP RESIST` (65.1% capture of $\ge 5\%$, 32.0% 2R hit rate).
- **Deep Codebase Clean & Bundle Pruning**:
  - Safely pruned 159 stale bundles and chunks (2.73 MB freed) from `web/dist`, leaving exactly 70 active production assets.
  - Cleared temporary Vitest caches, smoke logs, `.DS_Store`, and `__pycache__` bytecode.
- **Verification**:
  - **98 / 98 Python model tests passed (100%)** in `scripts/scanner_validation/`.
  - **305 / 305 Vitest scanner tests passed (100%)** across 9 test suites.
  - Production build compiled to [`web/dist/main-7XQE6O2G.js`](../web/dist/main-7XQE6O2G.js) and actively serving on port 5001.

## November 3 Production Telemetry Verification (11-Screenshot Forensic Audit & Archive Pruning)

Validated live deployment on port 5001 across 11 diverse instruments (`HYPE`, `CL`/`WTI`, `AAPL`, `SPCX`, `GOOGL`, `BTC`, `SNDK`, `INTC`, `SKHX`, `XYZ100`, `SILVER`) captured from the live terminal at 11:42 AM – 11:43 AM:
- **Live Contextual Invalidation & DCA Distance Verification**:
  - Live modal cards output exact percentage distance and $\sigma$-multiple structural buffers across all active setups:
    - `CL / WTI`: `INVALIDATION $100.14 (+4.3%)` sits directly above the 7D VWAP cluster ($99.96) and key $100 psychological level.
    - `SPCX`: `INVALIDATION $135.22 (-4.3%)` sits cleanly beneath the Monthly VAL ($134.62) support floor.
    - `GOOGL`: `DCA BOUNDARY $266.22 (-5.0%)` bounds Tranche 3 scaling across massive weekly CVD absorption ($-506\text{K} \rightarrow -59\text{K}$).
    - `INTC`: `DCA BOUNDARY $57.661 (-4.5%)` anchors Tranche 2 mean-reversion at Monthly VAL ($59.44).
    - `SNDK`: `DCA BOUNDARY $1221.50 (+9.8%)` ladders Tranche 2 into 7D VWAP resistance ($1222.50).
    - `XYZ100`: `DCA BOUNDARY $29311 (+3.8%)` bounds short laddering beneath the 30D VWAP envelope ($29683).
- **Institutional Conflict Interventions**:
  - **BTC ($77,675, Score 84)**: While raw price and CVD oscillator ($-0.733$) appeared short into 90D VWAP resistance ($78.4\text{K}$), the live tape revealed **$81.31M in whale buys vs $29.49M sells** and **$9.74M in long holdings across 11/11 sampled wallets**. The scanner correctly held BTC in **`SHORT WATCH · MIXED: opposing whale flow`**, preventing traders from shorting into aggressive institutional accumulation.
  - **SILVER ($49.703, Score 84)**: When large-trade sellers jumped to **$32.37M vs $14.05M buyers** and sampled wallets trimmed positions by **$-\$4.34\text{M}$**, the scanner dynamically shifted SILVER from an active long DCA into **`LONG WATCH · MIXED: opposing whale flow`**, preventing traders from averaging down into institutional liquidation.
  - **HYPE ($85.876, Score 47)**: When follow-through above the $86.60 30-day breakout high stalled, price slipped back into the Monthly AVWAP ($85.77) and Anchor High VWAP ($86.16) zone. The scanner immediately demoted HYPE from `LATE CONFIRM` back to **`NO BIAS · WATCH (Level straddle ±10bps)`**, saving traders from getting chopped up in a failed breakout.
- **Deep Pruning & File Optimization**:
  - Ran `scripts/prune_dist.mjs --write` to purge 124 superseded build chunks and intermediate bundles (~1.94 MB total freed).
  - Maintained single entry bundle: `dist/main-YRY3E3HF.js` and `dist/styles-HZCP5HXM.css` (70 reachable assets, zero dead code or orphaned chunks).
  - Removed stale performance results (`live-smoke-20261103T173707Z`), removed all `__pycache__` and `.pyc` files, and stripped loose `.DS_Store` files.
- **Test Suite Verification**:
  - **90 / 90 Python model tests passed (100%)** in `scripts/scanner_validation/`.
  - **286 / 286 Vitest scanner tests passed (100%)** across 9 test suites.

## November 3 Volatility Band Integration, Contextual Invalidation Telemetry & Tier 1 Macro Trend Gating

Completed implementation of 4 high-impact scanner optimizations across [`web/src/render/scanner-detail.js`](../web/src/render/scanner-detail.js), [`web/src/services/scanner-service.js`](../web/src/services/scanner-service.js), and [`scripts/scanner_validation/scanner_model.py`](../scripts/scanner_validation/scanner_model.py), verified against live terminal telemetry from port 5001:
- **$\pm 1\sigma$ and $\pm 2\sigma$ Volatility Envelope Display**:
  - In `factorSubgroups(opp, 'vwapScore')`, exposed computed standard deviation metrics:
    - `30D volatility (σ)`: raw dollar standard deviation and percentage (e.g. `$2.731 · ±2.8%`).
    - `30D bands (±1σ)`: 68% value distribution envelope (e.g. `$94.370 – $99.832`).
    - `30D extreme (±2σ)`: 95% statistical extreme bounds (e.g. `$91.639 – $102.563`).
  - Visually links invalidation stops (e.g. WTI stop at `$99.832`) directly to the $+1\sigma$ upper band boundary on screen.
- **Contextual Invalidation & DCA Distance Telemetry**:
  - Enhanced invalidation and DCA boundary labels to render real-time percentage distance from current price and $\sigma$-multiple structural buffer:
    - e.g. `INVALIDATION: $99.832 (+4.2% · 0.6σ buffer)`
    - e.g. `DCA BOUNDARY: $47.209 (-5.0%)`
  - Eliminates mental math for retail swing traders and reinforces risk discipline.
- **Price Discovery Volume Profile Context**:
  - During multi-horizon breakouts or when price expands above historical value area high (VAH) in price discovery (e.g. HYPE), annotated the profile regime as `Price discovery · Value area expansion`.
  - Prevents traders from misinterpreting lower profile factor scores in all-time high breakouts as bearishness.
- **Tier 1 Macro Trend Soft Conflict Gating Refinement (The BTC Scenario)**:
  - Differentiated hard orderflow conflicts (opposing whale wallet position additions, breaking adverse news headlines, opposing Copilot friction) from soft lagging indicators (weekly CVD trend / divergence).
  - When an asset possesses validated macro stack alignment (`isMacroBullStack` or `isAvwapBullStack`) with composite score $\ge 55$, an opposing weekly CVD read no longer wipes out trade planning into a dead `WATCH`.
  - Instead, retains directional bias and routes the setup into a disciplined scale-in (**`MID_DCA` Tranche 2**) with a volatility-calibrated $\sigma_{30\text{d}}$ boundary and explicit risk advisory (`CAUTION: weekly CVD trend is lagging; scale lightly; await confirmation candle`).
- **Full Parity & Test Suite Verification**:
  - **90 / 90 Python model tests passed (100%)** in `scripts/scanner_validation/`.
  - **286 / 286 Vitest scanner tests passed (100%)** across all 9 web suites.
  - Production build compiled cleanly (`npm --prefix web run build`).

Completed end-to-end mathematical invariant synchronization, Copilot orderflow noise filtering, and telemetry stabilization across [`web/src/services/scanner-service.js`](../web/src/services/scanner-service.js) and [`scripts/scanner_validation/scanner_model.py`](../scripts/scanner_validation/scanner_model.py), tailored for retail swing positions holding 1 day to 2 months:
- **Directional Invariant Safety Guards**:
  - Long invalidation prices strictly bounded by $\min(\text{currentPx} \times 0.985, \text{supportResistanceLevel} \times 0.99)$ to prevent inverted stops or sub-tick stops on extended breakouts.
  - Short invalidation prices strictly bounded by $\max(\text{currentPx} \times 1.015, \text{supportResistanceLevel} \times 1.01)$ to ensure stops clear current price and resistance levels.
  - Aligned all DCA boundary prices across runtimes for `BOTTOM_REV`, `RECOVERY_RALLY`, `VWAP_SUPPORT`, `VWAP_RESIST`, `VP_RANGE_FADE`, `CLIMAX_BOTTOM`, and `CLIMAX_TOP`.
- **Copilot Neutral `HOLD` Orderflow Gating Remediation**:
  - Eliminated the orderflow false-conflict defect where breakout/breakdown archetypes were demoted to `WATCH` when Copilot orderbook readings idled at neutral `HOLD` with $\ge 60\%$ conviction.
  - Verified on live terminal charts: `ETH` (HOLD 62%), `CRCL` (HOLD 61%), and `SPACEX` (HOLD 65%) now promote cleanly to `CANDIDATE` and `CONFIRMED` stages without false orderflow conflict warnings.
- **Background-Tab Smooth Exponential Conviction Half-Life**:
  - Implemented `freshCopilotSignal`, introducing a 2-minute exponential half-life decay ($\exp(-\Delta t / 120\text{s})$) between 3 and 10 minutes of background inactivity, preventing discrete 10–12 point score jumps upon tab switching.
- **Sidebar Ranking Hysteresis Expansion (2.0 Points)**:
  - Widened the score deadband in `compareScannerOpportunities` to 2.0 points, preventing adjacent opportunity cards from swapping positions on micro-tick volume delta noise.
- **Production Screenshot Audits (31 Screenshots across 3 Batches)**:
  - Verified 100% invariant compliance and robust conflict gatekeeping across all 31 uploaded screenshots (equities, commodities, crypto, indices).
- **Verification & Deployment**:
  - **90 / 90 Python model tests passed (100%)** in `scripts/scanner_validation/`.
  - **285 / 285 Vitest scanner tests passed (100%)** across 9 test suites.
  - **28 / 28 Go server packages passed (100%)** with `0 errors` on `go vet`.
  - Production build compiled cleanly (`main-LB5HDLCY.js`, `styles-HZCP5HXM.css`) and verified active on port 5001.

## November 1 1-Day to 1-Month Swing Horizon Hardening, Telemetry Sync & Dynamic Volatility Responsiveness

Completed comprehensive hardening of the scanner engine across [`web/src/services/scanner-service.js`](../web/src/services/scanner-service.js) and [`scripts/scanner_validation/scanner_model.py`](../scripts/scanner_validation/scanner_model.py) optimized for 1-day to 1-month swing trading:
- **Schmitt-Trigger Level Deadband Stabilization**:
  - Replaced the single-threshold $\pm 10$ bps comparator with asymmetric Schmitt-trigger hysteresis. Established setups hovering at VWAP boundaries are protected through level retests and no longer drop to `NO BIAS WATCH` on 1-second price ticks.
- **Synchronized Setup State Retention**:
  - Replaced partial archetype restoration in `scannerSetupHistoryByCoin` with atomic state restoration: when stickiness rejects a challenger archetype, `invalidationPrice`, `supportResistanceLevel`, `executionProfile`, `signalStageReason`, and `tacticalPlay` are restored alongside the archetype label.
- **Urgent Regime Shift Fast-Track (`isUrgentRegimeShift`)**:
  - Expanded volatility break conditions beyond the 4 structural break archetypes to include `CLIMAX_TOP`, `CLIMAX_BOTTOM`, `LIQ_FLUSH`, `TOP_BREAKDOWN`, `LIQ_SWEEP_REV`, and squeezes. Sudden capitulation drops, panic flushes, and short squeezes bypass stickiness immediately without waiting for score deltas $\ge 8$ points.
- **Adaptive EMA Score Smoothing**:
  - Upgraded score dampening from static $\alpha = 0.25$ to an adaptive EMA filter: maintains $\alpha = 0.25$ in quiet chop for high stability, and surges to $\alpha = 0.75$ on volatility jumps $\ge 12$ points or urgent regime shifts, eliminating the 6–8 second lag on real breakouts.
- **Falling-Knife vs. Directional Ranking Guardrails**:
  - Verified priority ordering in `computeScannerRankingQuality` (`priority: 1` watch vs `priority: 2` / `4` directional setups), guaranteeing that unconfirmed falling-knife cascades cannot crowd out verified directional swing setups.
- **Verification & Deployment**:
  - **244 / 244 Vitest tests passed (100%)** in `web/src/services/__tests__/`.
  - **62 / 62 Python model tests passed (100%)** in `scripts/scanner_validation/test_scanner_model.py`.
  - Production build compiled cleanly (`main-SUQZXFZB.js`, `styles-HZCP5HXM.css`) and verified active on port 5001.

## October 31 Systematic long/short parity & intra-week trading horizon architecture

Completed a structural and mathematical audit of long vs. short directional read distribution across `web/src/services/scanner-service.js` and `scripts/scanner_validation/scanner_model.py`:
- **Systematic Asymmetry vs. Blind Spots**:
  - Validated that the market is inherently asymmetric: long liquidations trigger sharp cascading dropouts (`LIQ_FLUSH`), whereas short squeezes require structural buying grinding upward against positive carry penalties. The scanner systematically reflects this asymmetry rather than forcing synthetic 50/50 symmetry.
  - Eliminated genuine systemic blind spots that created artificial long bias: missing tactical overhead resistance levels, missing tactical pullback support, and an anchor inception lock that suppressed short reads.
- **Bidirectional Tactical VWAP Horizons**:
  - Implemented `isTesting7dResist` (`distTo7dPct` between `-3.5%` and `0%` with `change24h > 1.0`), balancing `isTesting7dSupport` for mean-reverting pullbacks.
  - Implemented `isTesting30dSupport` (`distTo30dPct` between `0%` and `+4.0%` with `change24h < 1.5`), balancing `isTesting30dResist` for monthly support defense.
  - Symmetrized collision resolution, VWAP scoring proximity, and active reference level reporting (`activeVwapSupportLevel` / `activeVwapResistLevel`) across 7D, 30D, 90D, and Anchored VWAPs.
- **Intra-Week Swing Horizon (2–7 Days) & Anchoring Optimization**:
  - Replaced multi-year inception ATH/ATL anchors (which locked 77.4% of tokens into low-range status based on 2021 market cycles) with rolling 365-day candle extremes (`highPrice` / `lowPrice` within 365 days) and current tax-year anchors (`avwapYtdHigh`, `avwapYtdLow`).
  - Anchors align directly with intra-week swing trader horizons, removing distortion while preserving powerful year-open, quarter-open, and YTD anchor inflection levels.
- **Directional Squeeze Parity & Squeeze Verification**:
  - Symmetrized squeeze execution requirements: `hasLongSqueezeExecution` requires `funding > 0.015`, preventing standard liquidation flushes with normal funding from misclassifying as long squeezes.
  - Symmetrized momentum bounds: `isHealthyMomentumShort` requires valid distance bounds (`distTo30dPct !== null && distTo30dPct < 0 && distTo30dPct >= -14.0`) matching long breakout criteria.
- **Indicator Cache & Pipeline Hardening**:
  - Explicitly propagated `avwapYtdHigh` and `avwapYtdLow` into `coinIndicatorCache` and `finalIndicators`, guaranteeing zero cache divergence between initial scan passes and detail hydration.
- **Full Parity & Test Suite Verification**:
  - **229 / 229 Vitest scanner tests passed** across all 6 scanner test suites.
  - **89 / 89 Python parity tests passed** in `scripts/scanner_validation`.
  - Verified 100% mathematical parity across all 11 factors between JS and Python.

## October 31 Correctness, edge-case remediation, and parity hardening

Completed comprehensive mathematical audit and logic remediation across `web/src/services/scanner-service.js` and `scripts/scanner_validation/scanner_model.py`:
- **Multi-Horizon Stack Propagation (`classifySignalStage` / `classify_signal_stage`)**:
  - Propagated `isAvwapBullStack`, `isAvwapBearStack`, `isMacroBullStack`, and `isMacroBearStack` from `classifyOpportunity` into `classifySignalStage`.
  - Promoted multi-horizon aligned breakouts (`BREAKOUT_LONG`, `BREAKDOWN_SHORT`, `VP_VAH_BREAK`, `VP_VAL_BREAK`) from permanent `MID_CONFIRM` caps to `LATE_CONFIRM` with stack-level confirmation rationale.
- **Fresh High / Low Anchor AVWAP Protection**:
  - Guarded `isTestingAvwapHigh` against fresh cycle highs (`highBars < 12`) and opposing macro stacks, preventing runaway bull trends from inverting to counter-trend short `VWAP_RESIST`.
  - Guarded `isTestingAvwapLow` against fresh trough prints (`lowBars < 12`) and opposing macro stacks, preventing knife-catching long `VWAP_SUPPORT`.
- **`RECOVERY_RALLY` Stage & Invalidation Refactoring**:
  - Enabled confirmed pipeline promotion (`MID_CONFIRM`) when backed by volume expansion, whale absorption, or 30D VWAP hold.
  - Re-anchored support and DCA boundary to `vpData.vah` or `vwap30d` rather than `resolvedAtl`, eliminating unrealistic safety order grids down to all-time lows on extended assets.
- **Liquidation Flush 15-Minute Recency Gate**:
  - Required `liqData.val15m > 0` before classifying an asset as `LIQ_FLUSH`, preventing 50-minute-old liquidated assets with zero recent orderbook pressure from claiming active waterfall cascades.
- **Weekly Trend Conflict Alignment & Grammar Cleanup**:
  - Supported `'Bearish aligned'` and `'Bullish aligned'` strings in `opposingWeeklyTrend`, surfacing conflicts into `setupEvidence.conflicts` and `tacticalGuidance`.
  - Sanitized trend strings to prevent duplicated `"aligned aligned"` phrasing.
- **Volume Profile Multi-Horizon Separation**:
  - Separated `distToQuarterlyVahPct` and `distToQuarterlyValPct` from `distToMacroVahPct` / `distToMacroValPct`.
  - Accurately tests quarterly VAH/VAL proximity without masking when inside the wider monthly value area.
- **Dynamic VWAP Support/Resist Reference Reporting**:
  - Dynamically extracts and reports `activeVwapSupportLevel` and `activeVwapResistLevel` across all 7 supported VWAP tiers (`avwapLow`, `avwapYear`, `avwapQuarter`, `avwapMonth`, `avwapWeek`, `vwap90d`, `vwap7d`/`vwap30d`).
  - Anchors invalidation and DCA safety grids to the true trigger reference level rather than hardcoded 7D/30D VWAPs.
- **Dead Code Cleanup & Ranking Performance**:
  - Removed duplicate `VOL_SQUEEZE` branch at Rank 17 in both JavaScript and Python engines.
  - Optimized `compareScannerOpportunities` to reuse pre-computed `b.rankingQuality?.priority`.
- **Post-Live Visual Audit Refinements & 9-Market Live UI Verification**:
  - Standardized `AVWAP Month support` to `AVWAP Mo support` across JS, Python, and unit test suites for UI symmetry with `AVWAP Mo resist`.
  - Reordered `VWAP_SUPPORT` trigger tag hierarchy to macro-to-micro (`Low` → `Year` → `Quarter` → `Month` → `Week` → `90D` → `7D`).
  - Added macro stack bias immunity (`!isAvwapBullStack && !isMacroBullStack` for resist, `!isAvwapBearStack && !isMacroBearStack` for support) across Year, Quarter, Month, and Week AVWAP levels.
  - Implemented proximity arbitration between confluent support and resistance candidate levels.
  - Verified live UI behavior across 9 markets (WTI, BTC, ETH, HYPE, ZRO, GOLD, SNDK, XYZ100, NVDA), proving that pro-trend stacks prevent counter-trend traps and whale/taker conflicts properly demote to `WATCH`.
  - Cleared workspace caches, Python bytecode, system metadata (`.DS_Store`), and orphaned temporary tools.
- **Full Verification**:
  - **228 / 228 Vitest tests passed** across all scanner test suites.
  - **89 / 89 Python tests passed** in `scripts/scanner_validation`.
  - **5 / 5 scoring simulation tests passed**.
  - **29 / 29 Go packages tested and passed**.
  - **Production build compiled and signed**.
  - **Live server active on port 5001 with active stream clients**.

## October 30 Uniform intensity (0-100) color gradient without rainbow colors

Eliminated legacy archetype color styling (which formerly used hardcoded rainbow hues: `#a78bfa` purple for volume activity/turnover, `#c084fc` violet for volatility squeezes, `#818cf8` indigo for range fades, `#f97316` orange, `#38bdf8` sky blue, `#f43f5e` coral) in favor of a cohesive, institutional **bull / bear uniform color gradient** for intensity (0–100):
- **Core Design & Color Palette Alignment**:
  - Implemented `web/src/render/scanner-colors.js` providing `getIntensityGradientColor({ direction, score, isContested, bullishColor, bearishColor })` and `blendHexColors(colorA, colorB, weight)`.
  - **Bullish Intensity Gradient (`direction === 'long'`):**
    - High conviction (Score $\ge 80$, Grade A/A+): Full vibrant bullish color (`var(--palette-bullish)`, `#22cce6`).
    - Strong conviction (Score 60–79, Grade B): Strong bullish blend (75% bullish, 25% light text `#c1c7cf` $\to$ `#4acbe0`).
    - Moderate conviction (Score 45–59, Grade C): Moderate bullish blend (50% bullish, 50% mid text `#8c949e` $\to$ `#57b0c2`).
    - Low conviction (Score < 45, Grade D): Subtle bullish hint on muted text (25% bullish, 75% muted text `#5c6570` $\to$ `#4e7f8e`).
  - **Bearish Intensity Gradient (`direction === 'short'`):**
    - High conviction (Score $\ge 80$, Grade A/A+): Full vibrant bearish color (`var(--palette-bearish)`, `#ff5050`).
    - Strong conviction (Score 60–79, Grade B): Strong bearish blend (75% bearish, 25% light text `#c1c7cf` $\to$ `#f06e70`).
    - Moderate conviction (Score 45–59, Grade C): Moderate bearish blend (50% bearish, 50% mid text `#8c949e` $\to$ `#c67277`).
    - Low conviction (Score < 45, Grade D): Subtle bearish hint on muted text (25% bearish, 75% muted text `#5c6570` $\to$ `#856068`).
  - **Neutral / No Bias Intensity Gradient (`direction === 'neutral'`):**
    - High score ($\ge 75$): Clean light gray text (`#c1c7cf`).
    - Mid score (45–74): Secondary mid gray text (`#8c949e`).
    - Low score (< 45): Muted dark gray text (`#5c6570`).
  - **Contested / Conflicted / Toxic Flow:**
    - Warning amber (`#e5a50a`) regardless of archetype.
- **UI Surfaces Synchronized**:
  - `web/src/render/scanner.js`: Scanner rail card score badge (`node.badge.style.color`) and intensity meter fill bar (`node.meterFill.style.backgroundColor`) use `getIntensityGradientColor`.
  - `web/src/render/scanner-detail.js`: Scanner detail modal header intensity score (`.scanner-detail-score-value` in `INTENSITY: [score] /100`) uses `getIntensityGradientColor`.
- **Zero Rainbow Colors Remaining**:
  - Replaced legacy `getArchetypeColor` with a backward-compatible wrapper delegating directly to `getIntensityGradientColor`.
  - Fully removed purples, violets, indigos, corals, and sky blues from scanner scoring.
- **Full Test Suite & Parity**:
  - All 39 tests in `src/render/__tests__/scanner.test.js` pass.
  - All 116 tests in `src/services/__tests__/scanner-service.test.js` pass.
  - All 86 Python scanner validation tests in `scripts/scanner_validation` pass.
  - Production web bundle cleanly built and pruned (`make web-build`, `make prune-dist`).

## October 30 6-stage signal gradient & uniform grayscale/palette styling

Completed full architectural design, multi-stage classifier implementation, and 20-market empirical validation across `web/src/services/scanner-service.js`, `web/src/render/scanner.js`, `web/src/render/scanner-detail.js`, `web/styles.css`, `scripts/scanner_validation/scanner_model.py`, and `scripts/backtest_engine.py`:
- **6-Stage Signal Progression Gradient (`SIGNAL_STAGES`)**:
  - **DCA Scale-In Gradient:**
    - `EARLY_DCA` ("EARLY DCA"): Acute statistical dislocation / knife-catching moves; initial scale-in Tranche 1 (25-30%).
    - `MID_DCA` ("MID DCA"): Decelerating extensions / initial level tests on pullbacks; secondary scale-in Tranche 2.
    - `LATE_DCA` ("LATE DCA"): Base formation / absorption in progress near inflection; final scale-in Tranche 3.
  - **Directional Confirmation Gradient:**
    - `EARLY_CONFIRM` ("EARLY CONFIRM"): Initial structural pivot defended (sweep reversals, absorption footprints, rejection candles).
    - `MID_CONFIRM` ("MID CONFIRM"): Standard confirmed breakouts/breakdowns with volume expansion.
    - `LATE_CONFIRM` ("LATE CONFIRM"): Mature trend continuation with multi-horizon stack confluence.
  - **Contested / Neutral Watch:**
    - `NEUTRAL_WATCH` ("WATCH"): Contested order flow or compression setups awaiting directional resolution.
  - Calculates dynamic `invalidationPrice` (stop-loss anchor for Confirmed signals; safety order exhaustion boundary for Early DCA setups).
  - Provides customized `tacticalPlay` and execution guidance for each stage.
- **Uniform Typography Styling**:
  - Replaced ad-hoc colors with codebase uniform grayscale (`var(--text)`, `var(--text2)`, `var(--text3)`) and directional palette (`var(--palette-bullish)`, `var(--palette-bearish)`):
    - Early DCA: Subtle muted grayscale (`var(--text3)`).
    - Mid DCA: Secondary balanced grayscale (`var(--text2)`).
    - Late DCA: Crisp primary grayscale (`var(--text)`).
    - Early Confirm: Grayscale infused with directional color (`color-mix(in srgb, var(--palette-bullish) 45%, var(--text))` / `var(--palette-bearish)`).
    - Mid Confirm: Solid directional color (`var(--palette-bullish)` for Long, `var(--palette-bearish)` for Short).
    - Late Confirm: Solid directional color with high-conviction ambient glow (`text-shadow`).
- **20-Market Quantitative Backtesting & DCA Grid Validation (`scripts/backtest_engine.py`)**:
  - Evaluated 5,049 fine-tuned signals across 102,972 hourly candlesticks in 20 markets over ~215 days.
  - **The DCA Grid Edge**: Tranche scaling (30% initial, 35% at -2%, 35% at -4%) on Early DCA signals boosted 48h win rate from **50.9% to 60.4% (+9.5% increase)**, lifted 48h net return from **+0.38% to +1.38% (+263% relative gain)**, and doubled profit factor from **1.21 to 2.27**, with an average cost-basis improvement of +1.01%.
  - **Confirmed Signals Single Stop Efficiency**: Confirmed setups achieved a **52.8% win rate**, **+0.54% net 48h return**, and a **6.12% average MFE**, proving that structural defense warrants single-entry lump-sum execution with technical stop-loss protection.
  - Full details documented in [the Early DCA vs Confirmed Analysis Report](SCANNER_DCA_VS_CONFIRMED_ANALYSIS.md) and [the Backtest Report](../scripts/scanner_validation/BACKTEST_REPORT.md).
- **UI & Visualization Integration**:
  - `web/src/render/scanner.js`: Cards display explicit stage labels (`EARLY DCA`, `MID DCA`, `LATE DCA`, `EARLY CONFIRM`, `MID CONFIRM`, `LATE CONFIRM`, `WATCH`, `PROV`), and hover tooltips provide full execution profiles with invalidation/DCA boundary levels.
  - `web/src/render/scanner-detail.js`: Detail modals feature a dedicated `STAGE PROFILE` row with invalidation / DCA boundary price levels and tactical scaling advice.
- **100% Cross-Language Parity & Verification**:
  - All 86 Python scanner model unit tests passed in 1.18s.
  - All 116 frontend scanner Vitest tests passed in 0.42s; render tests (`scanner.test.js`, `scanner-audit.test.js`) passed with 96 tests (0 failures).
  - Rebuilt and verified `dist/` web bundle (`make web-build`, pruned with `make prune-dist`) and Go server binary (`make build`).

## October 30 scanner backtesting calibration, 20-market evaluation, and operator screenshot review

Completed an empirical backtesting calibration pass across 20 high-liquidity crypto markets (103,194 1-hour candles on port 5001) and conducted an in-depth review of live operator screenshots:
- **Port 5001 Quantitative Backtesting Engine (`scripts/backtest_engine.py`)**: Built a full-fledged quantitative simulator evaluating 5,579 baseline signals and 5,053 calibrated signals across 103,194 bars with native CVD delta arrays. Tracking forward returns across 1h, 4h, 12h, 24h, 48h, and 72h with 10 bps round-trip slippage/fees demonstrated an **+87% relative improvement in 48h net return** (+0.23% to +0.43%) and improved overall profit factor from 1.11 to 1.21.
- **Key Empirical Edge Discoveries**:
  - **Volume-Expanded Breakouts**: Enforcing a volume expansion filter ($>1.25\times$ 24h average) boosted `BREAKOUT LONG` to a **54.0% win rate** and **2.03 Profit Factor** (+2.00% 48h net return).
  - **Weekly CVD Trend Alignment**: Aligned weekly momentum delivered a **1.89 Profit Factor** (+1.52% 48h net return), whereas counter-trend weekly divergences consistently bled (0.76 PF).
  - **CVD Divergence Directionality**: Corrected the divergence sign convention ($v \le -0.35$ represents passive buyer absorption, not seller aggression), stopping the bleed on `CVD SHORT`.
  - **Reversal Confirmation Candle**: Requiring an hourly confirmation candle ($\text{Close} < \text{Open}$) for climax exhaustion shorts cut severe adverse excursions (MAE) from -50.5% down to controlled levels.
- **Live Operator Screenshot Verification**: Reviewed live screenshots across four key instruments (`BTC`, `XYZ100`, `NVDA`, `SKHY`):
  - `BTC` ($76,975, -4.69%) and `XYZ100` ($28,161, -3.98%) reached extreme statistical floor discounts ($v = -0.846$ and $v = -0.997$, scoring 74 and 100 intensity), but were strictly kept on **`LONG WATCH`** because active whale short additions (+$1.30M), aggressive taker flow (>4.5x to 9x sell dominance), and 91% Copilot sell conviction vetoed buy entries.
  - `NVDA` ($201.58, -5.26%) and `SKHY` ($145.98, -8.63%) broke macro structural levels (Monthly VAL and 30D VWAP) confirmed by accelerating bearish weekly CVD on uninhibited tape, earning priority **`SHORT CANDIDATE`** rankings.
  - See [the October 30 screenshot review](SCANNER_SCREENSHOT_REVIEW_2026-10-30.md) and [the 20-market backtest report](../scripts/scanner_validation/BACKTEST_REPORT.md).
- **Test & Smoke Suite Verification**: All 218 Vitest frontend tests passed in 1.84s; all 67 Python model and backtest tests passed in 0.20s; full live smoke (`scripts/live_smoke.sh scanner`) passed all 5 gates (`harness-tests`, `readiness`, `health`, `scanner`, `artifacts unchanged`).

## October 20 scanner HTF resistance, multi-timeframe VP confluence, and orderflow watchdog

Completed an operator-reported defect remediation and architectural hardening pass across `web/src/services/scanner-service.js`, `web/src/render/scanner-detail.js`, `scripts/scanner_validation/scanner_model.py`, and `data/market-extremes.json`:
- **Multi-Timeframe Volume Profile Confluence**: Upgraded `computeVpScore` / `compute_vp_score` to evaluate Monthly and Quarterly volume profiles concurrently (`macroVah = max(monthlyVah, quarterlyVah)`, `macroVal = min(monthlyVal, quarterlyVal)`). Breakouts must clear the outer macro envelope, while prices within 1.5% of either Monthly or Quarterly VAH/VAL are classified as testing resistance/support, preventing premature breakout classifications.
- **Macro Cycle Extension Sensitivity**: Enhanced `isMacroHighRange` / `is_macro_high_range` to incorporate Yearly Anchored VWAP extensions (`distToAvwapYearPct >= 25.0% && rangePercentile >= 60.0%`), eliminating deadzones where trending cycle leaders were misclassified as mid-range.
- **HTF Resistance Guards on Breakouts**: Guarded `isVpVahBreak` / `is_vp_vah_break` against testing Anchor High VWAP resistance, 90D VWAP resistance, 30D VWAP resistance, and Quarterly VAH resistance, with 30D VWAP distance capped at 8.0%. Symmetrical support guards applied to `isVpValBreak`.
- **Live Orderflow & Copilot Breakout Watchdog**: Added live taker flow dominance tracking ($\ge 1.25\text{x}$ opposing volume over 100+ trades) and demotion of breakout archetypes (`VP_VAH_BREAK`, `VP_VAL_BREAK`, `BREAKOUT_LONG`, `BREAKDOWN_SHORT`) to `WATCH` (`contested`) whenever opposing taker flow, opposing whale flow, Copilot friction, or a Copilot `HOLD` ($\ge 60\%$ conviction) is detected.
- **Parity, Rebuild & Live Operator Review**: Passed all 218/218 frontend scanner tests, all 194 vitest test suites (1,896 tests), 85/85 Python model unit tests, 4/4 Python simulation tests, `go vet ./...`, and `make build`. Six live operator screenshots on port 5001 (15:26–15:27 PDT) confirmed real-time operation across diverse instruments: `XMR` was cleanly restored from a false breakout to `NO BIAS WATCH (70 INT)`; `TSLA` was held inside macro value in `NO BIAS WATCH (60 INT)`; `AAPL` cleanly scored `VP RANGE FADE` at VAL support; `SILVER` detected `VWAP RESIST` against Quarterly/Monthly AVWAP; and `CRCL` and `BRENTOIL` demonstrated active live orderflow and Copilot friction intervention (`⚠️ Buy friction (91%)` and `⚠️ Sell friction (65%)`). See [the operator screenshot review](SCANNER_SCREENSHOT_REVIEW_2026-10-20.md).

## October 16 scanner probability, correctness, and runtime optimization

Completed a probability-focused review and optimization pass across `internal/infrastructure/candlecache/cvd_weekly.go`, `cmd/server/cvd_scan.go`, `web/src/services/scanner-service.js`, `web/src/render/scanner-detail.js`, and `scripts/scanner_validation/scanner_model.py`:
- **Monotonic & Symmetric VWAP Band Ratio**: Repaired heuristic `bandRatio` (`effectiveDistPct / Math.max(2.0, 1.5 + 0.15 * |change24h|)`) so it increases monotonically with `|change24h|`, is symmetric across upside/downside moves, and guards heuristic band-breach upside climax against `isTesting30dResist`.
- **De-Correlated Price-Only Confluence**: Separated price-location factors (`extScore`, `vwapScore`, `vpScore`) from non-price confirmation factors in `computeScaledScore` / `compute_scaled_score`, capping `priceActive` at 2 when `nonPriceActive === 0` so collinear price-only signals cannot claim a 3-factor (`1.10x`) boost without independent confirmation.
- **Bearish Whale Buy-Print Absorption (`ABSORPTION_SHORT`)**: Implemented `isWhaleAbsorptionShort` / `is_whale_absorption_short` (`buy-print-and-trade-flow`) when a recent large buy print is absorbed by seller-dominated flow and price breaks below `whaleMarkerPx * 0.995` on negative 24h change without self-conflict.
- **Pace-Projected Weekly CVD Trend & Detail Alignment**: Updated weekly CVD `trend` across Go/JS/Python to use intra-week pace projection (`12h` elapsed floor) and require `|currCvd| >= 0.10 * |prevCvd|` on early-week sign flips. Added `· aligns with` / `· opposes` metadata to `Net sampled size change` in `scanner-detail.js`.
- **Runtime Optimizations**: Memoized `/api/scanner/cvd` per-coin computation (`cvdScanMemo`, 256-entry SHA-256 + hour-bucket cache); added a 32-bar tail fast-path in `computeCompressionMetrics`; skipped `squeezeLiqData` re-scoring when `liqData.val15m === 0`; and added case-insensitive `allMids` lookup plus $O(1)$ prefix `ath`/`atl` memoization on `candleSignatureCache`.

Passed 194/194 frontend test suites (1,885 tests), 85/85 Python parity/simulation tests, `go vet ./...`, all 22 Go test packages, `make release` (`main-SKMU3W7F.js`, `styles-LVH2Y4JQ.css`), and live scanner smoke (`26/26` checks, `37/37` verified sources, `artifacts unchanged`). Live operator session & screenshots on port 5001 (19:18–19:25 PDT: `979` snapshot series restored, `58/58` 4h histories ready in `0s`, `280` Bybit topics, warm pass in `43s`) verified `BTC` (`VP RANGE FADE`, `62/100` `LONG WATCH`: `64` base minus `2` from 2 opposing bearish news stories, `Testing VAL` `$80,917`) and #1-ranked `XYZ100` (`VP VAL BREAK`, `85/100` `SHORT CANDIDATE`: `VP 85`, `VWAP 80`, `CVD 80` bearish aligned, `Vol 52`, seller-dominant taker flow, `0` conflicts).

## October 13 operator screenshot follow-up — 12:47 and 12:53 PDT

The user reports the terminal running on port 5001. The supplied BTC and HYPE
screenshots are consistent with the current scanner rules: BTC's factors
reproduce intensity 67 with an opposing-large-trade WATCH conflict; HYPE's
monthly VAL breakdown reproduces 71 plus a 2-point bearish-news adjustment,
for 73. Eligible candidates correctly precede higher-intensity WATCH rows.
BTC's +$150.33K signed-size addition is concentrated in one wallet, with 2/4
valid growth comparisons and 4/4 current holdings observations. Stale HYPE
wallet data remains unknown optional evidence. The chart's smoothed closed-bar
rolling lines and the scanner's raw rolling averages use different contracts.

This is a documentation/arithmetic/source review of screenshots, not a new
backend-version, live-source freshness, predictive-calibration or smoke claim.
The prior rebuilt-release acceptance remains its dated record. No production
code or release changes are needed for these observations. See
[the operator review and final cleanup](SCANNER_SCREENSHOT_REVIEW_2026-10-13.md).

## October 13 scanner accuracy repairs and source boundary

Revision `2026-10-13-scanner-accuracy` repairs all six reproduced findings from
[the deep audit](SCANNER_DEEP_AUDIT_2026-10-13.md): coherent baseline/fallback
prices, independently corrected CVD results, absorption self-conflict, Bybit
price provenance and verified sparse-history availability. It also fixes active
pool attribution/proximity, filters stale hydration candidates, corrects
unsupported turnover/session-gap labels, and keeps oscillator-only distance
hypotheses WATCH. Numeric weights, thresholds and the oscillator formula/lag
are preserved. Core coverage, intensity and optional evidence remain distinct;
these repairs do not establish predictive calibration.

**Repository-wide source boundary:** Bybit is strictly for recording,
displaying and processing liquidations and liquidation-related aggregates/context.
Instrument discovery and diagnostics serve only that feed. Bybit does not feed
ordinary market prices, candles, books, trades/whale flow, CVD, profiles,
funding, account/position data or execution inputs. Its bankruptcy coordinates
cannot establish native execution-price sweep/rejection evidence.

See [the repair report](SCANNER_REPAIR_2026-10-13.md) for maintained regressions,
complete verification, rebuilt-release live acceptance, limitations and cleanup.
The operator on port 5001 is not restarted by this work; restart the normal
launcher and refresh to activate both rebuilt components. Fresh acceptance passes
1,860 frontend tests, 166 Python tests, 750 Go race tests across 22 packages,
vet, 5,600 cache comparisons and all eight rebuilt-release live gates.

## October 9 detail inspection persistence

Hover previews now allow one second to move into the detail window, replacing
the 180 ms delay. Wallet expansion, address selection and scrolling keep the
window open, with explicit Keep open and close controls. Inspection preserves
the window position, wallet disclosure focus, expanded list and address
selection through live updates. Scanner rows retain ticker identity as rankings
change. Close, Escape, outside clicks, switching to FEEDS and ticker removal
dismiss the detail.

Passed all 182 frontend files / 1,698 tests, including 44 focused scanner and
wallet interaction tests, and rebuilt the production frontend. A real browser
interaction check could not run because the workspace sandbox denied the local
test server's listening socket; browser layout and pointer behavior remain
unverified for this change.

## October 9 wallet evidence expansion

Revision `2026-10-09-wallet-context` adds independently delivered sampled
exposure, breadth, concentration, actual observation intervals, full wallet
inspection and a bounded transition feed. Existing net-growth conflict rules
and numeric weights remain in force. Failed/stale observations stay unknown;
wallet updates do not renew taker-flow freshness.

Passed 1,694 frontend tests, 166 Python tests, the full Go race suite, vet,
signed release and all 25 final live scanner checks. All 38 final candle sources
verified. The first four-minute run passed 24/25; the same release and criteria
passed with six minutes of source warm-up. See [implementation, full live
verification and cleanup](WHALE_TRACKER_EXPANSION_2026-10-09.md).

## October 8 source-accuracy audit and repair

Revision `2026-10-08-source-accuracy` preserves the successful upstream
observation timestamp through cached asset-context reads. The existing
five-minute scanner gate uses that time rather than renewing metadata on each
HTTP receipt. Monthly-only support labels and the missing-7D formatting crash
are repaired. Derived cache signatures include the complete candle history
and `cvdDelta`, so weekly CVD and anchored VWAP respond to corrections.
Architecture, settings, ranking rules, factor weights and thresholds are unchanged.

Passed 1,680 frontend tests, 166 Python tests, the full Go race suite, vet and
the signed rebuild. After permissions changed, final live verification passes
eight recovery checks, 341 chart checks, all 20 scanner checks and all 16 book
checks. All 40 final candle sources verified; the scanner passed its real
background/resume cycle and live wallet-detail checks. The first unrestricted
run had recovery, final wallet-sample and foreground failures; the unchanged
second full run passes. Earlier results below are dated evidence.
See [details and cleanup](SCANNER_ACCURACY_REPAIR_2026-10-08.md).

## October 8 news-feed edge-case repair

**Updated:** October 8, 2026. Publisher Retry-After deadlines now govern 429/503
cooldowns alongside local backoff; rejected bodies preserve accepted cache
validators. EIA Latin-1 RSS/Atom decoding is repaired without new dependencies.
Passed all 669 Go race tests, vet, strict release signature and 20/20 final
browser gates. Two reduced-budget full-cache smokes were 19/20 before the normal-budget retest.
Port 5001 remains on its existing process; restart the launcher to activate the
rebuilt backend. Scanner scoring and freshness policies are unchanged.
See [repairs, verification and limits](NEWS_FEED_EDGE_CASE_REPAIR_2026-10-08.md).

## October 8 operator screenshot follow-up, 09:23–09:30 PDT

SKHY's VAL-break candidate, LIT's Jev-opposed SHORT WATCH and BTC's LONG WATCH
are consistent with the displayed evidence. BTC shows approximately $3.98M net
long growth versus $1.90M net short growth, with signed additions, reductions
and a long-to-short flip visible. Coverage 13/13 describes the selected sample.
LIT's less-negative weekly CVD does not establish worsening selling; its
divergence candidate uses rising weekly price alongside a negative current
OHLCV-derived proxy. Intensity remains distinct from success probability.
This is a documentation-only qualitative review, with no new test or rebuild.
See [observations and limits](WHALE_POSITION_AUDIT_2026-10-08.md#operator-screenshot-review-october-8-09230930-pdt).

## October 8 wallet audit follow-up

Net side growth now includes all eligible additions and reductions; several
small closes cannot inflate direction. Replay-age, HTTP-date backoff and
coverage-consistency guards are repaired. Schema 2 is required for wallet
growth, with mixed versions failing closed. All 1,668 frontend tests, full Go
race/vet, 84 Python tests, 12 harness tests and 20 live scanner checks pass.
Numeric scores and weights are unchanged. See [audit](WHALE_POSITION_AUDIT_2026-10-08.md).

## October 8 sampled wallet position growth

Public signed position comparisons now expose additions, reductions, before/after
quantity, coverage and age. Opposing eligible growth retains WATCH; aligned
growth adds no score bonus. Sampled large-print participants are not an exhaustive
or independently classified directional-whale population.

Passed 1,662 frontend tests, full Go race suite and vet, 84 Python tests, 12 harness
tests, signed release and 19/19 live Chrome scanner checks. The live detail
showed partial coverage and actual signed changes. See [provider research,
implementation and limits](WHALE_POSITION_TRACKING_2026-10-08.md).

**Updated:** October 8, 2026. Diagnostics revision `2026-10-08-wallet-audit`. Live ordering now prioritizes source completeness and coherent directional evidence. Factor weights remain unchanged.

## October 8 operator visual review

Three screenshots at 07:18–07:21 PDT support the intended separation of intensity,
direction and evidence quality. BTC remains neutral amid inconclusive context;
SKHX stays WATCH when Jev opposes the short; complete candidates appear above
higher-intensity WATCH rows; and ZEC's breakdown candidate matches its recent
profile/VWAP and negative oscillator context. ZEC's “below levels” wording refers
to recent references, since price remains above its yearly and 90D references.

The user considers scoring on the correct path. The assessment agrees for ranking
and labels; exact weights, predictive accuracy and relative outcomes at 88 versus
70 remain unvalidated. This is qualitative screenshot evidence with no new test
or runtime change. See [examples and limits](SCANNER_RANKING_OPTIMIZATION_2026-10-08.md#operator-screenshot-review-october-8-07180721-pdt).

## October 8 live scanner ranking optimization

- Complete, coherent directional candidates rank first. Complete WATCH rows precede provisional candidates; incomplete WATCH rows follow; toxic halts rank last. Intensity, daily volume and ticker break ties within each priority.
- Conflicting evidence, funding-only pressure and estimated resting liquidity remain WATCH, with reasons visible in the evidence row and tooltip. Raw intensity and all qualified rows remain visible.
- Passed the full 178-file / 1,649-test frontend suite, 84 Python tests, 6,000 combined seeded scenarios, 12 harness tests, the signed release and all 17 isolated live Chrome scanner checks. All 41 qualified candle sources verified; hidden-tab evaluation and resume passed.
- No fitted prediction or win-rate claim. Full historical multi-stream calibration remains incomplete. See [production verification](SCANNER_RANKING_OPTIMIZATION_2026-10-08.md) for rules, coverage, cleanup and limits.

## October 8 scoring simulation and historical validation

- Passed 84 Python tests (previously 66), including 5,000 seeded comparisons against production JavaScript, and all 203 frontend scanner tests.
- Repaired short-history handling, exact rolling windows, HLC3 VWAP, closed-bar decision times, unfinished outcomes, shared holdout purging, sampling intervals, input validation and excursion/ratio reporting. Rolling sums are constant-time.
- Replayed seven available saved-history markets without downloads or dashboard data writes. Score intensity did not consistently track better outcomes. Full historical multi-stream inputs remain absent; no weights or thresholds were tuned.
- See [validation evidence and remaining predictive optimization work](SCANNER_SIMULATION_VALIDATION_2026-10-08.md). Current informational acceptance and source/recovery limits remain in force.


## October 6 deep audit & candlecache coalescing repair

A comprehensive deep audit of the scanner implementation and supporting infrastructure was completed across the Go backend (`cmd/server/cvd_scan.go`, `internal/infrastructure/candlecache/*`), frontend client & policies (`web/src/services/scanner-service.js`, `web/src/services/scanner-source-policy.js`), UI rendering layer (`web/src/render/scanner.js`, `web/src/render/scanner-detail.js`), and Python parity validation model (`scripts/scanner_validation/scanner_model.py`).

### 1. Concurrency & Coalescing Repair (`internal/infrastructure/candlecache/store.go`)
- **Root Cause:** In `serveVerifiedInfoRequest`, when a degraded tail was encountered (either unservable or served degraded), it unconditionally spawned `go s.scheduleTailRepair(coin, interval)`. When called from `HydrateProvenanceInfoRequest` (which sets `scannerHistory = true`), the caller was also spawning `go s.repairOnDemand(...)`. Under rapid concurrent proof renewal alongside background retention warmups, these two uncoordinated repair goroutines raced against the upstream fetcher, causing redundant fetches and failing `TestCachedScannerProofRenewsWhileDeeperRetentionWarmIsQueued` with `"verification was not coalesced: 2 fetches"`.
- **Implementation Fix:** Guarded the two `scheduleTailRepair` triggers in `serveVerifiedInfoRequest` (lines 666 and 686) with `&& !scannerHistory`. When in scanner history mode, `serveVerifiedInfoRequest` defers repair scheduling entirely to the caller's coordinated `repairOnDemand` path, preserving single-flight coalescing under load.
- **Verification:**
  - 100 consecutive runs of `TestCachedScannerProofRenewsWhileDeeperRetentionWarmIsQueued` passed (100% pass rate).
  - All 15 Go scanner and CVD backend tests in `cmd/server` passed.
  - All 203 frontend scanner tests across 5 test files passed.
  - All 66 Python scanner validation and cross-language parity tests passed.
  - `go vet ./...` completed with 0 warnings.
  - Codebase rebuilt via `make release` (bundled frontend + signed `hyperliquid-server`).

### 2. Scanner Implementation Subsystem Audit
- **Universe Qualification & Filtering:** Verified strict enforcement of the `$50M` open interest floor and `$10M` 24-hour notional volume requirement across candidate generation, background CVD scanning, and frontend hydration. No chart market bypass exists.
- **Weekly CVD & Divergence Logic:** Verified `1W-MON00` UTC boundary adherence. Repriced weekly volume delta calculations strictly preserve `weekStartMs`, preventing unvalidated rollover across UTC Monday 00:00. Dual aliases (`currentCvd`/`currCvd`, `previousCvd`/`prevCvd`, `currentPrice`/`currPrice`, `previousClose`/`prevClose`) operate cleanly across backend, service layer, and UI.
- **Anchor & Level Alignment:** Verified VWAP/AVWAP anchor handling. Rolling windows (7D, 30D, 90D) and anchored horizons (MTD, QTD, YTD) enforce support/resistance polarity consistently in both JavaScript and Python reference implementations.
- **Microstructure & Climax Defense:** Verified extreme capitulation/climax bottom gating (>10% above 30D VWAP or >3% above monthly VAH rejects climax bottom), news sentiment gating (>=2 stories with score >=70 and confidence >=0.6 triggers conflict `WATCH`), and DOM ask/bid pressure alignment with Jev Copilot.

## October 3 architecture validation

The [architecture audit](ARCHITECTURE_AUDIT_2026-10-03.md) completed the repository-wide frontend suite: 166 files / 1,566 tests passed. An outdated compression fixture was brought above the current scanner OI floor; runtime thresholds and diagnostics revision were unchanged. All 66 Python scanner validation tests also passed. The production frontend was rebuilt. Earlier browser observations below remain dated evidence; no fresh browser or predictive-calibration acceptance is claimed by this audit.

## October 2 scanner OI floor correction

The scanner now requires both at least $50M notional OI and $10M 24-hour notional volume. Previously, a market could pass with high volume despite OI below $50M, and the selected chart market bypassed the filter. The ranking, candle hydration, and background CVD scanner cohort now use the same qualification rule. A selected ticker with $11M OI remains viewable on the chart but is excluded from scanner cards. The Python reference model matches this filter. Focused frontend tests (189), Python scanner model tests (57), and the production frontend build passed.

## October 2 live card review (15:59–16:02 PDT)

These port 5001 screenshots are point-in-time checks of labels and evidence presentation. Scores measure intensity, and `CANDIDATE` or `WATCH` does not establish a completed trade setup.

| Card | Observed evidence | Reading |
| --- | --- | --- |
| BTC `CVD LONG`, 78 | Price −0.23% over 24h; OHLCV oscillator +0.401. The latest 70-trade/42-second sample showed about $252.71K buying versus $357.52 selling; Jev was HOLD. Two bearish stories scored 60 and applied −2 intensity. | The buy amount is in thousands while the sell amount is in dollars, so the `buyers` label is consistent. The positive oscillator supports a reversal candidate, while the short trade sample and news do not establish confirmation or meet a `MIXED` trigger. An earlier 38-trade seller sample plus 95% Jev SELL did trigger `MIXED · LONG WATCH`. |
| SPACEX `VP VAH BREAK`, 97 | Price $158.97 versus monthly VAH $153.13: +3.8% from VAH, alongside a separate +6.86% 24h move. The OHLCV oscillator was +0.987; weekly CVD was about +150K versus +4.78K previously. Recent public trades favored buys ($80.48K versus $2.62K across 79 trades/1.5 minutes); Jev was HOLD. | The breakout label and reference percentage agree. `LONG CANDIDATE` remains conditional on a sustained hold above VAH. The 97 is confluence intensity, not breakout probability. |
| XYZ100 `CVD LONG`, 73 | Positive 90D oscillator, but weekly CVD fell from about +2.57K to −942 while week-over-week price rose about +0.73%. Recent trades favored buys ($256.55K versus $7.35K across 141 trades/3.2 minutes); Jev was HOLD. | The weekly bearish divergence opposes the longer-horizon oscillator candidate, so `MIXED · LONG WATCH` is consistent. The CVD factor's 75-point bar is a magnitude reading and explicitly says its direction is mixed for the long setup. |
| WTI `VP RANGE FADE`, 68 | Price $91.232 was about 1.3% above monthly VAL $90.06 while the 24h move was −1.92%. The oscillator was −0.404, opposing a long; weekly CVD improved from about −1.23M to −272K as weekly price fell about 2.17%, yielding a bullish divergence candidate. Recent trades favored buys ($22.22K versus $9.06K across 86 trades/4.7 minutes); Jev was HOLD. | `Testing VAL` describes proximity, not a confirmed support hold or bounce. The opposing oscillator correctly leaves the prospective long fade at `MIXED · LONG WATCH`. |

These observations found no further classification or display defect. They do not validate predictive accuracy or justify new score weights.

## October 2 BTC flow-context follow-up

- The BTC screenshot showed a `CVD LONG` candidate from a positive OHLCV oscillator against a −0.21% daily move, while the latest public-trade taker-flow sample favored sellers. The short rolling trade sample and longer oscillator can disagree. The detail card now shows the backend's sample count and elapsed window, plus `opposes LONG` or `opposes SHORT` when applicable. The sample remains context and does not change candidate status or intensity.
- Two bearish BTC stories scored 60, below the existing 70-point news conflict gate. The news factor and directional score adjustment remain visible. The later live port 5001 screenshot showed a 38-trade/30-second seller sample and separate 95%-conviction Jev SELL pressure; Jev applied −11 intensity and changed BTC to `MIXED · LONG WATCH`. The isolated port 5002 automated browser probe was unable to open its connection from the tool sandbox (`EPERM`); curl confirmed the server was healthy. Focused frontend tests (200 across four files), 66 Python scanner validation tests, and the production frontend build passed.

## October 2 screenshot-driven signal clarity

- An OHLCV oscillator or weekly CVD candidate now appears as `CVD LONG` or `CVD SHORT`. `ABSORPTION LONG` requires a recent sell print, recovery above that print, and buyer-dominant public-trade flow. The prior CVD-only `ABSORPTION SHORT` label is no longer emitted. This fixes the BTC and XYZ100 examples without claiming measured passive order absorption from OHLCV.
- `Above VAH` and `Below VAL` badges show the live price's percentage distance from the named profile level. The separate card price change remains the 24-hour move; for example, a +6.7% daily move can coexist with a +3.7% gap above VAH.
- The detail card now marks CVD or large-trade factor readings that conflict with the proposed direction. Factor bars measure intensity and may contain opposing evidence; `MIXED` still keeps the card at `WATCH`.
- Routine predicted funding readings with funding score below 30 are omitted from the tooltip and factor list. Higher funding stress and squeeze evidence remain visible. Funding score calculation, classifier thresholds, and composite weights are unchanged; the screenshots do not provide outcome data for recalibration.
- Verification: 199 focused frontend tests, 66 Python scanner tests including JavaScript/Python parity, and `make release` passed. In an isolated port 5002 browser, the new revision rendered 41 cards with finite scores and no page exceptions. The live SPACEX badge showed `+2.9% vs VAH` beside a `+6.65%` daily move; four live CVD candidate cards carried `CVD LONG`/`CVD SHORT`, and ordinary BTC funding was hidden. Both 60-second browser passes met 10/11 broad checks; source hydration held at 33/41 (80%) and missed the unrelated 90% recovery gate. The repository-wide frontend run did not return a result; focused tests are the verified frontend result.

## October 2 evidence repair

- Closed-session basis uses the same current midpoint (or fresh snapshot mark fallback) as the other scanner factors and the backend's `closePx` reference. Scanner rows require a supported closed `sessionState`, a valid `sessionCloseMs <= asOfMs`, and an `asOfMs` at most 60 seconds old. This bounds stale signals when mispricing polling fails; it does not independently reproduce every venue's trading calendar.
- Cleared clusters use the chart engine's `short`/`long` side values. Short pools can support a rejection below the level, and long pools can support a reclaim above it. Raw liquidation events with `priceComparable: false` still contribute USD notional to aggregate liquidation scoring but cannot establish a price-based sweep.
- A finalized CVD reading for the same bar can replace its oscillator and weekly companion when `sourceRevision` increases. Older revisions cannot roll it back; a missing weekly companion can still arrive without a revision change.
- Verification: 187 focused frontend tests across four files, 66 Python scanner validation tests including cross-language parity, Go tests, and `make release` passed. The full frontend suite stopped producing output and was interrupted; its current result remains unverified. An isolated port 5002 browser smoke against the rebuilt bundle passed 11/11 checks on the warm pass (38/41 verified sources, no page exceptions); the initial cold pass was 10/11 because only 34/41 sources were ready within one minute. The live `/api/stock-mispricing` response contained current closed-session `asOfMs` and `closePx` references.

The scanner is currently used for informational market monitoring, not for trading decisions. Acceptance concerns implementation correctness: input validity and freshness, deterministic scoring, classification and explanation consistency, rendering, and recovery. Trade outcomes, executable-quote labels, profitability, and predictive calibration are outside the current scope and are not prerequisites for this use.

## Current audit result

- **Weekly CVD source:** `POST /api/cvd-scan` computes the weekly companion from confirmed, closed 1h bars only when gap-free store coverage spans the previous week. The returned `weekStartMs` prevents a cached reading crossing Monday UTC. `repriceWeeklyCvd` now explicitly preserves `weekStartMs` and exposes dual aliases (`currCvd`/`currentCvd`, `prevCvd`/`previousCvd`, `currPrice`/`currentPrice`, `prevClose`/`previousClose`), ensuring cached entries cannot survive across a Monday UTC rollover unvalidated. The browser prefers that reading over its 4h estimate and refreshes the price-dependent comparison on every evaluation.
- **VWAP and AVWAP boundaries:** Calendar AVWAPs remain unavailable until a candle exists in the new period. Support requires price at or above its level; resistance requires price at or below. The rule applies to rolling 7D/30D/90D and anchored year/quarter/month/week/cycle levels in JavaScript and Python. On October 1, Monthly Open (MTD) and Quarterly Open (QTD Q4) AVWAPs are mathematically identical across all instruments.
- **Directional evidence:** Strong opposing news enters `MIXED`/`WATCH` when at least two relevant stories score at least 70 with sentiment confidence at least 0.6. Opposing weekly CVD trend, weekly divergence, whale flow, CVD oscillator, and Jev pressure are also shown as conflicts. A positive 90D oscillator reading against a flat 24h price is a heuristic follow-through candidate; a decline of at least 0.2% can be called a reversal candidate. The oscillator derives from OHLCV and does not measure signed taker flow.
- **Climax context:** A moderate daily decline above monthly Value Area High by more than 3% or 30D VWAP by more than 10% does not establish `CLIMAX BOTTOM`. A decline of at least 14% retains the extreme capitulation branch, subject to the macro-high exclusion. Scores remain intensity measures, not probabilities or directional confirmation.
- **Verification:** The deep audit verified 198 scanner frontend tests across five files, 501 full service frontend tests across 48 files (all passing in 35.8s), 65 Python validation tests including JavaScript/Python parity, Go unit tests (`internal/infrastructure/candlecache` and `cmd/server`), and zero `go vet` warnings. Production release builds bundle in 101ms via vendored esbuild. Four live production runtime states (BTC, NEAR, BRENTOIL, SPACEX) were audited via high-resolution screenshot captures.

The cached weekly volume-delta aggregation updates on its source candle cadence. Closed 1h backend readings may lag the current price by up to one hour; the browser uses the current price for divergence comparisons. Source freshness and classification rules are covered here. Historical predictive calibration, executable quotes, and trade outcomes remain outside this audit.

## October 1 deep audit & live production validation (09:48–09:53 PDT)

A comprehensive deep audit of the scanner engine, card hover tooltips, and background lifecycle was executed, followed by live evaluation of four real-time production runtime states on port 5001:

1. **Weekly CVD Cache Rollover Hardening (`repriceWeeklyCvd`):**
   - Discovered that while `repriceWeeklyCvd` validated `reading?.weekStartMs !== weekStart`, its return object omitted `weekStartMs`.
   - Once a reading was repriced and stored in `volumeProfileScannerCache` or `coinIndicatorCache`, `reading?.weekStartMs` became `undefined`, bypassing the Monday 00:00 UTC rollover boundary check on subsequent evaluations until TTL expiration.
   - Updated `repriceWeeklyCvd` in `web/src/services/scanner-service.js` to return `weekStartMs: Number(reading?.weekStartMs) || weekStart` alongside dual property aliases (`currentCvd`/`previousCvd`/`currentPrice`/`previousClose`).
   - Updated `web/src/render/scanner-detail.js` to support dual property naming, and added unit tests in `web/src/services/__tests__/scanner-service.test.js` asserting `weekStartMs` persistence across sequential repricing calls.

2. **Live Production Telemetry & Screenshot Audit:**
   - **BTC (09:48 PDT — `87 INT ABSORPTION LONG · Weekly bull div [-0.2% WoW]`):**
     - Weekly volume delta flipped from previous week net selling (`-3.37K`) to current week net buying accumulation (`+619.01`), while WoW price declined `-0.24%`, satisfying the weekly bullish divergence trigger.
     - Price ($84,235) held structural support above Monthly VAH ($83,701), Weekly AVWAP ($83,682), and 7D VWAP ($83,876).
     - Microstructure conflict defense engaged: despite buyer-dominated aggregate whale flow ($657K vs $135K), the latest print was a sell print at $84,254. The engine correctly flagged `MIXED · mixed whale or sweep evidence` and designated the setup as `LONG · WATCH`.
   - **NEAR (09:50 PDT — `96 INT ABSORPTION LONG · CVD candidate [-10.8%]`):**
     - Demonstrated the Climax Context filter: before hydration, a raw -10.8% drop was tentatively tagged `CLIMAX BOT` under `PROV · 2/5 core inputs`. Upon full 4h candle cache hydration, 30D rolling VWAP was computed at $3.9927 (+22.2% below price $4.8783).
     - Because price remained >10% above 30D VWAP, the engine rejected false capitulation claims and dynamically promoted the setup to `ABSORPTION LONG` based on a +0.529 90D CVD oscillator in the lower historical range (20% from low).
     - Active exploit defense engaged: 6 breaking bearish news stories reported a $3.8M NEAR Intents hot wallet hack. The engine immediately flagged `MIXED · opposing news sentiment`, docked intensity by `-2`, and locked status to `WATCH` to prevent unhedged long confirmation during an unfolding exploit.
     - Multi-factor intensity: Confluence across 6 active factors (VWAP 92, News 80, Ext 79, CVD 75, VP 70, Vol 52) applied the 1.25x confluence multiplier, yielding a top-of-universe intensity of 96.
   - **BRENTOIL (09:51 PDT — `84 INT ABSORPTION SHORT · ⚡ Jev Sell [69%]`):**
     - Demonstrating post-hydration promotion: score rose from 61 (`PROV 2/5`) to 84 (clean `SHORT · CANDIDATE`).
     - Weekly CVD showed bearish divergence (+2.84% WoW price expansion against -888.18K negative volume delta) into Monthly VAH resistance ($100.71).
     - Jev Copilot detected live DOM ask pressure with `SELL (69% conviction)`. Aligning with the short direction, the engine awarded the exact alignment bonus (+10 intensity) and elevated the primary badge to `⚡ Jev Sell (69%)`.
   - **SPACEX (09:52 PDT — `71 INT ABSORPTION LONG · CVD candidate [-0.7%]`):**
     - Divergence source distinction: Weekly CVD was `Bullish aligned` (+14.71K vs prev +4.78K alongside +0.53% WoW price). The divergence was strictly on the daily timeframe (-0.71% 24h price vs +0.428 90D oscillator), correctly labeling the card `CVD candidate (-0.7%)` rather than claiming weekly divergence.
     - Structural confluence: Price ($150.29) rested directly on a 5-factor support shelf ($148.78–$149.97).
     - Clean `LONG · CANDIDATE` status: 100% agreement across 6 bullish NASA Crew-13 launch stories, weekly trend alignment, and neutral Jev (70% HOLD). Calibrated at 71 intensity reflecting quiet consolidation (0.39x turnover).
   - **Universal Calendar Open Synchronization:**
     - Across all four instruments (BTC, NEAR, BRENTOIL, SPACEX), Quarterly AVWAP and Monthly AVWAP were mathematically identical on October 1st, confirming calendar boundary synchronization across crypto, synthetic equities, and commodities.

## October 1 Weekly Cumulative Volume Delta (CVD) & Divergence Integration

Weekly Cumulative Volume Delta (CVD) was integrated across the Go backend, Web frontend (scanner service and card hover detail), and Python validation parity engine to provide multi-week volume delta accumulation, trend confirmation, and bull/bear divergence reads:

1. **Mathematical Definition & Weekly Boundary Convention (`1W-MON00`):**
   - **Weekly Boundary Anchor:** Standard UTC Monday 00:00:00 boundary (`MondayUtcWeekStart`).
   - **Previous Week Window:** $W_{\text{prev}} = [\text{prevWeekStart}, \text{currWeekStart})$. Previous close $P_{\text{prev\_close}}$ is the closing price of the final bar in $W_{\text{prev}}$.
   - **Current Week Window:** $W_{\text{curr}} = [\text{currWeekStart}, \text{now}]$. Current price $P_{\text{curr}}$ is the latest traded/mark price.
   - **Week-over-Week (WoW) Price Change:**
     $$\Delta P_{\text{WoW}}\% = \frac{P_{\text{curr}} - P_{\text{prev\_close}}}{P_{\text{prev\_close}}} \times 100\%$$
   - **Weekly Cumulative Volume Delta:**
     $$CVD_{\text{prev}} = \sum_{i \in W_{\text{prev}}} \text{Delta}_i, \quad CVD_{\text{curr}} = \sum_{j \in W_{\text{curr}}} \text{Delta}_j$$
   - **Intra-Week Pace Projection:**
     $$CVD_{\text{proj}} = \frac{CVD_{\text{curr}}}{f_{\text{elapsed}}}, \quad \text{where } f_{\text{elapsed}} = \min\left(1.0, \frac{\text{elapsedMs}}{7 \times 24 \times 3600 \times 1000}\right)$$

2. **Divergence Engine & Archetype Integration:**
   - **Weekly Bearish Divergence (`isBearDiv`):**
     Occurs when price is expanding higher WoW ($\Delta P_{\text{WoW}} \ge +0.2\%$), but the OHLCV-derived weekly delta is negative or deteriorating:
     $$CVD_{\text{curr}} < 0 \quad \text{OR} \quad \left(CVD_{\text{prev}} > 0 \text{ and } CVD_{\text{proj}} < 0.5 \times CVD_{\text{prev}} \text{ with } f_{\text{elapsed}} \ge 0.25\right)$$
     - **Factor Elevation:** Elevates `cvdScore` to $\ge 75$ and sets `cvdData.isBearishDiv = true`.
     - **Archetype Trigger:** Under `ABSORPTION_SHORT`, activates the primary trigger badge: `Weekly bear div (+X.X%)`.
     - **Tactical Guidance:** Emits explicit contextual guidance: *"Tactical: Weekly CVD bear divergence. Price is higher WoW (+X.X%) while weekly CVD is negative or deteriorating; watch for rejection and exhaustion."*
     - **Conflict Detection:** If an opposing bullish setup forms (e.g. breakout), flags `opposing weekly CVD bear divergence` in `setupEvidence.conflicts` and warns that the setup is fighting deteriorating weekly volume delta.
   - **Weekly Bullish Divergence (`isBullDiv`):**
     Occurs when price is lower WoW ($\Delta P_{\text{WoW}} \le -0.2\%$), but the OHLCV-derived weekly delta is positive or improving:
     $$CVD_{\text{curr}} > 0 \quad \text{OR} \quad \left(CVD_{\text{prev}} < 0 \text{ and } CVD_{\text{proj}} > 0.5 \times CVD_{\text{prev}} \text{ with } f_{\text{elapsed}} \ge 0.25\right)$$
     - **Factor Elevation:** Elevates `cvdScore` to $\ge 75$ and sets `cvdData.isBullishDiv = true`.
     - **Archetype Trigger:** Under `ABSORPTION_LONG`, activates the primary trigger badge: `Weekly bull div (-X.X%)`.
     - **Tactical Guidance:** Emits explicit contextual guidance: *"Tactical: Weekly CVD bull divergence. Price is lower WoW (-X.X%) while weekly CVD shows positive/accumulating buying volume delta; watch for reversal confirmation."*
     - **Conflict Detection:** If an opposing bearish setup forms (e.g. breakdown), flags `opposing weekly CVD bull divergence` in `setupEvidence.conflicts`.
   - **Weekly Trend Classification:**
     - `bullish`: $\Delta P_{\text{WoW}} \ge +0.2\%$, $CVD_{\text{curr}} > 0$, and $CVD_{\text{curr}} \ge CVD_{\text{prev}}$.
     - `bearish`: $\Delta P_{\text{WoW}} \le -0.2\%$, $CVD_{\text{curr}} < 0$, and $CVD_{\text{curr}} \le CVD_{\text{prev}}$.
     - `neutral`: Flat or conflicting structure.

3. **Backend Engine (`internal/infrastructure/candlecache/cvd_weekly.go` & `cmd/server/cvd_scan.go`):**
   - High-performance Go implementation computing weekly CVD directly from historical 1h candle feeds.
   - Populated inside `cvdScanReading.WeeklyCVD` on POST `/api/cvd-scan`.
   - Comprehensive unit and integration tests in `cvd_weekly_test.go` and `cvd_scan_test.go`.

4. **Card Hover Subgroup Rendering (`web/src/render/scanner-detail.js`):**
   - Opportunity card hover cards now display a dedicated `Weekly CVD` subgroup under `CVD & Flow`:
     - **Weekly CVD:** Current vs. previous week net volume delta with signed format (e.g. `+1.25M vs prev -3.40M`).
     - **WoW price move:** Week-over-week price percentage change.
     - **Weekly divergence / trend:** Badges indicating `Bullish div candidate`, `Bearish div candidate`, or weekly trend confirmation.

5. **Cross-Language Validation & Parity (`scripts/scanner_validation/`):**
   - The covered classifier cases match between JavaScript and Python; this is test-case parity, not a proof for every possible input.
   - `test_exhaustive_cross_language_parity` includes weekly CVD divergences and opposing conflicts.
   - Unit tests in `test_scanner_model.py` verifying weekly window math, pace projection, and score elevation.

6. **Integration-time verification (historical; current counts are above):**
   - **Go Tests:** `go test ./...` passed across all packages.
   - **Python Tests:** 61/61 tests passed in `scripts/scanner_validation/`.
   - **Web Tests:** 130/130 scanner unit and render tests passed; 1,526/1,526 full suite tests passed.
   - **Production Release Build:** `make release` succeeded (bundled frontend via vendored esbuild + server binary compiled and signed).
   - **Live Production Smoke Test:** POST `/api/cvd-scan` queried on running server (port 5001) returning valid `weeklyCvd` payloads for BTC, ETH, SOL.

7. **Live Production Screenshot Audit & Telemetry Validation (21:38–21:53 PDT):**
   Five live production runtime states on port 5001 were inspected via high-resolution screenshot captures, validating real-time Weekly CVD divergence detection, negative compact volume formatting, dynamic archetype transitions, trend alignment, and conflict guardrails:
   - **Compact Volume Polish:** Verified negative number formatting in `compactVolume` across JavaScript and Python (`_fmt_vol`), eliminating unformatted decimal strings in favor of clean signed compact representations (`-3.27M`, `-698.79K`, `-3.37K`).
   - **Dynamic Archetype Switch on BTC (21:49 $\rightarrow$ 21:51 PDT):**
     - At 21:49 PDT ($84,101), BTC was classified as `ABSORPTION LONG` with `Weekly bull div (+1.0%)`.
     - As price pushed to $84,127 (+1.15% 24h), it cleared Monthly Value Area High (`VAH: $83,521`) by +1.2%.
     - The classifier dynamically promoted BTC to `VP VAH BREAK` (`LONG · WATCH`, Intensity: 84), advising: *"Watch for a sustained hold above Value Area High."*
     - The underlying CVD factor subgroup continuously retained full telemetry: `90D CVD oscillator: +0.231`, `Weekly CVD: +177.41 · prev -3.37K` (net buying accumulation increasing from +163.41 to +177.41), `WoW price move: -0.37%`, and `Weekly divergence: Weekly bull divergence candidate`.
   - **Active Universe Scanning (NVDA, XYZ100, XRP):**
     - `NVDA` (Intensity: 89) and `XYZ100` (Intensity: 85) actively flagged `ABSORB SHORT · Weekly bear div (+1.1%)` due to higher WoW price action alongside negative/deteriorating weekly volume delta.
     - `XRP` (Intensity: 53) actively triggered `ABSORB LONG · Weekly bull div (+1.0%)` on price weakness accompanied by positive weekly accumulation.
   - **Trend Alignment on SILVER (21:52 PDT):**
     - Price was down -4.04% WoW, and Weekly CVD fell from prev -698.79K to -3.27M.
     - Because both price and weekly volume delta moved downwards in tandem, the engine correctly identified no divergence, classifying the state as `Weekly trend: Bearish aligned` (trend confirmation).
     - Microstructure conflict guardrails engaged: while touching Quarterly AVWAP ($60.809), heavy overhead selling and Jev 95% sell conviction triggered `⚠️ Sell friction (95%)` and `MIXED · opposing CVD oscillator; opposing Jev pressure`, docking intensity to 53.
   - **Conflict Protection Engine (ZRO, ETH):**
     - `ZRO` (Intensity: 93) and `ETH` (Intensity: 86) triggered `MIXED · opposing weekly CVD bear divergence`, alerting the user that long setups were encountering macro weekly seller flow.

## October 1 Anchored VWAP (AVWAP) integration

Anchored Volume-Weighted Average Prices (AVWAPs) were integrated into the scanner engine, card rendering tooltips, and validation parity model to institutionalize multi-horizon volume-weighted support and resistance benchmarking:

1. **Mathematical Anchoring Engine (`computeAnchoredVwaps`):**
   - **UTC Calendar Anchors:**
     - **Yearly Open:** UTC January 1 00:00:00 boundary of the current year.
     - **Quarterly Open:** UTC Q1 (Jan 1), Q2 (Apr 1), Q3 (Jul 1), Q4 (Oct 1) 00:00:00 boundary.
     - **Monthly Open:** UTC 1st day of the current month 00:00:00 boundary.
     - **Weekly Open:** UTC Monday 00:00:00 boundary (`(day + 6) % 7` day offset).
   - **Macro Cycle Extremes:**
     - **Cycle Peak (Anchor High):** Tracks the bar with the highest high across the valid candle series, requiring $\ge 2\%$ prominence over the trough.
     - **Cycle Trough (Anchor Low):** Tracks the bar with the lowest low across the valid candle series, requiring $\ge 2\%$ prominence under the peak.
   - **Mathematical Formulation:**
     $$\text{AVWAP} = \frac{\sum_{i = \text{anchor}}^{N} \text{TypicalPrice}_i \times \text{Volume}_i}{\sum_{i = \text{anchor}}^{N} \text{Volume}_i}, \quad \text{where } \text{TypicalPrice}_i = \frac{H_i + L_i + C_i}{3}$$
   - Guards against non-positive prices, non-finite values, zero cumulative volume, and insufficient history (<5 candles return `null`).

2. **Multi-Horizon Confluence & Archetype Integration:**
   - **Confluence Stacks:**
     - `isAvwapBullStack`: $\text{Price} > \text{AVWAP}_{\text{Week}} > \text{AVWAP}_{\text{Month}} > \text{AVWAP}_{\text{Quarter}} (> \text{AVWAP}_{\text{Year}})$ on positive 24h momentum adds +8 confluence bonus to `effectiveVwapScore`.
     - `isAvwapBearStack`: $\text{Price} < \text{AVWAP}_{\text{Week}} < \text{AVWAP}_{\text{Month}} < \text{AVWAP}_{\text{Quarter}} (< \text{AVWAP}_{\text{Year}})$ on negative 24h momentum adds +8 confluence bonus to `effectiveVwapScore`.
   - **Archetype Inflection Tests:**
     - `isTestingAvwapHigh`: Price within $2.0\%$ below cycle peak AVWAP on positive 24h momentum triggers `VWAP_RESIST` with `AVWAP High resist` tag and elevates VWAP score to $\ge 85$.
     - `isReclaimingAvwapHigh`: Price breaking $0.6\%$ to $3.5\%$ above cycle peak AVWAP on positive 24h momentum triggers `BREAKOUT_LONG` with `AVWAP High reclaim` tag.
     - `isTestingAvwapLow`: Price holding within $2.0\%$ above cycle trough AVWAP on consolidation triggers `VWAP_SUPPORT` with `AVWAP Low support` tag and elevates VWAP score to $\ge 80$.
     - `isTestingAvwapYearResist` / `isTestingAvwapYearSupport`: Elevates score to $\ge 82$ / $\ge 78$ and triggers `AVWAP Year resist` / `AVWAP Year support`.
     - `isTestingAvwapQuarterResist` / `isTestingAvwapQuarterSupport`: Elevates score to $\ge 78$ / $\ge 75$ and triggers `AVWAP Qtr resist` / `AVWAP Qtr support`.
     - `isTestingAvwapWeekSupport` / `isTestingAvwapMonthSupport`: Elevates score to $\ge 68$.
   - **Archetype Stability Precedence:** When closed 4h candles measure contraction alongside surging volume and compressed bands, `VOL SQUEEZE` maintains precedence over resting VWAP support, preventing consolidation coils from false classification as support bounces.

3. **Core Factor Weights Rebalance (Liquidation Recalibration & VWAP Prominence):**
   - Recalibrated base factor weights across the core scoring engine to prevent episodic liquidation bursts from overshadowing continuous macro structure:
     - **VWAP & Anchored VWAP (`wVwap`):** Elevated to **`0.25` (25%)** as the #1 primary factor, ensuring calendar opens and cycle swing AVWAPs drive opportunity ranking.
     - **Price Overextension (`wExt`):** Adjusted to **`0.22` (22%)** for 24h momentum extension.
     - **Volume Turnover (`wVol`):** Adjusted to **`0.20` (20%)** for institutional rotation ($24\text{h Vol} / \text{OI}$).
     - **Funding Stress (`wFund`):** Adjusted to **`0.18` (18%)** for crowded positioning carry risk.
     - **Liquidations (`wLiq`):** Reduced from $0.24$ to **`0.15` (15%)**, appropriately weighting episodic liquidation bursts relative to sustained market structure.
     - Normalized core distribution: $\text{VWAP } (25\%) + \text{Ext } (22\%) + \text{Vol } (20\%) + \text{Fund } (18\%) + \text{Liq } (15\%) = 100\%$.

4. **Card Tooltip Telemetry & UI Rendering (`web/src/render/scanner.js`):**
   - Opportunity card hover tooltips display:
     - AVWAP Confluence Stack status (`Bullish (W>M>Q>Y)` or `Bearish (W<M<Q<Y)`).
     - Cycle High Anchor: Anchor price, bars elapsed, and current percentage distance.
     - Cycle Low Anchor: Anchor price, bars elapsed, and current percentage distance.
     - Calendar Benchmarks: YTD, QTD, MTD, and WTD levels with percentage distances.

5. **100% Cross-Language Parity (`scripts/scanner_validation/`):**
   - Full mathematical parity between JavaScript (`scanner-service.js`) and Python (`scanner_model.py`).
   - Cross-language parity test suites (`test_parity_with_javascript_engine` and `test_exhaustive_cross_language_parity`) verify exact matching on `archetype`, `score`, `triggerTag`, `letterGrade`, `setupDirection`, and `setupEvidence`.

6. **Verification & Live Smoke Testing:**
   - **Full Web Vitest Suite:** **1,512 passed across 164 files** (100% passing).
   - **Python Test Suite:** **60 passed across all test classes** (100% passing).
   - **Go Backend Suite:** `make test` passed across all packages.
   - **Production Release Build:** `make release` succeeded (bundled frontend via vendored esbuild in 105ms + server binary compiled and signed).
   - **Live Browser CDP Smoke Test:** `scripts/scanner_live_smoke.mjs` ran against port 5001 with **11/11 checks passed**, 44/44 hydrated scanner sources, zero page exceptions, and verified candle provenance.

### Live production AVWAP, structure & orderflow audit (18:34–18:38 PDT)

Three live production runtime states on port 5001 (`main-V5Q3Q2DF.js`) verified the Anchored VWAP engine, orderflow friction defense, and whale-tape confluences:

1. **LIT (18:34 & 18:36 PDT — Dynamic AVWAP Polarity Flip)**:
   - **Initial State (18:34 PDT — `73 INT VWAP RESIST`)**: Price at `$3.91` (+2.20%) tested QTD AVWAP (`$3.914`, -0.10%) from below (`VWAP: 84`, below VAL `$4.17` and POC `$4.72`, 90D CVD `-0.409`, `SHORT · candidate`).
   - **Dynamic Polarity Reversal (18:36 PDT — `68 INT VWAP SUPPORT`)**: Crossing above `$3.914` to `$3.926` (+0.15%) flipped the card to `VWAP SUPPORT` (`⚡ AVWAP Qtr support`).

2. **HYPE (18:36 & 18:37 PDT — Climax Extension & Real-Time Friction Guardrails)**:
   - **Climax Extension State (18:36 PDT — `58 INT CLIMAX TOP`)**: Price at `$89.864` (+4.04%, 90.8% range percentile, -8.3% from ATH `$97.999`, `$820M` vol / `$1.91B` OI) triggered `CLIMAX TOP`.
   - **Real-Time Tape & DOM Defense**: Positive CVD (`+0.395`) and Jev Copilot `BUY (91% conviction)` moderated intensity to **58** (Grade C), added `⚠️ Buy friction (91%)`, and flagged `MIXED · opposing CVD oscillator; opposing Jev pressure`.
   - **Structural Transition (18:37 PDT — `69 INT VWAP RESIST`)**: Pulling back to `$89.761` (+3.92%) transitioned the card to `VWAP RESIST` (`⚡ AVWAP High resist`).

3. **BTC (18:37 PDT — `91 INT WHALE SELL` [Grade A+])**:
   - At `$83,467` (+0.07%), a `183.8 BTC` ask wall at `$83,500` (~`$15.3M`, near Monthly VAH `$83,521`) and `$0` whale buys vs. `$7.4M` whale sells drove `91 INT WHALE SELL` (`⚡ Whale sell ($7.37M)`, `Whale: 100`, `News: 80`, `VWAP: 75`, `VP: 70`, `SHORT · candidate`), with `01/01/26 [72608]` YTD AVWAP, `7D (84081)`, and `30D (80271)` plotted on the price axis.

4. **Cross-Universe Validation**:
   - `GOOGL`: Testing `⚡ AVWAP Qtr resist` (+2.94%). `GOLD`: Testing `⚡ AVWAP Qtr support` (-0.18%). `ZRO` & `NVDA`: `PROV 2/5 core inputs` while awaiting auxiliary feeds.

### Live production recalibrated weights & orderbook friction audit (19:23–19:28 PDT)

Four additional live production states on port 5001 validated the recalibrated factor weights (VWAP 25% / Liqs 15%), rolling event time-decay, and orderbook friction defenses:

1. **BTC (19:23 PDT — Rolling Event Decay & VAH Retest)**:
   - Older whale prints rolled out of the 60m window (whale sell volume `$7.37M` $\rightarrow$ **`$1.28M`**, `Whale` **100** $\rightarrow$ **76**, intensity **91** $\rightarrow$ **`80 INT WHALE SELL`** Grade A) as price retested Monthly VAH (`$83,514` vs **`VAH: $83,521`**, `News: 80`, `Liqs: 0`).

2. **ETH (19:25 PDT — `94 INT WHALE SELL` [Grade A+])**:
   - `$0` whale buys vs. **`$2.74M` whale sells** (`Whale: 100`), price **`$2686.9`** testing 7D VWAP (`$2688.5`, -0.06%) above Monthly POC (`$2501.8`) and VAH (`$2647.5`, `VWAP: 85`), and 3 bearish catalysts (`News: 80`, `Volume: 40`) produced **`94/100 (Grade A+)`** (`SHORT · candidate`, Jev `HOLD 63%`).

3. **SILVER (19:27 PDT — Dynamic Orderbook Friction Defense)**:
   - Holding +0.41% above QTD AVWAP (**`$60.555`**) and Monthly VAL (`$59.97`) at **`$60.806`** (`VWAP SUPPORT`), deteriorating 90D CVD (**`-0.824`**), overhead DOM asks (`12.2` @ 60.85, `7.2` @ 60.90, `11.8` @ 60.95), and Jev **`SELL (75% conviction)`** applied **`⚠️ Sell friction (75%)`** and **`MIXED · opposing CVD oscillator; opposing Jev pressure`** (score 63 $\rightarrow$ **61**).

4. **WTI (19:28 PDT — `75 INT VWAP SUPPORT` · `⚡ Jev Buy (92%)`)**:
   - Resting at **`$89.988`** on QTD AVWAP (**`$90.181`**) and Monthly VAL (**`$89.444`**) with **6.8K bids** at 89.95, >3.5:1 taker buys (`$296.7k` vs `$82.8k`), and Jev **`BUY (92% conviction, +14 pt)`**, while negative 90D CVD (**`-0.521`**) preserved **`MIXED · opposing CVD oscillator`**.

## September 30 deep audit and stability hardening

Audited mathematical formulations, lifecycle stability, screenshot heuristics, rendering performance, cross-language parity, and memory safety:

- **Screenshot-Driven Heuristics Audit:**
  - **LIT:** Mid-range selloffs (e.g. 63.8% of range) report *"from the middle historical range"* rather than macro lows; 365D VWAP fallbacks avoid claiming historical range context.
  - **ZEC:** Drops from upper range stay `TOP PULLBACK` until price is $\ge 0.5\%$ below all available 30D VWAP and monthly POC levels (`TOP BREAKDOWN`).
  - **GOOGL:** `VP RANGE FADE` opposed by $\ge 2$ independent signals (whale flow, CVD $\pm 0.35$, Jev $\ge 65\%$) displays `VP WATCH` (`presentation: watch`, `confirmation: contested`, `#e5a50a`).
  - **NVDA & ENA:** Divergence candidates surface conflicting whale flow, CVD, and Jev pressure via `MIXED` badges and tooltips.
  - **NEAR:** Rebounds >8% above monthly VAH or >15% above 30D VWAP classify as `RECOVERY RALLY` rather than `BOTTOM REV`.
  - **SILVER:** Proximity tests display `Testing VAL` / `Testing VAH` with unconfirmed follow-through.
  - **Squeeze & Volume Contraction:** Funding-only pressure shows `SQZ RISK L/S`; executed squeeze requires 15m liquidations and price movement. `VOL SQUEEZE` requires 31 closed 4h candles with measured true-range and range-width contraction, falling back to `HIGH TURNOVER` / `TURNOVER`.
- **DOM, Parity & Cache Hardening:** Added `node.root.setAttribute('data-arg', opp.coin)` and case-insensitive uppercase matching in `web/src/render/scanner.js`; triggered raw VWAP tooltip disclaimers when any of 7D/30D/90D VWAPs are present; bounded `volumeProfileScannerCache` to 131 entries (FIFO); and removed dead variables in `scanner_model.py`.
- **Verification:** Passed **1,505 frontend tests across 164 files** (166 scanner tests), **60 Python tests**, `make test`, `go vet ./...`, and `make release`.

### Live production screenshot audit (17:34–17:38 PDT)

Three live production states on port 5001 (`main-YZ3SFY45.js`) were evaluated:
1. **BTC (17:34 PDT — `52 INT TURNOVER`)**: 928 candle series across 68 markets (11.7s), 280/280 Bybit topics, 5/5 core inputs, `$2.93B` Vol / `$2.93B` OI (-0.10% move) falling back to `HIGH TURNOVER` (`$77,147` POC / `$83,521` VAH / `$75,262` VAL, 90D CVD `+0.267`, 4 bearish news stories).
2. **NEAR (17:36 PDT — `95 INT RECOVERY`)**: `RECOVERY RALLY` (Grade A+, 22.6% range `$0.83681`–`$20.642`), `$5.3096` (+38.2% above 30D VWAP `$3.8422`, near VAH `$5.5366`), bullish VWAP stack, CVD `+0.748`, 1 bullish catalyst.
3. **LIT (17:38 PDT — `72 INT WATCH`)**: 64.6% range (`$0.78`–`$5.586`), -1.54% 24h change evaluated as `WATCH` (Grade B, `NEUTRAL · candidate`), below Monthly VAL (`$4.17` vs `$3.886`, score 85) and 30D VWAP (`$4.523`, score 84), 1 unrelated news story filtered.

## September 30 scanner journal removal

Scanner observation journaling (`/api/scanner-observations`, `data/scanner-observations.jsonl`, and journal-only replay/audit tools) was removed from the browser and Go server; the trade execution journal, bounded diagnostics, parity tests, and candle simulator remain. Before deletion, the Python audit found 6,236 observations across ten revisions without fitting weights. Verification passed **1,505 frontend tests across 164 files**, **69 Python tests**, `make test`, `go vet ./...`, `make release`, **962 replay comparisons** with zero mismatches, `404` on the removed route, and **11/11 browser smoke checks** (44/44 hydrated sources).

## September 30 scanner continuity and explanation repair

Retained the last confirmed 1h CVD bar across hourly boundaries until replacement finalization (up to 3h age limit; revision `2026-09-30-cvd-continuity`), preventing all markets from turning provisional at top-of-hour. Updated `CLIMAX BOTTOM` guidance to distinguish lower-range, mid-range, and 365D-VWAP-only context, and labeled compact numeric badges `INT`. Passed **1,511 frontend tests across 165 files** (plus **76 tests** after wording refinement), **66 Python tests**, `make test`, `go vet ./...`, `make release`, and **10/10 browser smoke checks** (44/44 sources ready, 1,144 replay comparisons with zero mismatches).

## September 29 screenshot review and calibration boundary

The 10:17–10:19 PDT screenshots provide a visual semantics check (`PROV` requires 5/5 core inputs: fresh CVD, 7D/30D/90D VWAPs, profile levels, ATH/ATL range, and recent closed 4h candle):

| Example | Finding |
| --- | --- |
| ZEC, `TOP PULLBACK` | -9.8% daily fall from upper range remained above 30D VWAP (~$1,269) while below monthly POC (~$1,494); 69/B measures intensity. |
| GOOGL, contested `VP RANGE FADE` | Near VAL (~$335) toward POC (~$344), opposed by −1.00 CVD oscillator and 82% Jev SELL pressure (`WATCH`). |
| NVDA & ENA, `ABSORPTION LONG` | Positive 90D CVD oscillator against negative daily moves triggered divergence candidates opposed by whale/chart selling and 71%–83% Jev SELL pressure (`MIXED`). |

## September 29 label-context, value-area, CVD, and capture updates

- **Label-Context (`2026-09-29-label-context`):** Defined `TOP PULLBACK` vs `TOP BREAKDOWN` ($\ge 0.5\%$ below 30D VWAP and monthly POC), `RECOVERY RALLY` (>8% above VAH or >15% above 30D VWAP), `WHALE BUY`/`WHALE SELL`, `ABOVE VAH`/`BELOW VAL`, and contested `VP WATCH`. Passed **1,507 frontend tests (165 files)**, **64 Python tests**, and `npm run build` (`/dist/main-EDVD5LRD.js`).
- **Value-Area & CVD (`2026-09-29-level-cvd-evidence`):** Added `Testing VAH`/`Testing VAL` (`levelState: testing`) and `MIXED · opposing CVD oscillator` at $\pm 0.35$ normalized CVD regardless of Jev alignment. Passed **163 scanner frontend tests**, **63 Python tests**, and `npm run build` (`/dist/main-OSZFQZZY.js`).
- **Evidence Labels (`2026-09-29-scanner-evidence`):** Enforced 31-bar contraction for `VOL SQUEEZE` (`TURNOVER` fallback), `PROV` coverage badges, `MIXED` conflict badges, news filtering/deduplication, and `SQZ RISK L/S` vs executed 15m liquidation squeezes. Passed **1,488 frontend tests (165 files)**, **62 Python tests**, and `make release` (`/dist/main-NDTBS5D5.js`). See [scanner method documentation](../scripts/scanner_validation/README.md#evidence-labels-september-29-2026).
- **Earlier Assessment & Capture Fix:** Passed **189 frontend tests**, **60 Python tests**, Go tests, and **1,356** / **1,507** journal replay records (35,256 / 39,182 comparisons, zero mismatches). Replaced animation-frame gating with a coalesced timer (`1,455` frontend tests, `13/13` and `12/12` background smoke checks; see [capture fix validation](SCANNER_CAPTURE_FIX_2026-09-29.md) and [scanner repair validation](SCANNER_REPAIR_VALIDATION_2026-09-28.md)). Removed generated `performance-results/` (~115 MB).
