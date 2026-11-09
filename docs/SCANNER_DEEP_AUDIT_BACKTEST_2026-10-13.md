# PEZ Market Opportunity Scanner: Exploratory Backtest Report

**Sample Universe:** BTC, AERO, SOL, AVAX, SUI, NEAR, ENA (7 available perpetual markets)
**Historical Cadence:** 2h closed candles; coverage depends on supplied history
**Total Score-Qualified Signals (>=60):** 776
**Chronological Holdout Signals:** 192 (shared chronological cutoff in the command-line runner)
**Assumed Round-Trip Execution Cost:** 10 bps per trade

## Direction-Adjusted Performance by Archetype

Returns are direction-adjusted net of the assumed round-trip cost: `BOTTOM REV`, `BREAKOUT LONG`, and `MOMENTUM LONG` are long; `CLIMAX TOP` and `TOP BREAKDOWN` are short; `EXTENDED` fades the 24h move. MFE/MAE are gross price excursions before costs.

| Archetype | Side | Sample (N) | Win Rate (48h) | Avg Ret (24h) | Avg Ret (48h) | Avg Ret (72h) | Avg MFE (48h) | Avg MAE (48h) | Asymmetry (MFE/MAE) | Profit Factor | Worst MAE (48h) |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| **`BOTTOM REV`** | long | 347 | 44.7% | +0.20% | +0.39% | -0.15% | +6.59% | -4.83% | **1.37x** | **1.15** | -28.0% |
| **`RECOVERY RALLY`** | long | 120 | 37.5% | +0.42% | -1.04% | -1.20% | +8.53% | -6.94% | **1.23x** | **0.75** | -19.2% |
| **`CLIMAX TOP`** | short | 110 | 52.7% | +0.11% | +1.03% | +1.61% | +7.40% | -7.63% | **0.97x** | **1.31** | -43.8% |
| **`TOP BREAKDOWN`** | short | 2 | 100.0% | +3.74% | +3.51% | +2.47% | +7.80% | -1.10% | **7.12x** | **∞** | -1.2% |
| **`TOP PULLBACK`** | short | 11 | 54.5% | -0.66% | -3.16% | -4.82% | +7.41% | -11.73% | **0.63x** | **0.43** | -24.3% |
| **`MOMENTUM LONG`** | long | 5 | 40.0% | -1.07% | -1.02% | -4.71% | +7.31% | -5.66% | **1.29x** | **0.71** | -10.0% |
| **`EXTENDED`** | fade | 181 | 50.3% | -0.21% | +0.08% | +0.75% | +7.46% | -8.03% | **0.93x** | **1.02** | -75.5% |

## Chronological Holdout

Signal rules and thresholds are unchanged across the split; this is a time-separated diagnostic, not a tuned/validated strategy. Small samples remain inconclusive.

| Archetype | Holdout N | Net Win Rate (48h) | Mean Net Return (48h) | Net Profit Factor |
|:---|---:|---:|---:|---:|
| **`BOTTOM REV`** | 47 | 63.8% | +5.24% | 4.36 |
| **`RECOVERY RALLY`** | 68 | 44.1% | +1.31% | 1.39 |
| **`CLIMAX TOP`** | 29 | 44.8% | -2.43% | 0.56 |
| **`TOP PULLBACK`** | 5 | 20.0% | -9.75% | 0.05 |
| **`EXTENDED`** | 43 | 55.8% | +2.04% | 1.60 |

## Score Calibration Diagnostics

These diagnostics include only the eight tracked directional archetypes, sampled at most once per 12 hours per market. Forward returns overlap across time and markets, so observations are not independent. Score bands and thresholds are descriptive only; none is selected or applied automatically. Compare development and holdout separately, and treat small samples as inconclusive.

| Score band | Development N | Dev win rate 48h | Dev mean 48h | Holdout N | Holdout win rate 48h | Holdout mean 48h |
|:---:|---:|---:|---:|---:|---:|---:|
| 0-59 | 694 | 48.3% | +0.02% | 166 | 54.2% | +2.83% |
| 60-69 | 183 | 42.6% | -0.72% | 42 | 61.9% | +6.58% |
| 70-79 | 311 | 46.0% | -0.25% | 78 | 50.0% | +0.87% |
| 80-89 | 86 | 45.3% | +0.16% | 63 | 46.0% | -0.17% |
| 90-100 | 4 | 25.0% | -0.73% | 9 | 44.4% | -3.31% |

### Candidate Score Cutoffs (48h)

| Minimum score | Development N | Dev win rate | Dev mean return | Holdout N | Holdout win rate | Holdout mean return |
|---:|---:|---:|---:|---:|---:|---:|
| 60 | 584 | 44.7% | -0.34% | 192 | 51.0% | +1.58% |
| 65 | 522 | 44.6% | -0.29% | 173 | 49.1% | +0.93% |
| 70 | 401 | 45.6% | -0.17% | 150 | 48.0% | +0.18% |
| 75 | 220 | 45.9% | -0.06% | 115 | 45.2% | -0.82% |
| 80 | 90 | 44.4% | +0.12% | 72 | 45.8% | -0.56% |
| 85 | 28 | 50.0% | +0.33% | 31 | 48.4% | -0.82% |
| 90 | 4 | 25.0% | -0.73% | 9 | 44.4% | -3.31% |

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

Shared holdout cutoff: `2026-07-10T22:48:00+00:00`.
Input as-of cutoff: `2026-10-13T18:32:17.869000+00:00`.

| Market | Closed bars | First open (UTC) | Last close (UTC) |
|---|---:|---|---|
| BTC | 5679 | 2025-06-27T12:00:00+00:00 | 2026-10-13T18:00:00+00:00 |
| AERO | 4982 | 2025-08-20T00:00:00+00:00 | 2026-10-09T04:00:00+00:00 |
| SOL | 5516 | 2025-06-27T12:00:00+00:00 | 2026-09-30T04:00:00+00:00 |
| AVAX | 5057 | 2025-07-31T06:00:00+00:00 | 2026-09-25T16:00:00+00:00 |
| SUI | 5478 | 2025-06-27T12:00:00+00:00 | 2026-09-27T00:00:00+00:00 |
| NEAR | 5679 | 2025-06-27T12:00:00+00:00 | 2026-10-13T18:00:00+00:00 |
| ENA | 5670 | 2025-06-27T16:00:00+00:00 | 2026-10-13T04:00:00+00:00 |
