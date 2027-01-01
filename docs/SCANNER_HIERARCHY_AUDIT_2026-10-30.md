# Scanner Signal Hierarchy, Weight Stability, and Microstructure Audit — October 30, 2026

## 1. Executive Summary

This deep audit evaluated the mathematical stability and archetype classification hierarchy of the Pez scanner engine across [`web/src/services/scanner-service.js`](../web/src/services/scanner-service.js) and [`scripts/scanner_validation/scanner_model.py`](../scripts/scanner_validation/scanner_model.py). 

The primary architectural objective was establishing a **strict three-tier hierarchy**:
> **Core Stability Principle**: High-frequency, transient microstructure flow (15-minute whale trade prints, resting stop-pool magnets) must act as bounded directional catalysts. Real-time flow must **never** overpower, whiplash, or invert higher-timeframe structural market regimes (multi-week/month VWAPs, Volume Profile Value Areas, and multi-horizon trend stacks).

All identified instability vectors were eliminated. Full 100% cross-language parity between JavaScript and Python was verified across 2,000 multi-stream cases and 3,000 weight-boundary cases. The full test suites (202 Vitest files, 86 Python tests, all Go server packages) and the complete live browser smoke test (`bash scripts/live_smoke.sh scanner`) passed with zero errors.

---

## 2. Root Cause Analysis of Pre-Audit Instability

Prior to this audit, four specific structural failure modes allowed real-time order flow to destabilize higher-timeframe context:

### F1: Unbounded Single-Factor Peak Whiplash (`maxFactor`)
* **Pre-Audit Formula**:
  ```javascript
  const maxFactor = Math.max(cExt, cLiq, cVol, cFund, cVwap, cCvd, cWhale, cNews, cMis, cVp, cPool);
  const composite = (0.50 * maxFactor + 0.50 * weighted) * confluenceMult;
  ```
* **Failure Mode**: The formula treated a single 15-minute taker print (`cWhale`) identically to multi-week structural inflections (`cVwap`, `cVp`). In quiet altcoins (baseline score 25–30), the arrival of a single $150k taker print spiked `cWhale` to 95. This instantly dragged `maxFactor` to 95, elevating the composite score from 28 to 72+ (Grade B+/A). Fifteen minutes later, when the trade rolled out of the 15-minute rolling window, the score collapsed by 35–40 points back to 28.

### F2: Excessive Dynamic Weight Scaling for Real-Time Flow
* **Pre-Audit Weights**:
  `wWhale` and `wPool` were initialized at `0.18` and scaled exponentially via `1 + Math.pow(score / 100, 1.5)`. Regime boosts further multiplied them by `1.6x` (absorption) and `1.7x` (liquidity magnet).
* **Failure Mode**: Effective real-time flow weight reached 0.52+ (exceeding structural VWAP and Volume Profile combined), enabling transient high-frequency flow to dominate composite scoring.

### F3: Inverted Archetype Classification Order
* **Pre-Audit Order**:
  `WHALE_ACCUMULATION` and `WHALE_DISTRIBUTION` were evaluated **before** `VWAP_RESIST`, `VWAP_SUPPORT`, `BREAKOUT_LONG`, and `BREAKDOWN_SHORT`.
* **Failure Mode**:
  1. **Bull Trap / Liquidity Exit**: When price was testing major multi-month resistance (e.g. 90-day VWAP or Year Anchored VWAP), aggressive taker market buys in a 15m window caused the scanner to display `WHALE_ACCUMULATION` ("Whale Buy"). Buying directly into macro resistance is classic exit liquidity.
  2. **Bear Trap**: When price flushed into major cycle support (e.g. 90-day VWAP or AVWAP Low), an aggressive taker sell caused the scanner to display `WHALE_DISTRIBUTION` ("Whale Sell"), encouraging shorting into support immediately before a bounce.
  3. **Breakout Hijacking**: High-conviction structural breakouts above 30D VWAP with whale confirmation were labeled merely as `WHALE_ACCUMULATION` rather than `BREAKOUT_LONG`.

### F4: Counter-Trend Flow Inversion
* **Pre-Audit Behavior**: A single counter-trend taker print could trigger `WHALE_DISTRIBUTION` inside a pristine Macro Bull Stack (Price > 7D > 30D > 90D VWAP), or `WHALE_ACCUMULATION` inside an aggressive downtrend Macro Bear Stack (Price < 7D < 30D < 90D VWAP).

---

## 3. The Three-Tier Mathematical Stability Hierarchy

To resolve these failure modes, the scoring engine was refactored into three disciplined tiers:

```mermaid
flowchart TD
    subgraph T1["Tier 1: Higher Timeframe Structure (Base Weights 0.60 - 0.70)"]
        Vwap["Multi-Horizon VWAP (7D, 30D, 90D, Anchored)"]
        Vp["Volume Profile (VAH, VAL, POC)"]
        Ext["Multi-Horizon Statistical Extension"]
        VolSq["Volatility Squeeze (Closed 4H ATR/BB Contraction)"]
    end

    subgraph T2["Tier 2: Regime Context & Momentum (Base Weights 0.40 - 0.50)"]
        Cvd["Multi-Day CVD Divergence"]
        VolTurn["24h Volume Expansion & Turnover"]
        Fund["Funding Rate / Carry Friction"]
        LiqCascade["Forced Liquidation Cascades"]
    end

    subgraph T3["Tier 3: Microstructure Flow & Catalysts (Bounded Weights <= 0.12)"]
        Whale["15m Whale Trade Prints (Bounded Scaling)"]
        Pool["Resting Stop Liquidity Magnets (Bounded Scaling)"]
    end

    T1 --> Composite["Composite Scoring & Archetype Selection"]
    T2 --> Composite
    T3 -- "Bounded Catalyst Lift (+0 to +20 max)" --> Composite
```

### 3.1 Bounded Flow Scaling in `computeScaledScore`
1. **Base Weights**:
   - `wVwap = 0.24`, `wExt = 0.20`, `wVol = 0.20`, `wFund = 0.16`, `wLiq = 0.15`
   - `wCvd = cCvd > 0 ? 0.22 : 0`
   - `wWhale = cWhale > 0 ? 0.12 : 0` *(calibrated from 0.18)*
   - `wPool = cPool > 0 ? 0.12 : 0` *(calibrated from 0.18)*
   - `wVp = cVp > 0 ? 0.18 : 0`, `wMis = cMis > 0 ? 0.18 : 0`, `wNews = cNews > 0 ? 0.03 : 0`

2. **Damped Dynamic Scaling for Flow**:
   - Structural factors scale fully: `wExt *= 1 + Math.pow(cExt / 100, 1.5)`
   - Microstructure flow factors are damped:
     ```javascript
     if (wWhale > 0) wWhale *= 1 + 0.6 * Math.pow(cWhale / 100, 1.5);
     if (wPool > 0)  wPool  *= 1 + 0.6 * Math.pow(cPool / 100, 1.5);
     ```

3. **Calibrated Regime Boosts**:
   - `isAbsorption`: `wWhale` boost bounded to `1.25x` (was 1.6x).
   - `isPoolMagnet`: `wPool` boost bounded to `1.25x` (was 1.7x).
   - Structural resistance: `wVwap` boost remains `1.8x`.

4. **Structural Peak Anchor with Bounded Catalyst Lift**:
   ```javascript
   const structuralPeak = Math.max(cExt, cLiq, cVol, cFund, cVwap, cCvd, cMis, cVp);
   const flowPeak = Math.max(cWhale, cPool);
   const maxFactor = flowPeak <= structuralPeak
     ? structuralPeak
     : Math.round(structuralPeak + Math.min(20, (flowPeak - structuralPeak) * 0.40));
   ```
   - If real-time flow exceeds structural intensity, it provides a bounded lift of **at most +20 points**, scaled at 40% efficiency.
   - Severe liquidation cascades (`cLiq`) remain in `structuralPeak` because forced solvency events represent fundamental market structure damage.

---

## 4. Archetype Classification Order Matrix

The archetype evaluation cascade in `classifyOpportunity` (JS) and `classify_opportunity` (Python) was restructured to respect higher timeframe structure:

| Evaluation Rank | Archetype | Category | Core Condition / Precedence Rationale |
|---|---|---|---|
| **1** | `MISPRICING_ARB` | Arbitrage | HIP-3 synthetic equity basis dislocation (score ≥ 60) |
| **2** | `LIQ_SWEEP_REV` | Liquidity Sweep | Confirmed liquidation pool sweep and reversal |
| **3** | `LONG_SQUEEZE` / `SHORT_SQUEEZE` | Forced Covering | Executed liquidation burst with matching direction & funding |
| **4** | `LIQ_FLUSH` | Cascade | Severe unabsorbed liquidation cascade |
| **5** | `BOTTOM_REV` / `RECOVERY_RALLY` | Macro Pivot | Reversal off macro ATL / 50–95% cycle discount |
| **6** | `CLIMAX_TOP` / `CLIMAX_BOTTOM` | Exhaustion | Parabolic blow-off pump or panic capitulation dump |
| **7** | `TOP_BREAKDOWN` / `TOP_PULLBACK` | Distribution Pivot | Breakdown from macro cycle highs |
| **8** | `VP_VAH_BREAK` / `VP_VAL_BREAK` | Profile Breakout | Clean expansion out of Volume Profile Value Area |
| **9** | `BREAKOUT_LONG` / `BREAKDOWN_SHORT` | Macro VWAP Trend | Breakout above 30D VWAP/AVWAP High; Breakdown below 30D VWAP/AVWAP Low |
| **10** | `CVD_LONG` / `CVD_SHORT` | Multi-Day Divergence | Confirmed CVD divergence at technical boundaries (e.g. 7D support, 30D resist) |
| **11** | `VOL_SQUEEZE` | Multi-Bar Squeeze | 30 closed 4H candles with tight ATR/BB compression |
| **12** | `ABSORPTION_LONG` / `ABSORPTION_SHORT` | Order Flow Absorption | Passive limit absorption of aggressive flow (guarded against opposite flow) |
| **13** | `VWAP_RESIST` | Macro Structure | Price testing 30D/90D/AVWAP High/Year/Quarter resistance |
| **14** | `VWAP_SUPPORT` | Macro Structure | Price testing 7D/90D/AVWAP Low/Year/Quarter/Month/Week support |
| **15** | `WHALE_ACCUMULATION` | Real-Time Flow | 15m whale buying, **strictly blocked in Macro Bear Stacks** (`!isMacroBearStack && !isAvwapBearStack`) |
| **16** | `WHALE_DISTRIBUTION` | Real-Time Flow | 15m whale selling, **strictly blocked in Macro Bull Stacks and Macro Low Range** |
| **17** | `VP_RANGE_FADE` | Range Rotation | Rotation test at VAH/VAL with opposing flow |
| **18** | `LIQ_MAGNET` | Liquidity Gravity | Proximity pull toward resting stop pools |
| **19** | `MOMENTUM_LONG` / `MOMENTUM_SHORT` | Continuation | Healthy directional trend without climax exhaustion |
| **20** | `HIGH_TURNOVER`, `VOL_SPIKE`, `EXTENDED` | Secondary | Volume spike, turnover, or baseline extension |

---

## 5. Implementation Parity & Verification Evidence

### 5.1 Modified Files
* [`web/src/services/scanner-service.js`](../web/src/services/scanner-service.js): Updated `computeScaledScore` and `classifyOpportunity`.
* [`scripts/scanner_validation/scanner_model.py`](../scripts/scanner_validation/scanner_model.py): Updated `compute_scaled_score` and `classify_opportunity`.

### 5.2 Verification Test Matrix
All verification suites executed cleanly:

```
================================================================================
VERIFICATION SUITE SUMMARY
================================================================================
1. Cross-Language Parity (Python Simulation):
   - python3 scripts/scanner_validation/test_scoring_simulation.py
   - 4 test classes passed (2,000 multi-stream cases, 3,000 weight-boundary cases)
   - Status: PASSED (100% deterministic parity, 0 diffs)

2. Python Scanner Unit Tests:
   - python3 -m unittest discover -s scripts/scanner_validation
   - 86/86 unit tests passed in 1.286s
   - Status: PASSED

3. Frontend Scanner Vitest Suite:
   - npm --prefix web test -- --run src/services/__tests__/scanner-
   - 6 test files, 226/226 tests passed in 1.86s
   - Status: PASSED

4. Full Frontend Vitest Suite:
   - npm --prefix web test -- --run
   - 202/202 test files, 1,985/1,985 tests passed in 159.11s
   - Status: PASSED

5. Go Server Test Suite:
   - node scripts/go-task.mjs test
   - All 29 Go packages passed under race detector in 27.2s
   - Status: PASSED

6. Frontend Build:
   - npm --prefix web run build
   - Entry bundle + styles generated in 112ms
   - Status: PASSED

7. Go Server Binary Compilation:
   - node scripts/go-task.mjs build
   - Binary built and signed: ./hyperliquid-server
   - Status: PASSED

8. Live Smoke Test (Live Hyperliquid Market Data):
   - bash scripts/live_smoke.sh scanner
   - Gates: harness-tests (PASS), readiness (PASS), health (PASS), scanner (PASS), artifacts unchanged (PASS)
   - 26/26 live checks passed, 0 failed
   - Summary: performance-results/live-smoke-20261031T054227Z/summary.json
   - Status: PASSED
================================================================================
```

---

## 6. Conclusion & Operational Impact

The scanner now enforces a mathematically grounded hierarchy between higher timeframe structure and microstructure order flow:
1. **No Score Whiplash**: Discretionary 15-minute taker prints can no longer catapult sleepy tokens into top ranks.
2. **No Trapping Signals**: Real-time flow cannot generate buy signals into overhead macro resistance or sell signals into cycle support.
3. **No Counter-Trend Inversions**: Whale flow is filtered against macro bull and bear stacks.
4. **Deterministic Cross-Language Parity**: JavaScript runtime and Python reference model remain identical across all scores and archetypes.

---

## 7. Addendum: Live UI Review & Production Fine-Tunings

Following live terminal review across two successive rounds of live mainnet inspection (18 screenshots total: 8 initial markets + 10 follow-up verification markets), targeted fine-tunings were verified and landed:

### 7.1 Visual Bug Resolution: Duplicate Badges & Stray DOM `null` Text Node
* **Issue**: On watch-stage opportunities (`ZEC`, `BTC`, `GOLD`, `XMR`), the detail card badge bar previously rendered duplicate `[ WATCH ]` badges (`[ LONG ] [ WATCH ] [ WATCH ]`), and subsequently rendered a literal text string `"null"` (`[ LONG ] [ WATCH ] null`).
* **Root Cause**: 
  1. [`web/src/render/scanner-detail.js`](../web/src/render/scanner-detail.js) unconditionally rendered `opp.signalStageLabel` even when identical to `status` (`'WATCH'`).
  2. In the browser DOM, `Element.prototype.append()` converts non-Node arguments to DOMStrings. Passing a falsy `null` into `flags.append(..., null)` caused the browser to create a literal text node with content `"null"`.
* **Fix**: Refactored `flags.append` to build a clean array of valid `Element` nodes, only pushing the stage element when non-null and distinct from `status`:
  ```javascript
  const flagElements = [
    element('span', 'scanner-detail-direction', direction === 'neutral' ? 'NO BIAS' : direction.toUpperCase()),
    element('span', 'scanner-detail-status', status),
  ];
  if (opp.signalStageLabel && opp.signalStageLabel !== status) {
    flagElements.push(element('span', stageClass, opp.signalStageLabel));
  }
  flags.append(...flagElements);
  ```

### 7.2 Prioritizing Macro Bull Stack Support Over Oscillator Proxies (`WTI` Case)
* **Issue**: `WTI` ($103.04) was in a verified Macro Bull Stack ($P > 7\text{D} > 30\text{D} > 90\text{D}$) testing 7D VWAP and Weekly AVWAP support. However, it was intercepted by `CVD_LONG` due to an OHLCV-derived oscillator distance calculation ($+0.637$) lacking signed volume delta. Because oscillator proxies are treated as unconfirmed distance hypotheses, `WTI` was silenced into `WATCH`.
* **Fix**: In a confirmed Macro Bull Stack (`isMacroBullStack || isAvwapBullStack`), `isTesting7dSupport` only qualifies for `CVD_LONG` if there is actual signed weekly delta divergence (`isWeeklyBullDiv`). Otherwise, structural `VWAP_SUPPORT` takes precedence.
* **Production Validation**: As demonstrated in Image 8 of the second screenshot series, WTI immediately surged from an obscured `WATCH` at the bottom of the list to **Rank #2 on the entire scanner**: `WTI · VWAP SUPPORT` (79 / 100, `LONG CANDIDATE`, `MID DCA` on `AVWAP Wk support`).

### 7.3 Suppressing Self-Conflicting Counter-Trend Signals (`GOLD` Case)
* **Issue**: `GOLD` ($3883.3) was in a Macro Bear Stack with active `Bearish aligned` weekly CVD ($-8.7\text{k}$). An oversold 90D oscillator floor alone ($-0.891$) triggered `CVD_LONG`, only to immediately generate a self-conflicting warning (`MIXED · opposing weekly CVD trend`) and demote it to `WATCH`.
* **Fix**: Blocked `CVD_LONG` when an asset is in a Macro Bear Stack with `Bearish aligned` weekly CVD (unless verified by a genuine `isWeeklyBullDiv`). Symmetrically blocked `CVD_SHORT` when an asset is in a Macro Bull Stack with `Bullish aligned` weekly CVD.
* **Production Validation**: As demonstrated in Image 4 of the second screenshot series, GOLD eliminated the conflicting counter-trend alert and was cleanly classified as `GOLD · WATCH` (83 / 100, `NO BIAS WATCH`).

### 7.4 Second-Stage Live Market Validation Matrix
The follow-up live inspection verified all 10 active assets operating under the refined hierarchy:

| Market | Price & 24h | Classified Archetype | Intensity | Status / Stage | Confluence & Tactical Notes |
|---|---|---|---|---|---|
| **CRCL** | $73.06 (-5.09%) | `CVD LONG` | 85 | `HIGH CONVICTION` · `MID DCA` | True weekly signed volume divergence (+101k delta vs -13.8% WoW); Rank #1. |
| **WTI** | $103.01 (+0.29%) | `VWAP SUPPORT` | 79 | `CANDIDATE` · `MID DCA` | Holding 7D VWAP and Weekly AVWAP ($101.96) in Macro Bull Stack; Rank #2. |
| **DRAM** | $48.478 (-3.02%) | `BREAKDOWN SHORT` | 76 | `CANDIDATE` · `MID CONFIRM` | Clean loss of 30D VWAP ($50.859) on volume with Copilot Sell 85% conviction. |
| **XYZ100** | $28488 (-1.39%) | `VP RANGE FADE` | 72 | `CANDIDATE` · `MID DCA` | Testing Value Area Low ($28,760); rotation toward POC. |
| **AAPL** | $344.98 (-1.64%) | `VWAP SUPPORT` | 73 | `CANDIDATE` · `MID DCA` | Holding 30D VWAP and Monthly/Quarterly AVWAP support ($342.72) with Copilot Buy 80%. |
| **SPCX** | $136.79 (-2.46%) | `BREAKDOWN SHORT` | 65 | `CANDIDATE` · `LATE CONFIRM` | Confirmed loss of Anchor Low VWAP ($139.39) in Bear Stack; inv $140.78. |
| **ZEC** | $1264.6 (-1.16%) | `VWAP SUPPORT` | 57 | `CANDIDATE` · `MID DCA` | Testing AVWAP Quarter Support ($1242.8). |
| **BTC** | $77242 (-1.81%) | `VP RANGE FADE` | 77 | `LONG WATCH` | Testing VAL ($75,951), but kept in WATCH due to 71% taker sell flow and news friction. |
| **GOLD** | $3884.3 (-2.76%) | `WATCH` | 83 | `NO BIAS WATCH` | Macro Bear Stack with bearish weekly CVD; counter-trend long properly suppressed. |
| **XMR** | $597.86 (+1.00%) | `VWAP SUPPORT` | 42 | `LONG WATCH` | Opposed by Copilot Sell 89% (-11 intensity); de-escalated to WATCH. |

---

## 8. Distribution Pruning, Asset Compression & Repository Cleanliness

To ensure optimal file sizes for compression, archiving, and minimal cold-start page transfer overhead, an end-to-end cleanup was performed:

1. **Dead Code & Asset Pruning (`make prune-dist`)**:
   - Traced the active module dependency graph from `web/dist/index.html`.
   - Identified and permanently removed **93 orphaned/stale bundle files** (1.41 MB total) generated across iterative compilation cycles.
2. **Deterministic Dual-Variant Pre-Compression**:
   - Every active JavaScript and CSS asset in `web/dist` is pre-compressed offline with deterministic maximum compression:
     - **Brotli (`.br`)**: Quality level 9 (`zlib.constants.BROTLI_PARAM_QUALITY = 9`).
     - **Gzip (`.gz`)**: Maximum level 9 (`zlib.gzip(..., { level: 9 })`).
   - Transfer sizes: `index.html.br` (12 KB), `main-*.js.br` (29 KB), `styles-*.css.br` (18 KB).
3. **Repository Cleanliness (`make clean-generated-data`)**:
   - Discarded temporary browser local storage files (`/tmp/pez-vitest-localstorage-*`).
   - Cleaned test runner caches (`web/node_modules/.vite`, `node_modules/.vite`).
   - Removed temporary live smoke test run folders (`performance-results`).
   - Removed Python validation download caches and all `__pycache__` directories.
   - Production persistent store (`data/candle-snapshot.json.gz`), Go vendor tree, and release binaries (`./hyperliquid-server`) remain untouched and verified.

---

## 9. Value Area Breakdown & Momentum Distance Calibration (NVDA Case Study)

### The Issue Observed Live
During live scanning on port 5001, NVDA experienced a structural breakdown below Value Area Low ($214.19 down to $203.06, -5.2% below VAL). In early trading, NVDA was properly tagged as `SHORT MID CONFIRM | BELOW VAL`. However, as price drifted further to $203.06, NVDA abruptly flipped to `NO BIAS WATCH | WATCH`, eliminating all active short signals on the page.

### Root Cause
An artificial lower boundary `(distTo30dPct === null || distTo30dPct >= -8.0)` had been placed on `isVpValBreak` and `isHealthyMomentumShort`:
1. Because monthly VAL is situated below POC and below the rolling 30D VWAP (at $221.08), when price cleanly breaks below VAL by -5.2%, its displacement from 30D VWAP naturally reached `-8.15%`.
2. The hard boundary `-8.15% >= -8.0%` failed, instantly shutting off `isVpValBreak`.
3. Because price was past -6% from 30D VWAP, `isBreakingDown30d` was also inactive, and `isHealthyMomentumShort` was capped at `-8.0%`.
4. As a result, NVDA dropped into `HIGH_TURNOVER`, which assigns `setupDirection: 'neutral'` and displays as `NO BIAS WATCH`.

### The Fix & Unified Boundaries
* **`isVpValBreak`**: Relaxed `distTo30dPct >= -15.0` (matching the existing `distToPocPct <= 18.0` profile boundary). Because `computeVpScore` already bounds price to within 8% below macro VAL (`px >= macroVal * 0.92`), the VAL breakdown is tracked through its full valid value area expansion without artificial truncation.
* **`isHealthyMomentumShort`**: Relaxed `distTo30dPct >= -14.0` (matching the lower boundary of `isDownsideClimax` at `-14%`).
* **`isLosingAvwapLow`**: Widened `distToAvwapLowPct >= -6.0` and `change24h < -1.5` so breakdowns below cycle low anchors do not extinguish on minor intraday wicks.
* **Parity & Tests**: Updated in both `scanner-service.js` and `scanner_model.py`. Added unit test `test_nvda_vp_val_break_preserves_short_classification` verifying 100% deterministic parity.

---

## 10. Universe-Wide Short Signal Calibration & Structural Asymmetry Audit

### 10.1 The Problem: Non-NVDA Short Suppression Across the Universe
When inspecting the live terminal, `NVDA` correctly registered `SHORT MID CONFIRM | BELOW VAL`, but across the rest of the market universe, all other assets breaking down or in aggressive downtrends (e.g., `WLD -1.95%`, `CRCL -4.65%`, `GOLD -2.77%`, `SNDK -10.75%`) displayed as `LONG`, `NO BIAS`, or `WATCH`. 

An exhaustive architectural audit was conducted across the entire codebase to verify whether this was an isolated NVDA fix or indicative of systemic bottlenecks. This audit uncovered four critical structural asymmetries that artificially suppressed short signals across the broader universe:

### 10.2 Root Cause 1: Artificial `!isMacroLowRange` Guard on Value Area Low Breakdown
* **The Defect**: `isVpValBreak` contained an artificial filter `&& !isMacroLowRange`.
* **The Impact**: `isMacroLowRange` is defined as `rangePercentile <= 35 || distFromAthPct <= -50`. Because the majority of altcoins and crypto assets trade >50% below their 2021/2024 all-time highs (and many commodities/equities trade near multi-month lows), almost the **entire crypto universe** was categorically disqualified from ever triggering a Value Area Breakdown short!
* **Why NVDA Appeared Unique**: NVDA was trading near $204 vs. ATH $243 (-16% from ATH), so `distFromAthPct <= -50` was false and its 52-week percentile was ~50%. NVDA was one of the few liquid assets that happened to bypass `isMacroLowRange`.
* **The Fix**: Removed `!isMacroLowRange` from `isVpValBreak` and `!isMacroHighRange` from `isVpVahBreak`. Symmetrized the 30D distance ceiling for both sides at `<= 15.0%` (longs) and `>= -15.0%` (shorts). Once removed, assets slicing below monthly VAL across the universe (`GOLD`, `WLD`, `SNDK`) immediately qualify as confirmed breakdown shorts.

### 10.3 Root Cause 2: AVWAP Resistance Horizon Asymmetry
* **The Defect**: `VWAP_SUPPORT` checked 7 distinct anchor horizons (7D rolling, 90D rolling, Anchor Low, Year Open, Quarter Open, Month Open, and Week Open AVWAP). In contrast, `VWAP_RESIST` only checked 4 anchors (Anchor High, Year Open, Quarter Open, 90D rolling), completely omitting **Monthly Open (MTD)** and **Weekly Open (WTD)** AVWAP resistance checks.
* **The Impact**: Assets rallying into overhead Month or Week AVWAP resistance had zero resistance detection, suppressing short setups from registering at key multi-day supply inflection levels.
* **The Fix**:
  1. Added `isTestingAvwapMonthResist` and `isTestingAvwapWeekResist` to both JavaScript and Python models.
  2. Integrated both checks into `hasAvwapResist` and elevated `effectiveVwapScore` (+68 intensity, matching support symmetry).
  3. Added dedicated trigger tags (`AVWAP Mo resist`, `AVWAP Wk resist`) and institutional tactical guidance.
  4. Exposed both flags in `activeIndicators` for DOM and detail card factor breakdowns.

### 10.4 Root Cause 3: Asymmetrical 30D VWAP Relief Test Threshold
* **The Defect**: `isTesting30dResist` required `change24h > 3.0%` to qualify as a rally into resistance. Meanwhile, `isTesting7dSupport` only required `change24h < 1.0%`, and other AVWAP resistance tests only required `change24h > 1.0%`.
* **The Impact**: Moderate relief rallies (+1.5% to +2.9%) into 30D VWAP failed the test, leaving short candidates in `HIGH_TURNOVER` or `WATCH`.
* **The Fix**: Lowered the `isTesting30dResist` expansion requirement to `change24h > 1.0%`, harmonizing it with the other resistance tests.

### 10.5 Root Cause 4: Preserving VWAP Context on Momentum Shorts
* **The Defect**: Extending `isHealthyMomentumShort` to allow `distTo30dPct === null` caused unanchored selloffs (such as NEAR -6.19% without candle context) to preempt mean-reversion `EXTENDED` setups.
* **The Fix**: Required `distTo30dPct !== null` while broadening the valid short momentum band from `-6.0%` down to `-14.0%` (`distTo30dPct !== null && distTo30dPct < 0 && distTo30dPct >= -14.0`). This cleanly separates mature momentum trend continuation from fresh early 30D crosses (`isBreakingDown30d` at `-6.0%`) while preventing false preemption of mean-reversion bounces on assets without candle data.

### 10.6 Verification & Parity Matrix
* **Vitest Suite**: 202 test files passed, 1,987 tests passing cleanly (0 failures).
* **Python Suite**: 89 tests passed across unit tests and Monte Carlo streaming simulations with 100% cross-language parity.
* **Production Build**: Offline Brotli/Gzip dual pre-compressed bundle compiled cleanly via `npm --prefix web run build`.

---

## 11. Multi-Market Telemetry Review (10 Screenshot Audit)

Following deployment of the universe-wide short calibration and structural symmetry fixes, a comprehensive audit of all 10 live market telemetry snapshots was conducted:

| Asset | Price & 24h | Signal & Stage | Archetype | Confluence, Orderflow & Tactical Analysis |
|---|---|---|---|---|
| **NVDA** | $202.58 (-2.94%) | `SHORT LATE CONFIRM` | `BELOW VAL` | Slicing below Value Area Low ($210.66, -3.8% vs VAL) with weekly CVD aligned bearish (-216k). Stop/invalidation anchored at weekly VWAP ($212.77). |
| **AAPL** | $344.82 (-0.05%) | `SHORT MID DCA` | `VWAP RESIST` | Testing Weekly AVWAP ($346.22, -0.4%) and Anchor High VWAP ($346.03, -0.3%) from below. Validates the newly added `AVWAP Wk resist` trigger. |
| **XMR** | $594.37 (+1.17%) | `SHORT MID DCA` | `VWAP RESIST` | Testing overhead Weekly AVWAP resistance ($602.90, -0.8%). Confirms multi-asset short detection across equities and crypto. |
| **WTI** | $103.00 (-0.73%) | `LONG MID DCA` | `VWAP SUPPORT` | Defending Weekly AVWAP demand floor ($101.96, price +1.0%) within multi-horizon bull stack. Taker flow buyers dominate ($221k vs $61k). |
| **XYZ100** | $28,442 (-0.67%) | `LONG MID DCA` | `VP RANGE FADE` | Testing Value Area Low ($28,760); 90D CVD oversold (-0.769) with 65% taker buy flow anticipating mean reversion to POC ($29,667). |
| **CRCL** | $72.78 (-2.78%) | `SHORT WATCH` | `BELOW VAL` | Slicing below monthly VAL ($78.43), but held in `WATCH` due to positive weekly CVD divergence (+101k delta vs -13.9% WoW) protecting against shorting into absorption. |
| **GOLD** | $3886.5 (-1.54%) | `SHORT WATCH` | `BELOW VAL` | Trading below monthly VAL ($4,044, -3.9% vs VAL) in Macro Bear Stack. Conflicting evidence correctly keeps it in `WATCH`. |
| **INTC** | $64.64 (-5.56%) | `LONG WATCH` | `CLIMAX BOT` | Acute capitulation (-26% below 30D VWAP), but de-escalated from blind buying due to severe opposing orderflow (93% sell friction, -1.17M weekly CVD, 4 bearish stories). |
| **SILVER** | $49.36 (-1.11%) | `LONG WATCH` | `VWAP SUPPORT` | Holding Anchor Low VWAP ($49.27, +0.2%) with oversold 90D oscillator (-0.868); kept in `WATCH` due to bearish weekly CVD trend. |
| **BTC** | $77,465 (+0.20%) | `NO BIAS WATCH` | `WATCH` | Mid-range consolidation between monthly VAL ($80,182) and quarterly VAL ($75,951) with flat 24h drift (+0.20%). Direction pending. |

### 11.1 Visual UX Refinement: Scoped `VP WATCH` Archetype Label
* **Issue Discovered**: In [`web/src/render/scanner.js`](../web/src/render/scanner.js), any opportunity marked `contested` (including breakouts and value-area breakdowns) had its archetype string unconditionally overwritten with `'VP WATCH'`. For example, `GOLD` (which is `BELOW VAL`) and `ZEC` (which was `BREAKOUT`) were mislabeled in the sidebar as `VP WATCH`.
* **Fix**: Scoped `'VP WATCH'` specifically to `opp.archetype === ARCHETYPES.VP_RANGE_FADE`. Breakouts, breakdowns, and climaxes now display their true archetype names (`BELOW VAL`, `BREAKOUT`, `CLIMAX BOT`) while accurately retaining their `WATCH` status badge.





