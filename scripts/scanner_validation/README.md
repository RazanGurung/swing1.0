# Market Opportunity Scanner Validation & Backtest Suite

Current production revision: `2026-11-04-swing-targets-hierarchy-parity`.
The November 4 audit enforces signal hierarchy stabilization, structural level gating over generic taker flow, 2R–3R swing target calculations, a calibrated 10-point intensity scale, a $25M OI floor, and a multi-horizon 5–10% move capture backtest across retail swing holding horizons (1 day to 3 months) in both the JavaScript engine ([`scanner-service.js`](../../web/src/services/scanner-service.js)) and the Python reference model ([`scanner_model.py`](scanner_model.py)):
- **False-Flipping & Resistance Testing Remediation (The BTC Scenario)**: Gated generic `WHALE_ACCUMULATION` by `!isTesting30dResist && !isTesting90dResist && !hasAvwapResist && !isMacroHighRange`, and `WHALE_DISTRIBUTION` by `!isTesting30dSupport && !isTesting90dSupport && !hasAvwapSupport && !isMacroLowRange`. Prioritized structural tests (`VWAP_RESIST`, `VWAP_SUPPORT`) ahead of generic taker prints.
- **Debounced Candidate State Machine**: Required `!isOppContested` for `isOpposingDirection` and `challengerIsDecisive`, preventing unconfirmed watch ticks with conflicting sentiment or headwinds from wiping out active swing setups.
- **$25M Open Interest Floor**: Set `DEFAULT_MIN_SCANNER_OI` to $25,000,000, expanding universe coverage from 39 to 60 qualifying instruments.
- **Mathematical 2R & 3R Swing Targets**: Integrated exact $R = |\text{currentPx} - \text{invalidationPrice}|$ targets (`targetPrice2R`, `targetPrice3R`, `riskRewardRatio`), rendered in the detail modal UI.
- **10-Point Intensity Scaling**: Normalized intensity to `Math.max(0, Math.min(10, Math.round(score / 10)))` (0–10 scale).
- **Multi-Horizon Audit (`audit_swing_moves.py`)**: 13,868 signals evaluated across 10 instruments over 1d–90d: 69.8% capture $\ge 5\%$ moves and 47.6% capture $\ge 10\%$ moves over 14 days; 89.8% capture $\ge 5\%$ moves and 79.7% capture $\ge 10\%$ moves over 90 days (Profit Factor 1.13, Mean Return +2.36%).
- **Parity Verification**: The validation suite passes **98 tests** in Python and **305 tests** in Vitest with 100% parity.

Current production revision: `2026-11-03-volatility-calibrated-swing-parity`.
The November 3 deep audit and backtest enforces true statistical standard deviation ($\sigma$) integration, level-gating obstacle removal, touch vs. bounce confirmation, and statistical stop sizing across retail swing holding horizons (1 day to 2 months) across both the JavaScript engine ([`scanner-service.js`](../../web/src/services/scanner-service.js)) and the Python reference model ([`scanner_model.py`](scanner_model.py)):
- **Statistical Standard Deviation Computation**: Implemented `computeVwapAndSigmaFromCandles` calculating volume-weighted mean and variance across 42 bars (7D), 180 bars (30D), and 540 bars (90D).
- **$\sigma$-Adaptive Invalidation Stops (Slashing Stop-Outs by 8.4%–9.1%)**: Scaled invalidation stops structurally by $0.60\sigma_{30\text{d}}$ behind defended levels (e.g., $Level \pm 0.60\sigma_{30\text{d}}$), eliminating premature intra-candle wick liquidations on high-beta assets and turning 14-day hold returns positive (+0.024% vs -0.478% Baseline).
- **Self-Canceling Obstacle Removal**: Removed self-canceling checks (`distTo7dPct < -0.5` and `distTo30dPct < -0.5`) on 30D and 90D support/resistance tests, allowing valid bull market pullbacks to register support.
- **"Touch vs. Bounce" Level Confirmation**: Added confirmation branching into `classifySignalStage` for `VWAP_SUPPORT` and `VWAP_RESIST`, promoting confirmed bounce candles into `EARLY_CONFIRM` with tight structural invalidation.
- **Volatility-Calibrated Gating Window**: Calibrated proximity gating via $\max(1.2\%, \min(2.5\%, 0.55\sigma))$, preventing wide entries on high-beta tokens while maintaining BTC precision.
- **Parity Verification**: The validation suite passes **90 tests** in Python, **285 tests** in Vitest, and live smoke tests with 100% success.

Current production revision: `2026-11-02-swing-parity`.
The [November 2 audit](../../docs/PROJECT_STATUS.md) enforces mathematical boundary safety, Copilot neutral `HOLD` false-conflict remediation, and swing horizon alignment (1 day to 2 months) across both the JavaScript engine ([`scanner-service.js`](../../web/src/services/scanner-service.js)) and the Python reference model ([`scanner_model.py`](scanner_model.py)):
- **Directional Invariant Safety Guards**: Bounded long invalidation prices to $\min(\text{currentPx} \times 0.985, \text{level} \times 0.99)$ and short invalidation prices to $\max(\text{currentPx} \times 1.015, \text{level} \times 1.01)$, guaranteeing strict structural separation from current price.
- **Copilot Neutral `HOLD` Remediation**: Eliminated false orderflow opposition where neutral `HOLD` with $\ge 60\%$ conviction demoted breakouts/breakdowns to `WATCH`.
- **Background-Tab Smooth Exponential Decay**: Replaced 180s hard expiration cliff with `freshCopilotSignal`, introducing a 2-minute exponential half-life decay to eliminate 10–12 point score jumps upon tab switching.
- **Sidebar Ranking Hysteresis**: Widened the score deadband in `compareScannerOpportunities` to 2.0 points, preventing vertical card shuffling on micro-tick noise.
- **Parity Verification**: The validation suite passes **90 tests** in Python, **285 tests** in Vitest, and **28 Go packages** with zero regressions.

Current production revision: `2026-10-31-systematic-parity`.
The [October 31 audit](../../docs/SCANNER_CORRECTNESS_AUDIT_2026-10-31.md) enforces systematic long/short parity and intra-week trading horizon alignment (2–7 days) across both the JavaScript engine ([`scanner-service.js`](../../web/src/services/scanner-service.js)) and the Python reference model ([`scanner_model.py`](scanner_model.py)):
- **Bidirectional Tactical VWAP Horizons**: Added `is_testing_7d_resist` (`dist_to_7d_pct` between `-3.5%` and `0%` with `change_24h > 1.0`) and `is_testing_30d_support` (`dist_to_30d_pct` between `0%` and `+4.0%` with `change_24h < 1.5`), symmetrizing collision resolution, VWAP scoring proximity, and level reporting.
- **Intra-Week Swing Horizon & 365d/Tax-Year Anchoring**: Replaced lifetime ATH/ATL with 365-day rolling extremes (`highPrice` / `lowPrice` within 365d) and tax-year anchors (`avwapYtdHigh`, `avwapYtdLow`), removing multi-year inception anchor distortion without flattening natural market asymmetry.
- **Directional Squeeze Parity**: Symmetrized `has_long_squeeze_execution` with `funding > 0.015` and aligned `is_healthy_momentum_short` distance bounds.
- **Parity Verification**: The validation suite now passes **89 tests** in Python and **229 tests** in Vitest with zero regressions.

The [October 30 Signal Stage Differentiation](../../docs/SCANNER_DCA_VS_CONFIRMED_ANALYSIS.md)
evaluates 6-stage lifecycle progression (`EARLY_DCA` vs `CONFIRMED`) across 102,972 hourly bars in 20 markets over ~215 days.
The [October 13 repair](../../docs/SCANNER_REPAIR_2026-10-13.md) resolves baseline
price pairing, scalar fallback double repricing, independent CVD enrichment
identity, absorption self-conflict, liquidation-price provenance and sparse
verified-horizon gating. The Python classifier mirrors the numeric baseline,
pool, absorption, weekly evidence and conflict/copy changes; browser source
eligibility, ranking and result ordering are tested in JavaScript/Go.
Weights and numeric decision thresholds remain unchanged.


The October 8 revision `2026-10-08-source-accuracy` repaired monthly-only AVWAP support
labels and missing-7D formatting in both classifiers. The scanner suite now
passes **85 tests**, including the added JavaScript/Python monthly-support
cases. Production also preserves upstream metadata observation age and includes
delta enrichment/full history in indicator-cache invalidation; these browser
and backend contracts are covered separately. Architecture, settings and weights
are unchanged. See [repair and verification limits](../../docs/SCANNER_ACCURACY_REPAIR_2026-10-08.md).

The [wallet audit](../../docs/WHALE_POSITION_AUDIT_2026-10-08.md) supersedes the
initial additions-only direction rule. Schema 2 compares signed net changes,
including smaller reductions. The Python model and candle-only simulator still
do not replay wallet metadata; the numeric metadata-absent score path remains
covered by 85 tests, with wallet behavior checked separately in Go/JavaScript.
Production factor weights remain unchanged.

The October 8 [sampled wallet position feature](../../docs/WHALE_POSITION_TRACKING_2026-10-08.md)
adds fresh public signed-quantity evidence and opposing-growth WATCH conflicts.
The Python reference and candle-only simulator do not replay this live tracker.
Their 85 tests preserve the metadata-absent score path. Position behavior is
verified separately by Go arithmetic/race tests, JavaScript and live Chrome;
numeric factor weights remain unchanged.

Mathematical specification, cross-language reference model, and quantitative backtest simulator for the PEZ Terminal real-time opportunity scanner ([`scanner-service.js`](../../web/src/services/scanner-service.js)).

Stdlib-only Python 3.9+ — zero external dependencies.

October 9 wallet context adds sampled exposure, breadth, concentration, full wallet inspection and a bounded transition feed. Independent wallet snapshots use a separate guarded cache and do not renew taker-flow freshness. Numeric weights and schema 2 net-growth conflict rules are preserved. See [implementation and verification](../../docs/WHALE_TRACKER_EXPANSION_2026-10-09.md).

## Current acceptance scope

The scanner is currently used for informational market monitoring, not for trading decisions. Correctness checks cover input eligibility, source freshness, factor calculations, classifier parity, evidence/explanation consistency, rendering, and recovery. Trade outcomes and predictive calibration are outside current acceptance. Scanner observation journaling, its saved data, and journal-based optimization tools were removed September 30. The candle-only backtest remains an exploratory research utility. See [current implementation status](../../docs/SCANNER_IMPLEMENTATION_STATUS.md) for the September 30 deep audit, stability hardening, and remaining full-history/recovery verification gaps.

## Current live ordering — October 13

Ordering introduced in revision `2026-10-08-evidence-ranking` remains in the
current `2026-10-13-scanner-accuracy` revision: complete, coherent directional
candidates first, followed by complete WATCH rows, provisional directional
candidates, incomplete WATCH rows and toxic halts. Intensity, daily volume and
ticker break ties within each priority. Complete coverage requires all five
core groups with consistent readiness metadata. Conflicting evidence,
funding-only pressure, oscillator-only price/CVD distance hypotheses and resting liquidity estimates remain WATCH; reasons are
visible. Measured zero inputs and an absence of optional events remain valid.

The Python classifier mirrors numeric factor/archetype rules. Its reduced
offline universe adapter does not reproduce the browser's full source freshness
and new evidence-priority ordering; use the frontend ranking tests and live smoke
for that contract. Scores and grades still mean intensity. Verification passes
1,649 frontend tests, 84 Python tests, 6,000 combined seeded scenarios and all
17 live scanner checks. See [production ranking verification](../../docs/SCANNER_RANKING_OPTIMIZATION_2026-10-08.md).

## October 8 simulation verification

The expanded suite passes **84 tests**, including **5,000 seeded JavaScript/Python
scoring comparisons**, price-unit and repeatability invariants, and full-loop
causality/input checks. The candle-only simulator now uses exact windows,
closed-bar timestamps, a shared holdout cutoff with 72h label purging, HLC3 VWAP,
valid excursion/ratio reporting, and constant-time rolling sums. The seven-market
saved-history experiment does not show consistent improvement as intensity
scores rise. Live weights remain unchanged. See the
[dated evidence and optimization requirements](../../docs/SCANNER_SIMULATION_VALIDATION_2026-10-08.md).


---

## 1. Architecture Overview

The scanner validation harness provides the following components:

1. **Python Reference Model ([`scanner_model.py`](scanner_model.py)):**
   - Mirrors the JavaScript scoring rules; parity tests cover representative shared inputs, not predictive validity.
   - Reduced offline adapters for `largeTradeCache`, `candleCache`, `flowCache`, `liquidationCache`, `newsByCoin`, `cvdReadings`, `assetSnapshots`, `coinIndicatorCache`, and `jevSignalsByCoin`.
   - Implements separate $50M OI and $10M daily volume floors, shared indicator-cache reuse, non-linear factor scoring, dynamic scaling weights, multi-factor confluence bonuses, CVD oscillator divergences, whale orderflow imbalances, news catalyst scoring with ISO 8601 parsing, macro price range categorization, Monthly/Quarterly Volume Profiles, resting Liquidity Pool clusters, and Multi-Horizon VWAP stacks.
2. **Cross-Language Parity Suite ([`test_scanner_model.py`](test_scanner_model.py)):**
   - Model and cross-language tests validate factor equations, liquidity filters, letter grade boundaries, Volume Profile math, Liquidity Cluster math, selection symmetry, and edge cases.
   - Spawns Node.js directly to evaluate representative shared market scenarios against the JavaScript engine and asserts equality for classifier outputs, including selected evidence and explicit direction.
3. **Seeded simulations (`test_scoring_simulation.py`, `test_backtest_simulation.py`):**
   - Exercise actual JavaScript classification/weights and full-loop causality, timing, rolling-window, input and reporting invariants.
4. **Rolling Historical Backtest Simulator ([`backtest_scanner.py`](backtest_scanner.py)):**
   - Evaluates a reduced price-history signal model against cached 2h candles across up to 10 perpetual markets.
   - Computes direction-adjusted forward returns at 12h, 24h, 48h, and 72h horizons, Maximum Favorable Excursion (MFE), Maximum Adverse Excursion (MAE), and Profit Factor.
   - Reports score-band outcomes and a development/holdout cutoff sweep; diagnostics do not select or apply thresholds automatically.

---

## 2. Institutional Qualification & Liquidity Floor

To eliminate illiquid small-cap pairs and ensure only institutional-depth markets appear in rankings:
- **Floor Thresholds:** Notional OI must be at least $50,000,000 and 24-hour notional volume at least $10,000,000.
- **Selected Markets:** The same floors apply to the active chart coin. It remains available on the chart but does not enter the scanner feed below either floor.

---

## 3. Data Streams & Cache Integration

### Repository-wide Bybit boundary

Bybit is strictly for liquidation records and liquidation-related processing
throughout this codebase. Scanner liquidation intensity, burst/side aggregates
and liquidation-specific context may use those records. General market prices,
candles, books, ordinary trade/whale flow, CVD, volume profiles, funding, wallet
positions and execution inputs must not come from Bybit. Source metadata and
symbol discovery serve only the liquidation integration. Event prices retain
their venue/price kind and cannot replace Hyperliquid market prices. See
[the architecture contract](../../docs/ARCHITECTURE.md#bybit-source-boundary).

The [October 13 deep audit](../../docs/SCANNER_DEEP_AUDIT_2026-10-13.md) verifies
that boundary and records unresolved scoring/data interpretation findings.
Bybit bankruptcy prices currently pass the scanner's price-rejection gate;
documentation of the boundary does not mean that gate has been repaired.

### Current inputs

The opportunity scanner synthesizes all primary market data streams available in the terminal:

| Cache / Data Stream | Client Data Key | Backend Stream / Source | Utilization in Scoring |
|---|---|---|---|
| **Whale Trades** | `largeTradeCache` | `coin_flow.go` (ALL/WHALE) | Independent ≥$100k WHALE sample and qualifying live prints; ALL flow remains separate context |
| **Candles & History** | `rvwapSourceCache`, `candleCache` | `candlecache/store.go` | 4h history supports scanner-derived 7D/30D/90D VWAPs and Volume Profiles; scanner does not substitute other candle intervals for these lookbacks |
| **Order Flow Tape** | `flowCache` | `coin_flow.go` (Hyperliquid public trades) | Latest-500 ALL-trade sample; separate context, not whale-score fallback |
| **Liquidations** | `liquidationCache` | `internal/handlers/websocket/liquidation_feed.go` (Bybit; optional HyperCore/QuickNode) | Liquidation activity/side/bursts and liquidation-related context only; venue/price-kind provenance remains required |
| **Breaking News** | `newsByCoin` | `market_data_news.go` | ISO 8601 and epoch timestamps; asset-relevant market headlines are filtered and deduplicated before recency/count scoring and the bounded directional adjustment |
| **CVD Oscillator & Weekly CVD** | `cvdReadings` | `cvd-scan.go` / `cvd.go` / `cvd_weekly.go` | Latest finalized 1h oscillator reading and multi-week Weekly CVD (Monday 00:00 UTC boundary, WoW price displacement vs volume delta, pace projection, bull/bear divergences) |
| **Asset Snapshots** | `assetSnapshots` | `allMids` & `metaAndAssetCtxs` | Mark price, 24h dollar volume, open interest turnover, funding rate stress, macro ATH/ATL |
| **Indicator Cache** | `coinIndicatorCache` | Scanner candle engine | Shares scanner-derived 7D/30D/90D rolling VWAPs and 30D/90D volume profiles from the common 4h source; chart-only overlays do not affect scanner score or label |
| **Jev Signals** | `jevSignalsByCoin` | `internal/services/jev_service.go` through `jev-service.js` | Cached per-coin/horizon Jev context; up to +15 alignment, opposing-pressure penalties, -15 toxic-halt adjustment |

Scanner-derived Volume Profiles are OHLCV estimates: each candle's volume is assigned to a three-point proxy (25% at the low, 50% at the typical price, 25% at the high). This concentrates the estimate around typical trade prices rather than spreading volume uniformly across the entire range, but it is still not an exchange trade-level profile. Invalid OHLCV candles are excluded. Scanner 7D/30D/90D VWAPs and volume profiles use closed 4h history plus the forming 4h candle when that row is available. The forming row uses its observed partial volume and current market price (extending high/low as needed); its estimate refreshes with the source signature. This estimate can move until candle close and does not rewrite prior candles. If the feed has not supplied the current partial bar, the scanner retains the closed-bar calculation rather than inventing volume. Scanner scores use shared market snapshots and global flow/trade caches; chart-only overlays are display context and cannot promote or demote a card. Candle-derived factors can still be incomplete until background history hydration finishes, after which the scanner reevaluates from the common source. Whale direction comes from the newest timestamped live trade of at least $100,000 within the last hour. Smaller large-trade prints and older prints are excluded. Flow windows require a newest-trade timestamp within the last hour. Jev confluence expires after 60 seconds; toxic halts expire at their reported cooldown.

Scanner cards retain their computed numeric score with an `INT` intensity label and show `PROV` while core inputs are missing. The letter grade is available in the tooltip, not the compact badge, because it describes intensity rather than directional confidence. A visible evidence row lists coverage and `MIXED` when whale, CVD oscillator, weekly CVD, Jev, or strong relevant news evidence opposes a directional candidate. Scores are deterministic snapshots of the latest available inputs and are reevaluated as candle history and live feeds update. The tooltip exposes current core-input coverage: fresh CVD, all 7D/30D/90D VWAPs, usable volume-profile levels, a valid ATH/ATL range, and a recently closed 4h candle. The candle check requires the latest closed candle to be no more than eight hours old, or an explicit fresh no-trade range proof; an open current candle alone is not enough. A measured CVD value of `0` is available; a missing or stale CVD value is not. Coverage metadata does not change score math, grade, archetype or trade behavior; the October 8 ranking uses completeness before intensity. News, liquidation, and whale-flow streams remain optional because a measured absence of events is meaningful.

For live cards, `PROV` clears only at 5/5 core-input groups, including on `WATCH`. It describes source coverage, not setup confirmation or an actionable entry. September 29 screenshot review found `TOP PULLBACK` on ZEC and a contested value-area fade on GOOGL consistent with their displayed evidence. NVDA and ENA showed that `ABSORPTION LONG` overstated a positive OHLCV CVD candidate when other signals opposed it. October 2 screenshots led to `CVD LONG`/`CVD SHORT` labels for those candidates, while qualifying sell-print absorption retains `ABSORPTION LONG`. See [implementation status](../../docs/SCANNER_IMPLEMENTATION_STATUS.md#october-2-screenshot-driven-signal-clarity).

The later October 2 BTC, SPACEX, XYZ100, and WTI card review found the current candidate and watch labels consistent with their displayed evidence. In particular, a factor's magnitude can remain high when its direction opposes the play: XYZ100's weekly bearish divergence and WTI's negative oscillator appear under `MIXED · WATCH`. Recent taker-flow samples report trade count and elapsed window and do not independently confirm a longer-horizon CVD or profile setup. The [live card review](../../docs/SCANNER_IMPLEMENTATION_STATUS.md#october-2-live-card-review-15591602-pdt) records the snapshots.

On scanner startup, all currently qualified pairs with fresh asset snapshots are queued for the dedicated 600-day 4h candle-source warm-up, with the active ticker first, up to 80 scanner tickers, and up to three background probes in flight (matching the transport concurrency limit). A pending backend `202 warming` result is retried with bounded backoff (5s, 15s, 30s, 60s, then every minute) while the pair remains qualified. The scanner pair-count remains compact; its tooltip reports `WARM ready/total` and never replaces the count with a loading suffix. Completed sources are revalidated every 15 minutes. The shared cache holds 131 sources to accommodate 80 scanner pairs, 50 watchlist pairs, and the active pair without eviction churn. This tracks candle sources, not total score readiness. Per-card input coverage and read-only scanner diagnostics expose remaining source gaps; app startup is never blocked. Stable history uses closed bars, with the currently forming 4h bar included as a live estimate while valid OHLCV evidence is no more than two minutes old. Live CVD, order flow, whale prints, liquidations, price, and funding continue updating intrabar and are subject to freshness checks rather than candle-close locking.


### Evidence labels (September 29, 2026)

`VOL SQUEEZE` requires 31 valid, contiguous, nonzero-volume closed 4h candles ending at the latest closed boundary. One bar seeds the previous close. The last six bars are compared with the preceding 24: normalized mean true range must be at most 65% of baseline, six-bar trading-range width at most 70% of the mean of four prior six-bar ranges, and no recent true range may exceed 125% of baseline mean. The thresholds establish a conservative implementation rule and remain uncalibrated. Current/forming bars do not influence this test. Missing, stale, gapped or invalid history cannot establish compression.

High turnover with a small net daily move falls back to neutral `HIGH TURNOVER` / `TURNOVER` when contraction is unproven. Scores still measure opportunity intensity.

Funding-only positioning pressure displays `SQZ RISK L/S`. Executed squeeze evidence requires a qualifying recent 15-minute directional liquidation burst and matching 24h movement; long squeeze execution retains the positive-carry gate. Chart chrome and scanner tooltips use the same current predicted hourly funding snapshot. The settled-history fallback is identified in the chart cell tooltip.

Value-area fades show `Testing VAH` / `Testing VAL`, with `setupEvidence.levelState: testing`, level name and price. Proximity does not confirm rejection or a support hold; follow-through remains unconfirmed. CVD divergence annotations describe candidates rather than confirmed absorption.

Missing inputs add `PROV`, and `MIXED` surfaces opposing whale flow/positions, mixed whale/sweep evidence, Jev pressure, weekly CVD trend/divergence, or strong relevant news sentiment. Oscillator sign does not create generic directional opposition: it measures price-minus-scaled-CVD distance, not the sign of volume delta. Oscillator-only reversal/follow-through hypotheses carry `cvd-oscillator-candidate` and remain WATCH. Matching weekly divergence uses `weekly-cvd-candidate`, still an OHLCV estimate. The existing closed oscillator uses the preceding bar; neither source measures signed taker flow. Strong opposing news needs at least two relevant stories, a news score of at least 70, and directional sentiment confidence of at least 0.6. These labels expose conflicts without treating intensity as confirmation.

The September 29 evidence-label update preserved weights and ranking, although removing irrelevant news changed its contribution. The October 8 update subsequently introduced evidence-priority ordering. These statuses express evidence quality; they are not success probabilities. Renko and Heikin-Ashi remain chart overlays.

### Current label-context rules

Revision `2026-09-29-label-context` adds `TOP PULLBACK` (upper-range drop without available level break) and `RECOVERY RALLY` (lower historical range but >8% above monthly VAH or >15% above 30D VWAP). `TOP BREAKDOWN` requires price at least 0.5% below every available 30D VWAP and monthly POC reference; without either reference, the label remains `TOP PULLBACK`. These are live price comparisons, not closed-bar confirmation. Score factors and weighting are unchanged.

The current revision is `2026-10-13-scanner-accuracy`; the October 2 liquidity-floor and label-context rules remain in force. VWAP support requires price at or above the level and resistance requires price at or below it. A positive 90D oscillator against flat 24h price is labeled a heuristic follow-through candidate; a decline of at least 0.2% permits reversal wording. A moderate daily selloff more than 3% above monthly VAH or 10% above 30D VWAP cannot be called `CLIMAX BOTTOM`; the extreme −14% branch remains available outside macro-high range. These are classification and explanation rules, not calibrated outcome claims.

User-facing whale labels describe qualifying public-trade buy/sell pressure without inferring trader identity. VAH/VAL location labels now say `ABOVE VAH` / `BELOW VAL` and leave continuation unconfirmed. A value-area fade with at least two observed opposing sources among whale flow, weekly CVD and Jev pressure remains a directional model candidate but displays `VP WATCH` and records `confirmation: contested`, `presentation: watch`; the score and Jev adjustment are preserved. Python parity and the offline backtest direction map include the new archetypes.

### Scanner evaluation cadence

Scanner evaluations use a coalesced wall-clock timer, capped at once per second, independently of animation frames and panel visibility. Background tabs and hidden scanner panels continue evaluating while skipping card paints. Source maintenance requests evaluation every 30 seconds when no market message arrives. Observation capture, the server writer, the saved file, and journal-based optimization tools have been removed. The existing candle-only simulator remains a proxy, not evidence that the current composite is predictive.

---

## 4. Key Mathematical Formulations

### A. Factor Scoring Engine
- **Overextension Score ($S_{\text{ext}} \in [0, 100]$):**
  $$S_{\text{ext}} = \min\left(100, \text{round}\left(100 \times \tanh\left(\frac{|\Delta P_{24h}|}{10}\right)\right)\right)$$
- **Liquidation Score ($S_{\text{liq}} \in [0, 100]$):**
  $$\text{liqRatio} = \frac{\text{val}_{15m}}{\max(10000, \text{vol}_{24h} / 96)}$$
  $$S_{\text{liq}} = \min(100, \text{round}(\text{baseScore} + \text{burstBonus} + \text{whaleBonus}))$$
- **Volume Turnover Score ($S_{\text{vol}} \in [0, 100]$):**
  $$\text{turnover} = \frac{\text{vol}_{24h}}{\text{OI}}$$
  $$S_{\text{vol}} = \min(100, \text{round}(\min(100, 100 \times \tanh(\text{turnover} / 4.0)) \times 0.70 + \text{absVolBonus} \times 0.75))$$
- **Funding Stress Score ($S_{\text{fund}} \in [0, 100]$):**
  $$S_{\text{fund}} = \min\left(100, \text{round}\left(100 \times \tanh\left(\frac{|\text{Funding}|}{0.03}\right)\right)\right)$$
- **Volume Profile (VP) Sub-Score ($S_{\text{vp}} \in [0, 100]$):**
  Evaluates 30D (Monthly) and 90D (Quarterly) institutional Value Area dynamics:
  - **Actionable VAH Breakout (`VP_VAH_BREAK`):** Price cleanly clearing Value Area High with positive momentum in actionable proximity: $P \in [\text{VAH} \times 1.002, \text{VAH} \times 1.08]$ with $\Delta P_{24h} > 1.0\%$, strictly guarded against macro cycle tops ($R_{\text{pct}} < 70\%$, $|(P - \text{POC})/\text{POC}| \le 18\%$, $D_{30\text{D}} \le 10\%$) (Score $\ge 85$).
  - **Actionable VAL Breakdown (`VP_VAL_BREAK`):** Price slicing below Value Area Low with negative momentum in actionable proximity: $P \in [\text{VAL} \times 0.92, \text{VAL} \times 0.998]$ with $\Delta P_{24h} < -1.0\%$, strictly guarded against macro cycle bottoms ($R_{\text{pct}} > 35\%$, $|(P - \text{POC})/\text{POC}| \le 18\%$, $D_{30\text{D}} \ge -10\%$) (Score $\ge 85$).
  - **Boundary Rejection / Fade (`VP_RANGE_FADE`):** Testing within $[-2.5\%, +0.6\%]$ of VAH or $[-0.6\%, +2.5\%]$ of VAL with opposing order flow or divergence (Score $\ge 75$).
  - **POC Overextension:** $|(P - \text{POC}) / \text{POC}| \ge 8.0\%$ (Score $\ge 70$).
  - **POC Reclaim:** $|(P - \text{POC}) / \text{POC}| \le 1.2\%$ and $|\Delta P_{24h}| \ge 2.0\%$ (Score $\ge 65$).
- **Liquidity Pool / Cluster Sub-Score ($S_{\text{pool}} \in [0, 100]$):**
  Evaluates resting 10x/25x/50x stop clusters from liquidations:
  - **Overhead Magnet (`LIQ_MAGNET`):** Resting short stops $\ge \$250,000$ in $[+0.2\%, +4.5\%]$ range with $\Delta P_{24h} > 0.5\%$ (Score $\ge 75$).
  - **Downside Cascade Risk:** Resting long stops $\ge \$250,000$ in $[-4.5\%, -0.2\%]$ range with $\Delta P_{24h} < -0.5\%$ (Score $\ge 75$).
  - **Sweep & Reject Reversal (`LIQ_SWEEP_REV`):** Cluster cleared within 20m and price rejected at least 0.2% across its level, within 2.5% proximity. Executed liquidations may support reversal evidence but never count as resting pool notional.
- **Multi-Horizon VWAP & Anchored VWAP (AVWAP) Confluence:**
  - **AVWAP Mathematical Formulation:**
    $$\text{AVWAP} = \frac{\sum_{i = \text{anchor}}^{N} \text{TypicalPrice}_i \times \text{Volume}_i}{\sum_{i = \text{anchor}}^{N} \text{Volume}_i}, \quad \text{where } \text{TypicalPrice}_i = \frac{H_i + L_i + C_i}{3}$$
  - **UTC Calendar Anchors:** Yearly Open (Jan 1 00:00 UTC), Quarterly Open (Q1/Q2/Q3/Q4 00:00 UTC), Monthly Open (1st of month 00:00 UTC), Weekly Open (Monday 00:00 UTC).
  - **Cycle High / Low Anchors:** Highest high and lowest low across valid series requiring $\ge 2\%$ prominence threshold.
  - **Bullish Macro Stacks:** $P > 7\text{D} > 30\text{D} > 90\text{D}$ or $P > \text{Week} > \text{Month} > \text{Quarter} (> \text{Year})$ on $\Delta P_{24h} > 0$ adds $+8$ to VWAP factor score.
  - **Bearish Macro Stacks:** $P < 7\text{D} < 30\text{D} < 90\text{D}$ or $P < \text{Week} < \text{Month} < \text{Quarter} (< \text{Year})$ on $\Delta P_{24h} < 0$ adds $+8$ to VWAP factor score.
  - **Anchor High Resistance / Reclaim:** Testing within $[-2.0\%, +0.6\%]$ of cycle peak AVWAP on $\Delta P_{24h} > 1.0\%$ elevates VWAP score to $\ge 85$ (`AVWAP High resist`). Breaking $[+0.6\%, +3.5\%]$ above cycle peak AVWAP on $\Delta P_{24h} > 2.0\%$ triggers `BREAKOUT_LONG` (`AVWAP High reclaim`).
  - **Anchor Low Support:** Holding within $[-0.6\%, +2.0\%]$ of cycle trough AVWAP elevates VWAP score to $\ge 80$ (`AVWAP Low support`).
  - **Yearly / Quarterly Open Support & Resistance:** Elevated to $\ge 82$ / $\ge 78$ on resistance tests and $\ge 78$ / $\ge 75$ on support tests.
  - **Weekly / Monthly Open Support:** Elevated to $\ge 68$ on support tests.
  - **90D Quarterly VWAP Resistance & Support:** Elevated to $\max(S_{\text{vwap}}, 80)$ on resist and $\max(S_{\text{vwap}}, 75)$ on support.
- **CVD Oscillator, Extreme Price Levels & Late-Week Confluence Score ($S_{\text{cvd}} \in [0, 100]$):**
  Combines the 90D normalized CVD oscillator with multi-week Cumulative Volume Delta (CVD) trend, direct price floor/ceiling extremes, and late-week counter-trade confluence:
  - **90D CVD Oscillator:** Bounded oscillator $[-1.0, +1.0]$ derived from price minus scaled candle-volume-delta proxies ($cvd\_scale = 0.25$, peak amplitude normalization).
  - **Direct Extreme Exhaustion Levels:**
    - **Lower Price Floor ($v \le -0.80$):** Severe price discount relative to aggressive volume delta absorption. Empirically yields a **59.0% 48h long win rate** (+1.34% average return, 1.18x MFE/MAE ratio across >500k 1h candles). Triggers bullish divergence, qualifies `CLIMAX_BOTTOM` capitulation, and scales score progressively from 85 to 98.
    - **Upper Price Ceiling ($v \ge +0.80$):** Severe price premium relative to deteriorating volume delta. Triggers bearish divergence, qualifies `CLIMAX_TOP` exhaustion, and scales score progressively from 85 to 98.
  - **Weekly Boundary Convention (`1W-MON00`):** UTC Monday 00:00:00 boundary. Tracks previous week close $P_{\text{prev\_close}}$ and total OHLCV-estimated delta $CVD_{\text{prev}}$, and current week mark price $P_{\text{curr}}$ and cumulative delta $CVD_{\text{curr}}$.
  - **Week-over-Week (WoW) Price Displacement:**
    $$\Delta P_{\text{WoW}}\% = \frac{P_{\text{curr}} - P_{\text{prev\_close}}}{P_{\text{prev\_close}}} \times 100\%$$
  - **Intra-Week Pace Projection:**
    $$CVD_{\text{proj}} = \frac{CVD_{\text{curr}}}{f_{\text{elapsed}}}, \quad \text{where } f_{\text{elapsed}} = \min\left(1.0, \frac{\text{elapsedMs}}{7 \times 24 \times 3600 \times 1000}\right)$$
  - **Weekly Bearish Divergence:** Price higher WoW ($\Delta P_{\text{WoW}} \ge +0.2\%$) with negative or sharply deteriorating projected weekly CVD:
    $$CVD_{\text{curr}} < 0 \quad \text{OR} \quad \left(CVD_{\text{prev}} > 0 \text{ and } CVD_{\text{proj}} < 0.5 \times CVD_{\text{prev}} \text{ with } f_{\text{elapsed}} \ge 0.25\right)$$
    Elevates `cvdScore` to $\ge 75$, triggers `Weekly bear div (+X.X%)` under `CVD SHORT`, and flags `opposing weekly CVD bear divergence` in opposing long setups.
  - **Weekly Bullish Divergence:** Price lower WoW ($\Delta P_{\text{WoW}} \le -0.2\%$) with positive weekly CVD accumulation:
    $$CVD_{\text{curr}} > 0 \quad \text{OR} \quad \left(CVD_{\text{prev}} < 0 \text{ and } CVD_{\text{proj}} > 0.5 \times CVD_{\text{prev}} \text{ with } f_{\text{elapsed}} \ge 0.25\right)$$
    Elevates `cvdScore` to $\ge 75$, triggers `Weekly bull div (-X.X%)` under `CVD LONG`, and flags `opposing weekly CVD bull divergence` in opposing short setups.
  - **Late-Week Counter-Trade Confluence:**
    When elapsed week fraction $f_{\text{elapsed}} \ge 0.55$ (Thursday noon UTC through Sunday):
    - **Late-Week Bull Div + Lower CVD Extreme ($v \le -0.80$):** High-conviction counter-trend long candidate (`Late-week bull counter`). Empirical 48h long win rate jumps to **65.7%** (+1.27% average return, 1.51x MFE/MAE ratio). Sets `isConfluenceCounterLong`, boosts base score to $\ge 95$, and qualifies directly for `ARCHETYPES.CVD_LONG`.
    - **Late-Week Bear Div + Upper CVD Extreme ($v \ge +0.80$):** High-conviction counter-trend short candidate (`Late-week bear counter`). Empirical 48h short win rate jumps to **56.1%** (+0.34% average short return). Sets `isConfluenceCounterShort`, boosts base score to $\ge 95$, and qualifies directly for `ARCHETYPES.CVD_SHORT`.
  - **Weekly Trend Alignment:** When both WoW price and weekly CVD move in the same direction, evaluates as `Weekly trend: Bullish aligned` or `Weekly trend: Bearish aligned` (estimated trend context, not divergence; the existing trend compares partial current-week and full previous-week totals).
  - **Negative Compact Volume Formatting:** Formatted via signed compact notation (`_fmt_vol` / `compactVolume`) preserving scale suffixes for negative values (e.g. `-3.27M`, `-698.79K`).
- **Whale Trade Flow Score ($S_{\text{whale}} \in [0, 100]$):**
  Uses the independent qualifying WHALE sample or a qualifying live print. ALL trade flow is separate context and cannot create a whale score. Winning print evidence uses its own notional and direction.
- **News Catalyst Score ($S_{\text{news}} \in [0, 100]$):**
  Counts unique asset-relevant market headlines published in the last six hours. A shared deterministic title policy (`web/src/services/scanner-news-policy.json`) excludes retail offers and unrelated assets, requires market-topic language, and deduplicates normalized titles/publisher suffixes. Newest duplicates take precedence. Aliases were seeded from the backend news profiles; the policy is heuristic and can miss relevant stories. The news panel retains excluded stories. The score is capped at 80 and increases with story count and whether the latest story is within two hours. ISO 8601 and epoch timestamps are supported. Sentiment accepts numeric values and bullish/bearish labels. Its base weight is 0.03; it is excluded from the dominant-factor and confluence counts. For clearly directional archetypes, sentiment confidence $|N_{bull}-N_{bear}|/(N_{bull}+N_{bear})$ can add or subtract at most 2 points. When at least two relevant stories yield a news score of 70 or more and directional sentiment confidence of 0.6 or more against a setup, the setup is marked `MIXED`/`WATCH` and explains the conflict. News is supporting context, not a primary scoring driver. Sentiment labels are trusted inputs; the scanner does not perform NLP or verify article truth.

### B. Hierarchical Scaling Weights Engine
Base weights $w_i^{\text{base}}$ are dynamically scaled by factor intensity, with high-frequency microstructure flow strictly bounded to preserve higher-timeframe stability:
- **Structural Core Factors:** $w_{\text{vwap}}^{\text{base}} = 0.24$ (primary structural anchor; boosted $1.8\times$ on resistance tests), $w_{\text{cvd}}^{\text{base}} = 0.22$ (boosted $1.8\times$ on extremes $|v| \ge 0.80$ or absorption), $w_{\text{ext}}^{\text{base}} = 0.20$, $w_{\text{vol}}^{\text{base}} = 0.20$, $w_{\text{fund}}^{\text{base}} = 0.16$ (boosted $1.6\times$ on high carry into resistance), $w_{\text{liq}}^{\text{base}} = 0.15$.
  $$w_{\text{struct}} = w_{\text{struct}}^{\text{base}} \times \left(1 + \left(\frac{S_i}{100}\right)^{1.5}\right)$$
- **Auxiliary Structural Factors (when active):** $w_{\text{vp}}^{\text{base}} = 0.18$ (boosted $1.8\times$ on breakout), $w_{\text{mis}}^{\text{base}} = 0.18$, $w_{\text{news}}^{\text{base}} = 0.03$.
- **Real-Time Microstructure Flow Factors (Bounded Scaling):** $w_{\text{whale}}^{\text{base}} = 0.12$ (boosted $1.25\times$ on absorption), $w_{\text{pool}}^{\text{base}} = 0.12$ (boosted $1.25\times$ on magnet pull/sweep).
  $$w_{\text{flow}} = w_{\text{flow}}^{\text{base}} \times \left(1 + 0.6 \times \left(\frac{S_i}{100}\right)^{1.5}\right)$$
The composite score balances a structural anchor peak with bounded real-time catalyst lift:
$$S_{\text{struct\_peak}} = \max(S_{\text{ext}}, S_{\text{liq}}, S_{\text{vol}}, S_{\text{fund}}, S_{\text{vwap}}, S_{\text{cvd}}, S_{\text{mis}}, S_{\text{vp}})$$
$$S_{\text{flow\_peak}} = \max(S_{\text{whale}}, S_{\text{pool}})$$
$$S_{\text{peak}} = \begin{cases} S_{\text{struct\_peak}}, & \text{if } S_{\text{flow\_peak}} \le S_{\text{struct\_peak}} \\ \text{round}\left(S_{\text{struct\_peak}} + \min\left(20, (S_{\text{flow\_peak}} - S_{\text{struct\_peak}}) \times 0.40\right)\right), & \text{otherwise} \end{cases}$$
$$S_{\text{comp}} = \min\left(100, \text{round}\left((0.50 \times S_{\text{peak}} + 0.50 \times \overline{S}_{\text{weighted}}) \times C_{\text{mult}}\right)\right)$$
The confluence multiplier counts the active factors at least 45, de-correlating price-only streams when no order flow or liquidity stream is elevated. Real-time flow provides bounded additive catalyst lift without allowing transient 15m prints to swing composite ranks.

### C. Tactical Archetypes
The engine evaluates setups across a strict three-tier hierarchy:
1. **Regime Shifts & Arbitrage:** `MISPRICING ARB`, `LIQ SWEEP REV`, `LONG SQUEEZE`, `SHORT SQUEEZE`, `LIQ FLUSH`, `BOTTOM REV`, `RECOVERY RALLY`, `CLIMAX TOP`, `CLIMAX BOTTOM`, `TOP BREAKDOWN`, `TOP PULLBACK`.
2. **Macro Structure & Breakouts:** `VP VAH BREAK`, `VP VAL BREAK`, `BREAKOUT LONG`, `BREAKDOWN SHORT`, `CVD LONG`, `CVD SHORT`, `VOL SQUEEZE`.
3. **Order Flow & Key Level Inflections:** `ABSORPTION LONG`, `ABSORPTION SHORT`, `VWAP RESIST`, `VWAP SUPPORT`.
4. **Filtered Microstructure Catalysts:** `WHALE ACCUMULATION` (guarded against Macro Bear Stacks), `WHALE DISTRIBUTION` (guarded against Macro Bull Stacks and macro lows), `VP RANGE FADE`, `LIQ MAGNET`, `MOMENTUM LONG`, `MOMENTUM SHORT`, `HIGH TURNOVER`, `VOL SPIKE`, `EXTENDED`, and `WATCH`.

### D. Institutional Letter Grade Tiers
- **`A+`:** Composite Score $\ge 90$ (highest intensity tier)
- **`A`:** Composite Score $78 - 89$ (high intensity tier)
- **`B`:** Composite Score $60 - 77$ (moderate intensity tier)
- **`C`:** Composite Score $45 - 59$ (lower intensity tier)
- **`D`:** Composite Score $< 45$ (lowest intensity tier)

---

## 5. Exploratory Historical Backtest Results

The generated report uses direction-adjusted **net** returns: long archetypes are measured long, `CLIMAX TOP` and `TOP BREAKDOWN` short, and `EXTENDED` fades the 24h move. Each return deducts a fixed 10 bps round-trip cost; this is a generic assumption, not venue-specific fee or slippage data. MFE/MAE remain gross excursions and worst MAE is the worst per-signal adverse excursion, not portfolio drawdown. This is a reduced simulation, not a replay of the live scanner: funding is fixed, volume and OI are estimated, and historical liquidations, order flow, CVD, news, and Jev signals are absent. Entries are modeled at the signal candle close with an exact 12h per-market cooldown. The runner shares a cutoff at 80% of the common eligible time range and purges development outcomes reaching it; thresholds remain fixed across the split and are not fit to the earlier sample. Calibration tables include only eight directional archetypes, and their overlapping forward returns are not independent. Treat results as exploratory, not evidence of live profitability.

Historical record from the earlier simulator, [`BACKTEST_REPORT.md`](BACKTEST_REPORT.md):
- **Universe:** SUI, ENA, AERO, SEI, SOL, BTC, OP, JUP, NEAR, AVAX (10 perpetual markets)
- **Coverage:** 180 days of cached 2h candles; the checked-in report currently evaluates 355 score-qualified signals for archetype metrics and 737 directional events for score calibration. Counts and metrics change when candle fixtures change.

The full direction-adjusted matrix and separate chronological holdout summary are maintained in [`BACKTEST_REPORT.md`](BACKTEST_REPORT.md) and regenerated by the backtest command below.

## 6. Validation scope

Cross-language parity tests check deterministic scanner behavior against shared fixtures. The candle-only simulator is exploratory and does not reproduce all live inputs. Screenshot review can identify logic and explanation defects, but does not establish predictive accuracy. No journal-based calibration pipeline or production weight tuning is active.

## 7. Running the Tests & Backtest

Run the scanner model, cross-language parity, and candle-only backtest tests:
```bash
python3 -m unittest discover -s scripts/scanner_validation -p 'test_*.py'
```

Run the focused JavaScript scanner Vitest suites:
```bash
cd web && npx vitest run src/services/__tests__/scanner-service.test.js src/render/__tests__/scanner.test.js
```

Run the historical backtest simulator:
```bash
python3 scripts/scanner_validation/backtest_scanner.py
```

Run from existing saved data without downloads or a project report/cache:
```bash
PYTHONDONTWRITEBYTECODE=1 python3 scripts/scanner_validation/backtest_scanner.py \
  --snapshot data/candle-snapshot.json.gz --report /private/tmp/pez-scanner-history.md
```

The default backtest command downloads candles into `scripts/scanner_validation/data/`. The running scanner and unit/parity tests do not write this cache. Remove these disposable downloads with `make clean-scanner-cache`; the next backtest downloads them again. This leaves the live `data/candle-snapshot.json.gz`, execution journal, and saved validation reports intact. Live candle persistence replaces one snapshot and excludes series unused for seven days; scanner observation journaling remains retired.

The October 4 [saved-data cleanup](../../docs/SAVED_DATA_CLEANUP_2026-10-04.md)
moved all 10 old candle downloads (3.39 MB) out of the project, then deleted
raw smoke/performance and CVD reports and test caches (9.65 MB). All 66 Python
scanner/backtest tests passed without those downloads. Use
`make clean-generated-data` for the combined cleanup after reviewing future
reports. The retained Markdown backtest report describes its historical inputs;
rerunning the simulator downloads a newer market window.

Output report is generated at [`BACKTEST_REPORT.md`](BACKTEST_REPORT.md).

### Deep Multi-Market Backtest & Calibration Engine (`scripts/backtest_engine.py`)

For in-depth quantitative analysis of scanner archetypes across 20 high-liquidity crypto markets (103,194 1-hour candles, ~7.2 months of live Hyperliquid candle history) served directly from the resident server at `http://localhost:5001/api/chart-candles`:

```bash
python3 scripts/backtest_engine.py
```

This engine:
- Queries resident server candles with native CVD delta arrays via `/api/chart-candles`.
- Evaluates rolling 90-day CVD oscillators, anchored weekly CVDs (Monday 00:00 UTC), rolling multi-horizon VWAPs (7D, 30D, 90D), and Volume Profiles (POC, VAH, VAL).
- Evaluates forward price reactions across 1h, 4h, 12h, 24h, 48h, and 72h forward holding horizons, including MFE (Maximum Favorable Excursion), MAE (Maximum Adverse Excursion), win rates, and net profit factors after 10 bps round-trip slippage/fees.
- Compares baseline vs. calibrated scanner archetypes, demonstrating an +87% relative improvement in 48h net returns (+0.23% to +0.43%) and highlighting that volume-backed Breakouts (PF 2.03) and Weekly CVD trend alignment (PF 1.89) deliver the strongest edge.

Full findings and archetype comparison tables are detailed in [`BACKTEST_REPORT.md`](BACKTEST_REPORT.md).

## September 2026 implementation audit

See [the audit report](../../docs/SCANNER_AUDIT_2026-09-27.md) for corrected defects, freshness policies, validation, and remaining model limitations. Automatic scanner rendering is coalesced to once per second. Production market snapshots expire after five minutes; live mids expire after one minute. VWAP/VP lookbacks require valid OHLCV and consecutive 4h buckets, or explicit upstream requested-range coverage for sparse history. Python parity validates shared classifier fixtures; the offline universe adapter does not reproduce browser hydration and freshness. Profile breakout badges use distance from VAH/VAL, independent of the 24-hour move.


## September 28 repair contracts and tools

See [repair validation](../../docs/SCANNER_REPAIR_VALIDATION_2026-09-28.md) for measured coverage and limitations, and [current implementation status](../../docs/SCANNER_IMPLEMENTATION_STATUS.md) for subsequent label changes. The current revision is `2026-10-13-scanner-accuracy`; the October 2 liquidity-floor and label-context rules remain in force. Numeric scanner cards remain immediate snapshots; tooltips expose coverage and the latest taker-flow sample count and elapsed window.

- Candle array responses carry `X-PEZ-Candle-Provenance`, including verified range, REST fetch completion, coverage start, gap state, server clock, and source revision. REST verification must cross the current 4h boundary. Closed history expires after 15 minutes; the forming OHLCV estimate expires after 2 minutes. A live tick or HTTP receipt cannot finalize an old partial.
- One wall-clock maintenance timer also handles pageshow, online, and visibility resume. Background hydration remains bounded to three browser requests, with cancellation, backoff, and deterministic refresh offsets. Pending/failed attempts retain diagnostic metadata.
- `setupDirection` and `setupEvidence` identify the selected setup. Neutral or ambiguous setups receive no guessed directional Jev adjustment. Whale conflicts remain explicit; possible absorption requires observed buyer flow. VWAP/profile labels describe raw scanner values and OHLCV approximations.
- CVD readings retain `finalized`, `verifiedThroughMs`, `sourceRevision`, `deltaMethod`, and `enrichmentCoverage`. A provisional reading can be replaced for the same bar; a finalized reading can be corrected by a newer `sourceRevision`. Provisional readings cannot fire confirmed-bar alerts.

Run a scanner browser smoke against an isolated server:

```bash
PEZ_URL=http://127.0.0.1:5002 PEZ_CDP_URL=http://127.0.0.1:9223 \
  PEZ_SCANNER_SMOKE_MS=600000 PEZ_SCANNER_SMOKE_REPORT=/tmp/scanner-smoke.json \
  node scripts/scanner_live_smoke.mjs
```

It checks the deployed revision, live source recovery, numeric scores, resume reevaluation, visible-response proof, separate freshness policies, and page exceptions. The default duration is three minutes; use the ten-minute override above for expired/restored sources sharing the background budget. The bounded `window.getScannerDebugState()` reads diagnostic summaries only. Resume events exercise recovery handlers; they do not represent a real machine sleep or an overnight soak.

For a background-tab evaluation check, set `PEZ_SCANNER_SMOKE_BACKGROUND_MS=60000` and `PEZ_SCANNER_SMOKE_MS=120000`. The smoke activates a separate blank tab, checks that evaluations continue while the app is hidden, then restores the app. Use an isolated server and a separate browser profile; the smoke closes its test tabs and removes any profile it launched.

Near-expiry proof renews from fourteen minutes while closed-history eligibility remains fifteen. Proactive unchanged replies have a thirty-second attempt cooldown. Known range proof must include the prior bucket. Legacy scalar-only headers remain supported.

Closed CVD cache reads exclude the forming 1h bucket and carry existing REST proof independently of live-tail age. Unverified closed bars remain provisional while a budgeted suffix repair runs; scans no longer repeatedly fetch a full 91-day range merely because a permanent feed was shed. Pending scanner hydrate retries now cap at one minute, preserving three browser slots and backend single-flight/budget pacing.

### October 13 repaired data contracts

- A repriced daily change is paired with its current price to reconstruct the prior-day price. The fallback `(priorDay + 2 * current)/3` is a price baseline, not measured traded-volume VWAP. A scalar candle-change fallback may update the 24h-change display, but cannot overwrite a retained rich mark/change/source-age pair.
- The common derived-indicator entry gate is five rows; each 7D/30D/90D/profile/calendar horizon still requires its own samples and coverage. Verified sparse history is permitted, unverified gaps are not. One usable horizon does not make core readiness complete.
- Absorption's sell print is the hypothesized absorbed event. Separate opposing whale aggregates, sampled wallet growth, weekly data, news and Jev still create WATCH conflicts.
- Only native execution-price liquidation evidence can establish a price rejection. Bybit bankruptcy and other explicit external/incomparable coordinates remain liquidation activity/context without supplying native sweep levels. Resting estimates do not suppress valid execution evidence. Active pool side, notional, nearest distance and score are attributed to that same qualifying pool.
- CVD reads carry complete derived `resultId` and computation-start `computedAtMs`. Later distinct same-bar results can replace independently repaired 5m/30m enrichment without changing the 1h revision. Delayed responses are rejected, unchanged results advance the watermark, and equal-millisecond corrections await the next poll. Alert state still processes each confirmed bar once. See [the API contract](../../docs/API.md#cvd-scans).
- Internal `VOL SPIKE` and `MISPRICING ARB` enums remain compatible; scanner display names are VOLUME ACTIVITY and HL SESSION GAP. The first measures current turnover, not a historical volume spike; the second compares this Hyperliquid instrument with its Hyperliquid candle close at the underlying venue's closing time, not an external cash quote.
- Elevated factor counts include correlated activity. The multiplier is unchanged and does not count independent directional confirmations. Optional Jev/flow/news/wallet coverage remains unequal; existing scores are monitoring intensity, not calibrated success probabilities.

### Operator screenshot interpretation — October 30

The [October 30 operator review](../../docs/SCANNER_SCREENSHOT_REVIEW_2026-10-30.md)
evaluates four live terminal screenshots on port 5001:
- `BTC` (74 INT, `CVD LONG`, `LONG WATCH` with `Sell friction (91%)`): extreme floor discount ($v = -0.846$) held as WATCH due to +$1.30M whale short additions, 9:1 taker sell dominance, and 91% Copilot sell conviction.
- `XYZ100` (100 INT, `CVD LONG`, `LONG WATCH` with `CVD candidate (-4.0%)`): extreme $v = -0.997$ floor discount held as WATCH due to $624K in large sell prints and $2.18M in taker sells dumping into bids.
- `NVDA` (91 INT, `TOP BREAKDOWN`, `SHORT CANDIDATE` with `Below levels (-5.3%)`): macro structural break below Monthly VAL ($210.39) and Quarterly VAL ($211.53) confirmed by accelerating bearish weekly CVD (-175K).
- `SKHY` (79 INT, `BREAKDOWN SHORT`, `SHORT CANDIDATE` with `Raw 30D break (-4.9%)`): technical breakdown below 30D VWAP anchor ($153.51) confirmed by weekly CVD flipping negative (-33K vs +136K).

### Operator screenshot interpretation — October 13

The [BTC/HYPE operator review](../../docs/SCANNER_SCREENSHOT_REVIEW_2026-10-13.md)
reproduces intensities 67 and 73 and explains candidate/WATCH ordering. Wallet
growth is signed position-size change at a common valuation price, separately
from current holdings and public buy/sell flow. Partial growth comparisons can
coexist with full current-holdings coverage; one-wallet additions are explicitly
concentrated. Stale wallet data supplies no directional evidence and does not
automatically invalidate core readiness. Wallet growth adds no numeric bonus;
eligible opposing net growth can add a WATCH conflict, while aligned growth
does not erase independent conflicts. Bybit never supplies wallet or position
data. Screenshot arithmetic/source review is separate from runtime freshness
and backend-version verification.
