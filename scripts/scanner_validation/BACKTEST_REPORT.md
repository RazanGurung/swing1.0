# PEZ Market Opportunity Scanner: Multi-Horizon Backtest & Move Capture Audit

## November 4, 2026: 5–10% Move Capture & 2R–3R Swing Target Audit (`audit_swing_moves.py`)

- **Universe:** BTC, ETH, SOL, SUI, AERO, NEAR, AVAX, ENA, DOGE, ARB (Top 10 Perpetual Markets)
- **Minimum Open Interest (OI) Cutoff:** $25,000,000 (25M)
- **Cadence & Lookback:** 5,042 closed 4h candles per market (~2.3 years)
- **Total Signal Evaluations:** 13,868 signals
- **Execution Cost Modeled:** 10 bps round-trip fee

### Multi-Horizon Forward Performance Matrix

| Horizon | Signals | Win Rate | Mean Return | Profit Factor | $\ge 5\%$ Move Capture | $\ge 10\%$ Move Capture | 2R Target Hit | 3R Target Hit | Invalidation Stop-out |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **1 Day (24h)** | 13,868 | 48.52% | -0.04% | 0.97 | 23.5% | 6.6% | 6.2% | 2.1% | 24.6% |
| **2 Days (48h)** | 13,868 | 48.82% | +0.05% | 1.02 | 36.5% | 13.8% | 12.2% | 5.5% | 38.0% |
| **3 Days (72h)** | 13,868 | 48.80% | +0.02% | 1.01 | 44.4% | 19.9% | 16.2% | 8.5% | 46.4% |
| **1 Week (7d)** | 13,868 | 46.83% | -0.50% | 0.89 | 59.1% | 33.9% | 24.0% | 14.1% | 64.0% |
| **2 Weeks (14d)\*** | 13,868 | 46.88% | -0.46% | 0.93 | **69.8%** | **47.6%** | **28.8%** | **18.5%** | 73.0% |
| **1 Month (30d)** | 13,868 | 46.06% | -0.63% | 0.94 | **79.6%** | **61.5%** | **31.7%** | **22.5%** | 81.5% |
| **2 Months (60d)** | 13,868 | 49.83% | +0.42% | 1.03 | **86.5%** | **73.9%** | **32.4%** | **23.9%** | 85.8% |
| **3 Months (90d)** | 13,868 | **52.05%** | **+2.36%** | **1.13** | **89.8%** | **79.7%** | **32.5%** | **24.4%** | 88.4% |

*\* Core swing target window: 1 Day to 2 Weeks (up to 3 Months max).*

### Signal Hierarchy Audit (2-Week Swing Horizon Breakdown)

| Archetype | Count | Win Rate | Mean Return | 5% Move Capture | 10% Move Capture | 2R Win Rate | 3R Win Rate |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`VWAP RESIST`** | 5,156 | 51.28% | +0.34% | 65.1% | 41.1% | 32.0% | 23.5% |
| **`VWAP SUPPORT`** | 2,468 | 45.54% | +0.46% | 63.1% | 39.6% | 29.5% | 19.7% |
| **`CLIMAX BOTTOM`** | 1,870 | 39.25% | -2.24% | 74.7% | 55.5% | 20.6% | 10.3% |
| **`BOTTOM REV`** | 1,752 | 41.27% | -1.68% | 74.5% | 49.6% | 25.9% | 14.4% |
| **`CLIMAX TOP`** | 948 | 48.84% | -4.14% | 77.0% | 59.2% | 25.9% | 9.6% |
| **`EXTENDED`** | 813 | 46.74% | +1.68% | 82.7% | 65.6% | 29.2% | 19.4% |
| **`RECOVERY RALLY`** | 379 | 45.12% | +0.70% | 74.7% | 63.3% | 36.4% | 21.9% |
| **`MOMENTUM SHORT`** | 181 | 64.64% | +3.94% | 74.6% | 56.9% | 33.7% | 17.1% |
| **`BREAKDOWN SHORT`** | 95 | 61.05% | +1.73% | 90.5% | 58.9% | 42.1% | 33.7% |
| **`TOP PULLBACK`** | 77 | 41.56% | -6.69% | 77.9% | 54.5% | 19.5% | 6.5% |
| **`BREAKOUT LONG`** | 60 | 45.00% | +0.29% | 75.0% | 53.3% | 30.0% | 21.7% |
| **`MOMENTUM LONG`** | 46 | 30.43% | -7.49% | 82.6% | 43.5% | 32.6% | 26.1% |
| **`TOP BREAKDOWN`** | 23 | 65.22% | +4.70% | 82.6% | 60.9% | 30.4% | 17.4% |

---

## Historical Exploratory Baseline (2h Candles, N=752)

**Sample Universe:** BTC, AERO, SUI, SOL, NEAR, ENA (6 available perpetual markets)
**Historical Cadence:** 2h closed candles; coverage depends on supplied history
**Total Score-Qualified Signals (>=60):** 752
**Chronological Holdout Signals:** 232 (shared chronological cutoff in the command-line runner)
**Assumed Round-Trip Execution Cost:** 10 bps per trade

## Direction-Adjusted Performance by Archetype

Returns are direction-adjusted net of the assumed round-trip cost: `BOTTOM REV`, `BREAKOUT LONG`, and `MOMENTUM LONG` are long; `CLIMAX TOP` and `TOP BREAKDOWN` are short; `EXTENDED` fades the 24h move. MFE/MAE are gross price excursions before costs.

| Archetype | Side | Sample (N) | Win Rate (48h) | Avg Ret (24h) | Avg Ret (48h) | Avg Ret (72h) | Avg MFE (48h) | Avg MAE (48h) | Asymmetry (MFE/MAE) | Profit Factor | Worst MAE (48h) |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| **`BOTTOM REV`** | long | 354 | 47.5% | +0.38% | +0.59% | -0.21% | +6.86% | -5.01% | **1.37x** | **1.22** | -77.6% |
| **`RECOVERY RALLY`** | long | 125 | 37.6% | -0.22% | -1.50% | -1.71% | +7.88% | -6.96% | **1.13x** | **0.64** | -19.2% |
| **`CLIMAX TOP`** | short | 60 | 61.7% | +0.23% | +1.34% | +2.69% | +9.53% | -9.97% | **0.96x** | **1.33** | -43.8% |
| **`TOP BREAKDOWN`** | short | 1 | 100.0% | +1.66% | +10.90% | +8.01% | +14.32% | -1.29% | **11.07x** | **∞** | -1.3% |
| **`TOP PULLBACK`** | short | 9 | 55.6% | -2.32% | -2.51% | -7.29% | +5.63% | -11.04% | **0.51x** | **0.56** | -24.3% |
| **`BREAKOUT LONG`** | long | 3 | 33.3% | +0.64% | +0.70% | -0.51% | +5.76% | -3.70% | **1.56x** | **1.22** | -8.2% |
| **`BREAKDOWN SHORT`** | short | 11 | 36.4% | -2.19% | -0.67% | -0.34% | +4.29% | -5.93% | **0.72x** | **0.80** | -18.7% |
| **`MOMENTUM LONG`** | long | 5 | 60.0% | +0.27% | +0.44% | -4.23% | +8.07% | -5.10% | **1.58x** | **1.20** | -10.0% |
| **`MOMENTUM SHORT`** | short | 18 | 38.9% | +0.65% | +0.43% | +2.54% | +7.16% | -3.77% | **1.90x** | **1.21** | -10.8% |
| **`EXTENDED`** | fade | 166 | 50.0% | -0.22% | +0.37% | +0.89% | +7.67% | -7.74% | **0.99x** | **1.11** | -52.5% |

## Chronological Holdout

Signal rules and thresholds are unchanged across the split; this is a time-separated diagnostic, not a tuned/validated strategy. Small samples remain inconclusive.

| Archetype | Holdout N | Net Win Rate (48h) | Mean Net Return (48h) | Net Profit Factor |
|:---|---:|---:|---:|---:|
| **`BOTTOM REV`** | 44 | 68.2% | +6.01% | 4.46 |
| **`RECOVERY RALLY`** | 73 | 43.8% | +0.36% | 1.10 |
| **`CLIMAX TOP`** | 40 | 57.5% | -0.32% | 0.93 |
| **`TOP BREAKDOWN`** | 1 | 100.0% | +10.90% | ∞ |
| **`TOP PULLBACK`** | 7 | 42.9% | -4.86% | 0.34 |
| **`BREAKOUT LONG`** | 1 | 100.0% | +11.54% | ∞ |
| **`BREAKDOWN SHORT`** | 3 | 0.0% | -6.52% | 0.00 |
| **`MOMENTUM SHORT`** | 3 | 33.3% | +0.31% | 1.82 |
| **`EXTENDED`** | 60 | 55.0% | +2.28% | 1.71 |

## Score Calibration Diagnostics

These diagnostics include only the eight tracked directional archetypes, sampled at most once per 12 hours per market. Forward returns overlap across time and markets, so observations are not independent. Score bands and thresholds are descriptive only; none is selected or applied automatically. Compare development and holdout separately, and treat small samples as inconclusive.

| Score band | Development N | Dev win rate 48h | Dev mean 48h | Holdout N | Holdout win rate 48h | Holdout mean 48h |
|:---:|---:|---:|---:|---:|---:|---:|
| 0-59 | 591 | 44.0% | -0.29% | 144 | 53.5% | +1.74% |
| 60-69 | 203 | 42.9% | -0.68% | 50 | 56.0% | +4.56% |
| 70-79 | 265 | 46.4% | -0.16% | 99 | 55.6% | +1.83% |
| 80-89 | 49 | 44.9% | -0.51% | 75 | 49.3% | +0.03% |
| 90-100 | 3 | 0.0% | -7.56% | 8 | 50.0% | -3.40% |

### Candidate Score Cutoffs (48h)

| Minimum score | Development N | Dev win rate | Dev mean return | Holdout N | Holdout win rate | Holdout mean return |
|---:|---:|---:|---:|---:|---:|---:|
| 60 | 520 | 44.6% | -0.44% | 232 | 53.4% | +1.66% |
| 65 | 446 | 43.9% | -0.52% | 208 | 53.4% | +1.57% |
| 70 | 317 | 45.7% | -0.28% | 182 | 52.7% | +0.86% |
| 75 | 167 | 46.1% | +0.02% | 127 | 48.0% | -0.52% |
| 80 | 52 | 42.3% | -0.91% | 83 | 49.4% | -0.30% |
| 85 | 13 | 38.5% | -2.87% | 32 | 56.2% | +0.50% |
| 90 | 3 | 0.0% | -7.56% | 8 | 50.0% | -3.40% |

## Archetype Diagnostics

### 1. `BOTTOM REV`
- The metrics above are descriptive of this reduced model only; they do not validate the live multi-stream signal or establish causality.

### 2. `CLIMAX TOP`
- Short-side returns and adverse excursions are descriptive only; they do not establish that the archetype protects capital.

### 3. `TOP BREAKDOWN`
- The displayed returns are short-side returns. Small samples require broader out-of-sample validation before drawing conclusions.

### 4. `BREAKOUT LONG` and `EXTENDED`
- Small samples are inconclusive. `EXTENDED` is evaluated as a fade of the 24h move.

## Method and Limits

This is a reduced price-history simulation, not a replay of the live multi-stream scanner. It uses 2h candles, HLC3 candle-proxy VWAPs, cumulative observed-history extremes, a fixed funding input, estimated 24h volume, and simulated open interest; it does not replay historical liquidations, order flow, CVD, news, or Jev signals. Estimated OI does not establish historical live-universe eligibility. Entries are modeled at the signal candle close; each forward return subtracts a fixed 10 bps round-trip cost (not venue-specific fees/slippage), and an exact 12h per-market cooldown limits repeated signals. The final 20% of the common eligible time range in the command-line runner is reported separately as a chronological holdout; development observations whose 72h labels reach the holdout cutoff are purged. The command-line runner uses a shared cutoff across markets; rules are not fitted on the earlier sample. Diagnostics are exploratory and do not establish predictive validity or profitability.

Shared holdout cutoff: `2026-08-13T17:36:00+00:00`.
Input as-of cutoff: `2026-11-02T21:00:11.225000+00:00`.

| Market | Closed bars | First open (UTC) | Last close (UTC) |
|---|---:|---|---|
| BTC | 5083 | 2025-09-05T06:00:00+00:00 | 2026-11-02T20:00:00+00:00 |
| AERO | 5083 | 2025-09-05T06:00:00+00:00 | 2026-11-02T20:00:00+00:00 |
| SUI | 5083 | 2025-09-05T06:00:00+00:00 | 2026-11-02T20:00:00+00:00 |
| SOL | 5083 | 2025-09-05T06:00:00+00:00 | 2026-11-02T20:00:00+00:00 |
| NEAR | 5083 | 2025-09-05T06:00:00+00:00 | 2026-11-02T20:00:00+00:00 |
| ENA | 5083 | 2025-09-05T06:00:00+00:00 | 2026-11-02T20:00:00+00:00 |
