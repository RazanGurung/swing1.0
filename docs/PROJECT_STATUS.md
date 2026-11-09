# Project Status

## November 4, 2026 — Scanner Stabilization, 2R–3R Swing Targets, $25M OI Floor & 5–10% Move Backtesting Audit

Comprehensive architectural stabilization, signal hierarchy re-ordering, mathematical swing target generation, and multi-horizon backtesting audit across [`web/src/services/scanner-service.js`](../web/src/services/scanner-service.js), [`web/src/render/scanner-detail.js`](../web/src/render/scanner-detail.js), and [`scripts/scanner_validation/scanner_model.py`](../scripts/scanner_validation/scanner_model.py):
- **False-Flipping Remediation (The BTC 30D Resistance Scenario)**:
  - Fixed root cause where BTC at $80,617 testing 30D VWAP resistance ($81,265) flipped from `SHORT WATCH` to `LONG WATCH` on a momentary 2.1-minute taker trade ($13.30M buy volume):
    - **Structural Level Gating**: Gated generic `WHALE_ACCUMULATION` by `!isTesting30dResist && !isTesting90dResist && !hasAvwapResist && !isMacroHighRange`. Large taker buys into overhead structural resistance reflect resistance testing or trapped buyers, not trend accumulation.
    - **Symmetric Support Gating**: Gated `WHALE_DISTRIBUTION` by `!isTesting30dSupport && !isTesting90dSupport && !hasAvwapSupport && !isMacroLowRange`.
    - **Hierarchy Precedence**: Re-ordered classification hierarchy so structural tests (`VWAP_RESIST`, `VWAP_SUPPORT`) precede generic taker orderflow (`WHALE_ACCUMULATION`, `WHALE_DISTRIBUTION`).
    - **Contested Directional Gating**: Updated `isOpposingDirection` and `challengerIsDecisive` to require `!isOppContested`. Opposing contested watch noise (bearish news sentiment, CVD headwinds, or `NEUTRAL_WATCH`) is prevented from deleting or overwriting established swing candidates.
- **$25M Open Interest Liquidity Floor**:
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
  - Cleared temporary Vitest caches, smoke logs, `.DS_Store`, and `__pycache__` artifacts.
- **Verification**:
  - **98 / 98 Python model tests passed (100%)** in `scripts/scanner_validation/`.
  - **305 / 305 Vitest scanner tests passed (100%)** across 9 test suites.
  - Production build compiled to [`web/dist/main-7XQE6O2G.js`](../web/dist/main-7XQE6O2G.js) and actively serving on port 5001.

## November 3, 2026 — Production Telemetry Verification (11-Screenshot Audit & Archive Pruning)

Verified live deployment on port 5001 across 11 diverse instruments (`HYPE`, `CL`/`WTI`, `AAPL`, `SPCX`, `GOOGL`, `BTC`, `SNDK`, `INTC`, `SKHX`, `XYZ100`, `SILVER`) captured from the live terminal at 11:42 AM – 11:43 AM:
- **Live Invalidation & DCA Telemetry Active**:
  - Live modal cards output exact percentage distance and structural buffer:
    - `CL / WTI`: `INVALIDATION $100.14 (+4.3%)` directly above the 7D VWAP cluster ($99.96).
    - `SPCX`: `INVALIDATION $135.22 (-4.3%)` beneath the Monthly VAL ($134.62) support floor.
    - `GOOGL`: `DCA BOUNDARY $266.22 (-5.0%)` across massive weekly CVD absorption.
    - `INTC`: `DCA BOUNDARY $57.661 (-4.5%)` at Monthly VAL ($59.44).
    - `SNDK`: `DCA BOUNDARY $1221.50 (+9.8%)` into 7D VWAP resistance ($1222.50).
    - `XYZ100`: `DCA BOUNDARY $29311 (+3.8%)` beneath 30D VWAP envelope ($29683).
- **Institutional Conflict Interventions**:
  - `BTC ($77,675)` held in **`SHORT WATCH`** because **$81.31M in whale buys** opposed shorting resistance.
  - `SILVER ($49.703)` paused in **`LONG WATCH`** when whales reduced $-\$4.34\text{M}$ and taker sellers surged to $32.4\text{M}$.
  - `HYPE ($85.876)` demoted from breakout to **`NO BIAS WATCH`** as continuation stalled, preventing false-breakout traps.
- **Deep Pruning & Optimization**:
  - Pruned 124 superseded build chunks and intermediate bundles (~1.94 MB freed).
  - Maintained single active entry bundle: `dist/main-YRY3E3HF.js` (70 reachable assets, zero dead code or orphaned chunks).
  - Removed old smoke test run directories and purged `__pycache__` and `.DS_Store` artifacts.
- **Verification**:
  - **90 / 90 Python model tests passed (100%)**.
  - **286 / 286 Vitest scanner tests passed (100%)**.

## November 3, 2026 — Volatility Band Integration, Contextual Invalidation Telemetry & Tier 1 Macro Trend Gating

Implemented 4 high-impact scanner optimizations across [`web/src/render/scanner-detail.js`](../web/src/render/scanner-detail.js), [`web/src/services/scanner-service.js`](../web/src/services/scanner-service.js), and [`scripts/scanner_validation/scanner_model.py`](../scripts/scanner_validation/scanner_model.py), verified against live terminal screenshots:
- **$\pm 1\sigma$ and $\pm 2\sigma$ Volatility Envelope in Detail Modal**:
  - Exposed computed 30-day standard deviation metrics in the detail modal's VWAP table: `30D volatility (σ)` (dollar amount and percentage), `30D bands (±1σ)` (68% normal value area), and `30D extreme (±2σ)` (95% statistical extreme).
  - Visually anchors invalidation stops directly against the $+1\sigma$ volatility boundary on screen.
- **Contextual Invalidation & DCA Distance Telemetry**:
  - Invalidation and DCA boundary labels now output exact real-time percentage distance and $\sigma$-multiple structural buffer:
    - e.g. `INVALIDATION: $99.832 (+4.2% · 0.6σ buffer)`
    - e.g. `DCA BOUNDARY: $47.209 (-5.0%)`
  - Eliminates mental math and gives retail traders immediate structural backing for risk placement.
- **Price Discovery Volume Profile Context**:
  - Annotated volume profile during breakouts above historical value area high (VAH) as `Price discovery · Value area expansion`.
  - Prevents lower profile factor scores in all-time high expansions (like HYPE) from indicating weakness.
- **Tier 1 Macro Trend Soft Conflict Gating Refinement (The BTC Scenario)**:
  - Differentiated hard orderflow conflicts (opposing whale wallet accumulation, breaking toxic news headlines, opposing Copilot friction) from soft lagging indicators (weekly CVD trend / divergence).
  - In validated macro trends (`isMacroBullStack` or `isAvwapBullStack` with score $\ge 55$), an opposing weekly CVD trend no longer hard-demotes the asset to dead `WATCH`.
  - Instead, retains directional bias and routes the setup into a disciplined scale-in (**`MID_DCA` Tranche 2**) with an adaptive $\sigma_{30\text{d}}$ boundary and explicit risk advisory (`CAUTION: weekly CVD trend is lagging; scale lightly; await confirmation candle`).
- **Full Parity & Test Suite Verification**:
  - **90 / 90 Python model tests passed (100%)** in `scripts/scanner_validation/`.
  - **286 / 286 Vitest scanner tests passed (100%)** across all 9 web suites.
  - Production build compiled cleanly (`npm --prefix web run build`).

Comprehensive mathematical invariant synchronization, live orderflow noise filtering, and telemetry stabilization across [`web/src/services/scanner-service.js`](../web/src/services/scanner-service.js) and [`scripts/scanner_validation/scanner_model.py`](../scripts/scanner_validation/scanner_model.py), tailored for retail swing positions holding 1 day to 2 months:
- **Mathematical Invariant Boundary Guards**:
  - Enforced strict directional clearance on all invalidation and scale-in prices:
    - Long invalidation prices are strictly capped at $\min(\text{currentPx} \times 0.985, \text{supportResistanceLevel} \times 0.99)$, ensuring $\ge 1.5\%$ structural buffer below spot and preventing inverted or sub-tick stops.
    - Short invalidation prices are strictly floored at $\max(\text{currentPx} \times 1.015, \text{supportResistanceLevel} \times 1.01)$, guaranteeing stops sit safely above spot and broken levels.
    - Symmetrized all DCA boundary price formulas across both Python and JavaScript runtimes (`BOTTOM_REV`, `RECOVERY_RALLY`, `VWAP_SUPPORT`, `VWAP_RESIST`, `VP_RANGE_FADE`, `CLIMAX_BOTTOM`, `CLIMAX_TOP`).
- **Copilot Neutral `HOLD` Orderflow Demotion Remediation**:
  - Identified and repaired an orderflow false-conflict bug where breakout/breakdown archetypes (`VP_VAL_BREAK`, `VP_VAH_BREAK`, `BREAKOUT_LONG`, `BREAKDOWN_SHORT`) were demoted to `WATCH` whenever the intraday DOM Copilot idled at neutral `HOLD` with $\ge 60\%$ conviction.
  - Removed neutral `HOLD` from orderflow opposition logic. Verified on live terminal charts: `ETH` (HOLD 62%), `CRCL` (HOLD 61%), and `SPACEX` (HOLD 65%) now promote cleanly to `CANDIDATE` and `CONFIRMED` stages without false orderflow conflict warnings.
- **Background-Tab Smooth Exponential Conviction Half-Life**:
  - Replaced the harsh 180-second step-function cache expiration cliff with `freshCopilotSignal`, introducing a 2-minute exponential half-life decay ($\exp(-\Delta t / 120\text{s})$) between 3 and 10 minutes.
  - Completely eliminated the discrete 10–12 point score jumps and vertical card reordering that previously occurred when switching between active and background tabs.
- **Expanded Sidebar Ranking Hysteresis (2.0 Points)**:
  - Widened the score difference deadband in `compareScannerOpportunities` from 1.5 to 2.0 points, preventing adjacent opportunity cards from swapping positions on micro-tick volume delta jitter while being reviewed.
- **Institutional Conflict Protection**:
  - Verified across 31 live terminal screenshots that real conflicts reliably quarantine risky setups in `WATCH`:
    - Taker buyer absorption halted false breakdowns on `AAPL` (77.3% buys) and `XYZ100` (70.7% buys).
    - Higher-timeframe weekly CVD bullish trends halted counter-trend shorting on `SILVER`.
    - Sampled institutional wallet accumulation successfully countermanded the raw $25.26M exchange tape sell print on `BTC`.
- **Exhaustive Validation & Cleanliness**:
  - **90 / 90 Python reference model tests passed (100%)** in `scripts/scanner_validation/`.
  - **285 / 285 Vitest scanner tests passed (100%)** across 9 test suites.
  - **28 / 28 Go server packages passed (100%)** with `0 errors` on `go vet`.
  - Production frontend bundle rebuilt (`main-LB5HDLCY.js`, `styles-HZCP5HXM.css`) and 62 stale asset chunks pruned (~965 KB freed).

## November 1, 2026 — Scanner Hardening, Telemetry Synchronization & Volatility Adaptability

Comprehensive logic hardening and edge-case repair across [`web/src/services/scanner-service.js`](../web/src/services/scanner-service.js) and [`scripts/scanner_validation/scanner_model.py`](../scripts/scanner_validation/scanner_model.py) to guarantee zero low-timeframe whiplash while responding immediately to high-volatility regime shifts:
- **Schmitt-Trigger Level Hysteresis (Eliminating Micro-Tick Flip-Flops)**:
  - Repaired a single-threshold deadband trap where assets in established `VWAP_SUPPORT` or `VWAP_RESIST` toggled into `NO BIAS WATCH` on 1-second price touches within $\pm 10$ bps.
  - Implemented asymmetric Schmitt-trigger hysteresis: established setups are held and protected through level retests until price breaks decisively past the invalidation threshold.
- **Setup Stickiness Telemetry Synchronization**:
  - Eliminated desynchronization where setup stickiness reverted a challenger archetype back to `prevSetup` but left `invalidationPrice`, `supportResistanceLevel`, `executionProfile`, and tactical notes pointing to the rejected challenger.
  - `scannerSetupHistoryByCoin` now saves and completely restores the full state tuple (`invalidationPrice`, `supportResistanceLevel`, `executionProfile`, `signalStageReason`, and `tacticalPlay`).
- **Urgent Regime Shift Fast-Track (Eliminating Volatility Sluggishness)**:
  - Previously, `isStructuralBreak` only recognized 4 breakout archetypes, trapping acute market emergencies behind 60-second stickiness buffers if the score jump was $< 8$ points.
  - Added `isUrgentRegimeShift` encompassing `CLIMAX_TOP`, `CLIMAX_BOTTOM`, `LIQ_FLUSH`, `TOP_BREAKDOWN`, `LIQ_SWEEP_REV`, and short/long squeezes, bypassing stickiness instantly when genuine market shocks occur.
- **Adaptive EMA Score Smoothing**:
  - Replaced static $\alpha = 0.25$ filter with an adaptive EMA: holds calm $\alpha = 0.25$ during range chop for rock-solid stability, but jumps to $\alpha = 0.75$ on volatility jumps $\ge 12$ points or urgent regime shifts, snapping composite scores to Grade A instantly without a 6–8 second lag.
- **Falling-Knife vs. Directional Ranking Guardrails**:
  - Enforced ranking quality priorities in `computeScannerRankingQuality` (`priority: 1` watch vs `priority: 2` / `4` directional candidates), ensuring unabsorbed liquidation waterfalls (`LIQ_FLUSH`) cannot crowd out verified directional swing setups.
- **Full Parity & Test Suite Verification**:
  - **244 / 244 Vitest tests passing (100%)** across 7 test suites.
  - **62 / 62 Python model tests passing (100%)** in `scripts/scanner_validation/test_scanner_model.py`.
  - Rebuilt production bundle (`main-SUQZXFZB.js`, `styles-HZCP5HXM.css`) active on port 5001.

## November 1, 2026 — 1-Day to 1-Month Swing Horizon Stabilization & Ranking Hysteresis

Full re-alignment of the scanner engine to the intended **1-Day to 1-Month Swing Horizon**, eliminating micro-scalping / market-making flip-flops across [`web/src/services/scanner-service.js`](../web/src/services/scanner-service.js) and [`scripts/scanner_validation/scanner_model.py`](../scripts/scanner_validation/scanner_model.py):
- **Diagnosed Flip-Flop Drivers**:
  - `NEAR` toggling between `VP RANGE FADE` and `VWAP SUPPORT` on a $0.004 (0.09%) micro-price move due to a loose 3.0% 90D VWAP proximity window and VWAP support overriding the primary Value Area Low fade.
  - `WTI` ($100.84) falsely claiming `Raw 30D support (+3.9%)` when price was almost 4% away from 30D VWAP while failing 7D VWAP and Monthly AVWAP overhead.
  - `DRAM`, `SKHY`, and `HYPE` score jumping by 11–15 points whenever ephemeral 15-second Copilot orderbook prints appeared or vanished.
  - Sidebar cards separated by < 1 point continuously swapping positions on every 1-second interval.
- **Architectural Solutions Implemented**:
  1. **Multi-Day Level Proximity & Obstacle Gating**: Tightened 7D/30D/90D support distance to $\le 2.0\%$, with mandatory overhead obstacle clearance (blocked if price is trapped below 7D VWAP or Monthly AVWAP by $> 0.5\%$).
  2. **Volume Profile Waterfall Precedence**: Moved `VP_RANGE_FADE` ahead of generic `VWAP_SUPPORT` and `VWAP_RESIST`, ensuring high-conviction boundary setups at VAL and VAH persist.
  3. **Setup Hysteresis / Stickiness**: Added `scannerSetupHistoryByCoin` to maintain active swing setups across micro-ticks as long as direction is unchanged, price remains in zone ($\Delta P < 3.0\%$), and no structural break occurs.
  4. **Score Temporal Smoothing (EMA)**: Applied $\alpha = 0.25$ filter over 1-second sample frames to eliminate score twitching.
  5. **Sidebar Ranking Hysteresis**: Added a 1.5-point deadband (`lastScannerRankings`) in `compareScannerOpportunities`, stopping vertical card shuffling.
- **Verification**:
  - **244 / 244 Vitest tests passing (100%)** across 7 test suites.
  - **62 / 62 Python twin model tests passing (100%)**.
  - Production bundle rebuilt (`main-O73H6YZ4.js`) and verified active on port 5001.
  - See [Scanner Correctness Audit Report](SCANNER_CORRECTNESS_AUDIT_2026-11-01.md).

Multi-timeframe hierarchy and deadband stabilization deployed across [`web/src/services/scanner-service.js`](../web/src/services/scanner-service.js) and [`scripts/scanner_validation/scanner_model.py`](../scripts/scanner_validation/scanner_model.py) to eliminate micro-tick flip-flopping across moving VWAP/AVWAP references:
- **Root Cause & Structural Dynamics**:
  - Live terminal crosschecks (BTC toggling between `SHORT WATCH VWAP RESIST` at $78,130 and `LONG WATCH VWAP SUPPORT` at $78,290 within 10 minutes on a +$160 tick; SILVER straddling at $49.907; SKHX breakouts) pinpointed zero-crossing instability on tightly clustered reference lines (Weekly AVWAP $78,262 vs 90D VWAP $78,212 vs Monthly AVWAP $77,973).
  - Microstructure noise was prematurely inverting trade direction, stop losses, and DCA boundary grids without directional clearance or higher-timeframe trend alignment.
- **3-Tier Multi-Timeframe Hierarchy Implemented**:
  - **Tier 1 (Macro Trend Alignment)**: Multi-horizon regime gating (`vwap7d` vs `vwap30d` vs `vwap90d` and AVWAP stacks). In intermediate downtrends (`vwap7d < vwap30d`), standalone counter-trend support bounces are gated into `WATCH` unless validated by confirmed institutional flow (`WHALE_ACCUMULATION`, `CVD_DIVERGENCE`, or `BOTTOM_REV`). In intermediate uptrends (`vwap7d > vwap30d`), counter-trend resistance shorts are gated unless validated by top exhaustion.
  - **Tier 2 (Deadband Hysteresis & Level Straddle Detection)**: Implemented `VWAP_DEADBAND_PCT = 0.10%` to `0.15%` (10–15 bps). Prices hovering within the deadband are recognized as `isStraddlingVwap`, suppressing premature directional flip-flops and routing to `ARCHETYPES.WATCH` with trigger tag `Level straddle (±15bps)`.
  - **Tier 3 (Microstructure & Flow Modulation)**: Orderbook friction, whale net delta, and news sentiment dynamically calibrate stage confidence (`WATCH` vs `EARLY_DCA` vs `MID_CONFIRM`).
- **Empirical Backtest Metrics (40,000+ Candles across 10 Markets)**:
  - Directional flip churn reduced by **46.9%** (1,543 -> 820 flips).
  - Rapid 1–2 bar whip-saws reduced by **55.4%** (370 -> 165 rapid flips).
  - 48h Mean Net Return increased by **+22.9%** (+0.1314% -> +0.1615%).
  - Profit Factor increased from **1.061 -> 1.072**.
- **Verification & Deployment**:
  - **241 / 241 Vitest unit & audit tests passed (100%)** across 7 test suites, including new BTC clustered AVWAP straddle regression tests in [`scanner-deep-audit.test.js`](../web/src/services/__tests__/scanner-deep-audit.test.js).
  - **62 / 62 Python model tests passed (100%)** in [`test_scanner_model.py`](../scripts/scanner_validation/test_scanner_model.py), ensuring complete mathematical parity.
  - Resolved `MISPRICING_ARB` ("HL SESSION GAP") polling ping-pong across synthetic equities (`DRAM`, `MU`, `SKHY`, `SPACEX`, `SNDK`, `INTC`) by demoting session gap evaluation beneath actionable technical setups and extending background Copilot friction signal TTL.
  - Production bundle rebuilt and pruned (`main-24KHUSRO.js`), live on port 5001.
  - See [Scanner Correctness & Hierarchy Audit Report](SCANNER_CORRECTNESS_AUDIT_2026-11-01.md).

## November 1, 2026 — Scanner deep correctness audit, stop-loss invariant repairs, and live telemetry calibration

Deep correctness audit and live terminal verification across [`scanner-service.js`](../web/src/services/scanner-service.js), the 238-test unit harness, and the active production server on port 5001 (PID 98345):
- **Stop-Loss Invalidation Price Invariant Bounding**:
  - Eliminated dangerous stop-loss inversion across `MOMENTUM_LONG`, `MOMENTUM_SHORT`, `BOTTOM_REV`, `RECOVERY_RALLY`, `CLIMAX_BOTTOM`, and `CLIMAX_TOP`.
  - Constrained all long stops strictly `< currentPx` (`Math.min(currentPx * 0.985, level * 0.99)`) and all short stops strictly `> currentPx` (`Math.max(currentPx * 1.015, level * 1.01)`), preventing immediately triggered stops when indicators sit on the opposite side of market price.
- **DCA Safety Boundary Inversion Hardening**:
  - Bound all DCA grid boundaries across `CLIMAX_BOTTOM`, `CLIMAX_TOP`, `VWAP_SUPPORT`, `VWAP_RESIST`, and `VP_RANGE_FADE` strictly to their designated side of the market (`currentPx * 0.95` floor for longs, `currentPx * 1.05` ceiling for shorts).
- **Squeeze Funding String Normalization**:
  - Removed duplicate `* 100` multiplication factor in squeeze explanation copy, correcting a 100x display magnification artifact (e.g. `-0.025%/h` previously displayed as `-2.500%/h`).
- **Climax Top Rejection & Capitulation Bottom Confirmation**:
  - Forwarded candidate closed bars from `activeCandle || compressionCandles.at(-1)` into `classifySignalStage`, enabling blow-off climax tops printing bearish rejection candles (`close < open`) to confirm into `EARLY CONFIRM`.
  - Added bullish reversal candle confirmation for `CLIMAX_BOTTOM` (`close > open`), graduating panic capitulation flushes into `EARLY CONFIRM` with technical stops anchored beneath the panic low.
- **Archetype Precedence & Institutional Flow Protection**:
  - Prioritized executed orderbook whale absorptions (`isWhaleAbsorption` / `isWhaleAbsorptionShort`) over generic oscillator distance proxies (`CVD_LONG` / `CVD_SHORT`).
  - Prioritized `WHALE_ACCUMULATION` and `WHALE_DISTRIBUTION` over generic `VWAP_SUPPORT` / `VWAP_RESIST`, ensuring high-conviction whale footprints are not masked as generic VWAP tests.
  - Added rich `LATE DCA` telemetry anchored directly to the institutional print price.
  - Calibrated active whale flow weighting and lifted hierarchical flow peak coefficient (`0.40` to `0.55`), restoring suppressed consolidation scores (e.g. ZEC with $1.98M whale buy calibrated from 39 to 71).
- **Bearish CVD Divergence Calibration & Context-Aware Phrasing**:
  - Symmetrized bearish CVD divergence in `computeCvdScore` to `change24h >= 2.0 && v <= -0.35`, capturing +2% to +4% counter-trend dead-cat bounces.
  - Refined stage profile copy to dynamically report "on rally" for positive expansion and "from below" for negative drift.
- **Live Screenshot & Test Verification**:
  - **238 / 238 scanner tests passed (100%)**, including 9 new regression tests in [`scanner-deep-audit.test.js`](../web/src/services/__tests__/scanner-deep-audit.test.js).
  - Crosschecked across 16 live terminal screenshots from port 5001 verifying `SKHX` confirmed breakout (`MID CONFIRM`, stop `$1026.7`), `HYPE` weekly bear divergence vs $3.75M large sells, `WTI` and `BTC` news conflict defense in `WATCH`, and `DRAM` dynamic promotion to `VWAP RESIST`.
  - Production bundle rebuilt in 106ms (`main-JJEYBWV5.js`) and 31 stale chunks pruned.
  - See [Scanner Correctness Audit Report](SCANNER_CORRECTNESS_AUDIT_2026-11-01.md).

## October 31, 2026 — Scanner systematic parity, intra-week trading horizon, and cache hardening

Comprehensive audit and systematic remediation of market opportunity scanner long/short parity across [`scanner-service.js`](../web/src/services/scanner-service.js) and its Python twin [`scanner_model.py`](../scripts/scanner_validation/scanner_model.py):
- **Intra-Week Trading Horizon Alignment (2–7 Days)**:
  - Eliminated multi-year inception anchor distortion where lifetime ATH/ATL locked 77.4% of tokens into low-range status based on 2021 market cycles.
  - Replaced lifetime extremes with rolling 365-day candle extremes (`highPrice` / `lowPrice` within 365 days) and current tax-year anchors (`avwapYtdHigh`, `avwapYtdLow`).
  - Restored natural dynamic range to cyclical altcoins while honoring structural multi-month and yearly cycle levels relevant to intra-week swing traders.
- **Bidirectional Tactical VWAP Horizons**:
  - Implemented `isTesting7dResist` (`distTo7dPct` between `-3.5%` and `0%` with `change24h > 1.0`), balancing `isTesting7dSupport` for intra-week mean reversion and range fading.
  - Implemented `isTesting30dSupport` (`distTo30dPct` between `0%` and `+4.0%` with `change24h < 1.5`), balancing `isTesting30dResist` for monthly pullback defenses.
  - Symmetrized collision resolution, VWAP scoring proximity, and active reference level reporting (`activeVwapSupportLevel` / `activeVwapResistLevel`) across 7D, 30D, 90D, and Anchored VWAP horizons.
- **Directional Squeeze Parity & Systematic Asymmetry**:
  - Maintained natural market asymmetry (long liquidation cascades drop rapidly via `LIQ_FLUSH`, short squeezes grind upward with positive funding penalty).
  - Aligned squeeze execution requirements: `hasLongSqueezeExecution` requires `funding > 0.015`, preventing standard liquidation flushes with normal funding from misclassifying as long squeezes.
  - Symmetrized extreme momentum checks: `isHealthyMomentumShort` requires valid distance bounds (`distTo30dPct !== null && distTo30dPct < 0 && distTo30dPct >= -14.0`) matching long breakout criteria.
- **Indicator Cache & Pipeline Hardening**:
  - Explicitly propagated `avwapYtdHigh` and `avwapYtdLow` into `coinIndicatorCache` and `finalIndicators`, eliminating caching omissions during multi-pass evaluations.
  - Verified 100% parity between JavaScript client and Python validation models across all 11 factors.
- **Verification & Test Suite Health**:
  - **202 / 202 Vitest suites passed (1,988 tests, 100%)** including 229 dedicated scanner tests (`scanner-service.test.js`, `scanner-audit.test.js`, `scanner-accuracy.test.js`, `scanner-repair.test.js`, `scanner-ranking.test.js`, `scanner-incremental.test.js`).
  - **89 / 89 Python validation tests passed** in `scripts/scanner_validation`.
  - Full Go race packages and backend build compiled cleanly.
  - See [Scanner Symmetry Audit Report](SCANNER_CORRECTNESS_AUDIT_2026-10-31.md).

## October 31, 2026 — Workspace compression and dist cleanup

- Executed automated asset graph pruning via [`scripts/prune_dist.mjs --write`](../scripts/prune_dist.mjs), identifying reachable assets from `index.html` and removing 31 unreferenced hashed JS chunks and bundles (474.8 KB reclaimed).
- Cleared disposable caches (`node_modules/.vite`, `web/node_modules/.vite-temp`, `__pycache__`, `.DS_Store`).
- Verified zero broken module imports or runtime regressions; production bundle builds in under 100ms.
- Archived pre-October 28 historical status sections into [`PROJECT_STATUS_HISTORY.md`](PROJECT_STATUS_HISTORY.md), reducing documentation bloat while preserving full audit history.
- See [Compression Cleanup Summary](COMPRESSION_CLEANUP_2026-10-08.md).

## October 30, 2026 — Signal stage differentiation, uniform grayscale palette, and backtest calibration

- **6-Stage Signal Differentiation (`EARLY_DCA` vs `CONFIRMED`)**:
  - Classified market opportunities into `CONFIRMED` (directional moves with verified structural support/resistance defense and technical stop-loss invalidation) versus `EARLY_DCA` (statistical dislocations, capitulation flushes, and overextensions requiring multi-tranche DCA scaling grids).
  - Defined 6-stage lifecycle progression: `EARLY_PROVISIONAL`, `EARLY_CONFIRM`, `EARLY_ACCELERATING`, `MID_CONFIRM`, `LATE_CONFIRM`, and `EXHAUSTION`.
  - Promoted multi-horizon aligned breakouts (`BREAKOUT_LONG`, `BREAKDOWN_SHORT`, `VP_VAH_BREAK`, `VP_VAL_BREAK`) from permanent `MID_CONFIRM` caps to `LATE_CONFIRM` with stack-level confirmation rationale.
- **Empirical Backtest Calibration**:
  - Evaluated across 102,972 hourly bars in 20 markets over ~215 days: DCA tranche scaling on Early setups boosted 48h win rate from 50.9% to 60.4% (+9.5%), tripled net returns (+0.38% to +1.38%), and doubled profit factor (1.21 to 2.27).
  - Confirmed directional setups delivered +0.54% net return and 6.12% MFE under single-stop execution.
  - See [DCA vs Confirmed Analysis](SCANNER_DCA_VS_CONFIRMED_ANALYSIS.md).
- **Uniform Intensity (0–100) Grayscale & Directional Palette**:
  - Eliminated legacy rainbow archetypes in favor of an institutional uniform intensity gradient (0–100) implemented in `web/src/render/scanner-colors.js`.
  - Cyan-blue (`#22cce6`) for bullish conviction, coral-red (`#ff5050`) for bearish conviction, and neutral grays (`#c1c7cf` to `#5c6570`) based on conviction score and confirmation grade.

## October 29, 2026 — Port 5001 live verification and codebase inspection

Comprehensive verification of the codebase and active operator server running on
port 5001 (PID 89068) following candle history and architecture repairs:
- **Runtime Health & Zero 429s**: Port 5001 maintained continuous uptime of >8 hours
  15 minutes without restarts, crashes, or unhandled errors. Health and readyz report
  `ready: true`, `api_healthy: true`, 2,642 cached prices, 1 active stream client, and
  282/282 Bybit liquidation topics subscribed. Prometheus counter `pez_upstream_rate_limited_total`
  records 0 rate limits across the entire session.
- **VisibleChart & Semaphore Bypass Verification**: Resident active charts (`BTC`, `ETH`,
  `xyz:SILVER`) serve from memory in 5.8ms–16.5ms with completed `cvdDelta` enrichment.
  Concurrent burst of 10 parallel chart requests confirmed that active charts bypass
  `s.fetchSem` serialization, and debt floored at `-burst` prevents interactive lockups.
- **Proxy Caching & Upstream Exchange Parity**: Verified 30s cache TTL on `POST /api/hl`
  (`metaAndAssetCtxs`), returning cached payloads in <1ms. Ran `chart_history_live_smoke.mjs`:
  14/14 checks passed (100%), comparing 360 completed closed candles across `BTC`, `ETH`,
  and `HYPE` against live Hyperliquid exchange data with 0 discrepancies and full CVD enrichment.
- **Operator Console Log & Sleep/Wake Evidence**: Live launcher logs on `ttys000` confirm
  clean system sleep/wake handling (1m38s and 10m9s late tick detection with 1.3s reconnection),
  consistent 30-minute snapshot saves, 7-day idle eviction pruning series from 1,030 to 998,
  universal `slotWaitMs: 0` on all visible chart flights, and safe burst staging during load spikes.
- See [full October 29 verification report](PORT_5001_VERIFICATION_2026-10-29.md).

## October 28, 2026 — Candle history completeness and speed audit and repairs

Completed a deep audit and fix for candle history loading completeness and speed
across the Go backend and frontend web application:
- **Rate Limiter & Budget Livelock Resolution**: Adjusted rate-limit burst reserves in
  `internal/infrastructure/hlratelimit/limiter.go` (`VisibleChart: 5`, `Enrichment: 60`, `Background: 85`),
  allowing 95-weight background chunks to proceed without starvation when periodic `/info`
  polling is active. In `internal/infrastructure/candlecache/budget.go`, tracked `normalWaiterWeight`
  and verified capacity against actual waiter weight rather than hardcoded 20, eliminating
  the 58-minute mutual livelock between `Enrichment` and `Background`.
  Allowed `VisibleChart` reservations under real-clock mode to borrow burst tokens (`tokens + burst >= w`)
  and fixed the floor calculation in `reserveForConsumer` when returning wait times.
  Enforced a lower bound on `charge(weight)` at `-b.burst` in `budget.go`, preventing runaway debt
  accumulation during rapid coin/timeframe switching (which previously drove balances to $-1,000$ and
  caused 63-second lockups in `budgetWaitMs`).
- **Fetch Concurrency & Timeout Isolation**: Bypassed background `s.fetchSem` serialization for
  `VisibleChart` in `internal/infrastructure/candlecache/preloader.go`, completely eliminating the 8-second
  `slotWaitMs` stall caused when a visible chart was queued behind a slow 8.8-second builder perp background fetch.
  In `store.go`, wrapped visible CVD tail repairs in a 15-second timeout context so stale background repairs
  never block active charts.
  Extended proxy `metaAndAssetCtxs` cache TTL from 5s to 30s in `cmd/server/proxy_info.go`, allowing rapid
  switches between builder perps (`xyz:*`) to return from memory in 0ms without consuming 20 weight upstream.
- **Preloader & Tail Refresh Accuracy**: Removed redundant duplicate capacity waits in
  `preloader.go`, bounded tail refreshes by requested lookback rather than time zero, and fixed
  false head-truncation on 5,000-candle series by using `applyVerifiedRange`. Updated
  `chart_tail.go` to accept cap-covered 5,000-bar series for fast suffix validation, and updated
  `store.go` to return all resident extended history (up to 600d on 4h, 730d on 8h, 1000d on 1d,
  and 5,000 bars on 1m..2h) in a single chart response.
- **Frontend Active Chart Full History & Speed**: Unified `builderMeta:${dex}` deduplication in
  `coin-switch.js`. Exported `FULL_HISTORY_LOOKBACK_MS`, `getFullHistoryLookbackMs`, and
  `hasFullHistory` in `chart-history-requirements.js`. Increased `historyChunkSize` to 2,500
  bars (`1m..4h`) and 2,000 bars (`8h..1d`), cutting round trips by 60%. Implemented and exported
  `ensureActiveChartFullHistory()` in `chart-render.js` to immediately fetch full history for the
  visible chart and continue filling in the background.
- See [Candle History Audit](CANDLE_HISTORY_AUDIT_2026-10-28.md) and [Port 5001 Verification](PORT_5001_VERIFICATION_2026-10-28.md).

## Verification Status Summary

| Check | Status | Verification Detail |
|---|---|---|
| **Full Frontend Vitest Suite** | **PASS** (100%) | 202 test files / 1,988 tests passed; 0 failures, 0 regressions |
| **Scanner Test Suites** | **PASS** (100%) | 6 test files / 229 tests passed across service, audit, accuracy, repair, ranking, and incremental |
| **Python Parity Validators** | **PASS** (100%) | 89 tests passed in `scripts/scanner_validation`; cross-language scoring parity verified |
| **Go Backend Build & Vet** | **PASS** (100%) | `go vet ./...` clean; all 29 Go packages compile and pass race checks |
| **Bundle & Assets** | **PASS** | Clean build (`npm run build` in <100ms); 0 orphan chunks after `prune_dist.mjs` |
| **Exchange Parity & Health** | **PASS** | Continuous uptime on port 5001; 0 upstream 429s; 14/14 live closed-candle checks match Hyperliquid |

## Prior repairs retained

Candle verification and tail repair share single-flight coordination and budget
lanes. Covered reads preserve incoming live updates. Session/generation-aware
subscriptions, reference/capacity accounting, reconnect backoff and upstream
recovery protect selection ownership. Book snapshots cannot rewind newer quotes;
fast quotes/depth paint on the next frame. Hidden pages keep their live tab title.

The scanner remains informational: $50M OI and $10M 24-hour volume eligibility,
no active-chart bypass. Default chart timeframe is 4h; manual AVWAP and 7D/30D
rolling VWAP defaults remain enabled. See [scanner status](SCANNER_IMPLEMENTATION_STATUS.md),
[chart runtime](CHART.md), and [earlier recovery repair](RECOVERY_REPAIR_2026-10-05.md).

## Remaining limits

Millions of retained candles require substantial backend memory. The bounded
Chrome run does not establish overnight retention or actual system sleep/wake,
UTC rollover, real upstream outages, funded execution or scanner predictive
calibration. The known 37-module frontend import cycle remains coupling work;
passing tests do not remove it. The complete history audit records unavailable
candles explicitly rather than creating synthetic replacements.

Current security/vendor evidence and its module-only warning are documented in
[dependencies](DEPENDENCIES.md). Earlier operator execution and account closure
are historical evidence in [trading verification](TRADING_VALIDATION_2026-10-03.md).

## Maintenance

Use `npm --prefix web run build` (or `make release`) after frontend changes.
Execute `node scripts/prune_dist.mjs --write` to eliminate unreferenced hashed chunks.
Run `bash scripts/live_smoke.sh diagnostic` for full suites and latest Chrome profiling.

Older chronological details remain preserved in [history](PROJECT_STATUS_HISTORY.md) and the
[dated status snapshot](archive/PROJECT_STATUS_SNAPSHOT_2026-10-03.md).
