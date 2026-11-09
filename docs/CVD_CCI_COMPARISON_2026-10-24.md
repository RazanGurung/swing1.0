# CVD distance oscillator versus CCI — October 24, 2026

CCI had better observed results in this historical comparison. The default CVD distance oscillator did not demonstrate superior standalone reversal performance. The paired calendar-week uncertainty intervals include zero, so the sample does not establish a persistent winner.

Primary comparison: 49 markets, 1h candles, default 30D CVD lookback, held-out August 28–October 19, 2026. Fade outward extreme crossings, enter the next candle open, measure 48h returns, require 72h between entries per market/indicator, subtract 10 bps round trip.

| Indicator | Threshold | Signals | 48h net win rate | Average 48h net return |
|---|---:|---:|---:|---:|
| CVD distance | ±0.8 | 380 | 48.42% | -0.586% |
| CVD distance, near bounds | ±0.98 | 266 | 50.38% | -0.444% |
| CCI(20), standard | ±100 | 743 | 50.87% | -0.400% |
| CCI(20), stronger extreme | ±200 | 640 | 55.47% | +0.615% |
| CCI(20), development-frequency matched | ±255 | 438 | 57.08% | +0.573% |
| Price midpoint distance, CVD removed | ±0.8 | 383 | 50.13% | -0.096% |

The CCI ±255 threshold was selected solely to match development event frequency; no return outcomes selected it. Holdout frequencies differ. Fixed ±100 and ±200 results are included to avoid relying on the matched threshold.

Lower CVD extremes performed better than upper extremes: longs won 55.84% with +1.469% average 48h net return (154 events); shorts won 43.36% with −1.986% average net return (226 events). This is a sample-specific asymmetry.

Fully enriched holdout sensitivity: 35 markets had 100% lower-timeframe composite-delta coverage. On those markets CVD ±0.80 had 47.57% wins and −0.536% mean net return (267 events); frequency-matched CCI had 57.23% wins and +0.703% mean net return (318 events). The broad conclusion survives excluding markets with holdout fallback.

At 90D, the CVD adjustment improved the midpoint-only control, while default 30D results were mixed across timeframes. It therefore adds some information, but this study does not establish a reliable performance advantage over CCI.

Python matched 30,144 production JavaScript values exactly. All 22,228 sensitivity-study events passed independent entry-time, holdout-boundary and 72h nonoverlap checks. Additional synthetic checks verified next-open entry, direction, cost deduction, cooldown and rejection of truncated outcomes.

The study tests explicit threshold-based mean-reversion rules. It does not evaluate discretionary divergence selection, trend filters, stops, funding or executable live trading. The chronological holdout is only about seven weeks, markets are correlated, and historical live feed health/arrival/revisions cannot be reconstructed.

Reproducible Python: `scripts/cvd_validation/compare_cci.py`. Raw artifacts: `/private/tmp/pez-cvd-cci-20261024/`.

Snapshot saved: 2026-10-25T03:56:44.818000+00:00. SHA-256: `3dcf0b1579daf779827e2664b246ea4319c0cc0dceed7431ea4db812db1a4c71`.

Universe: 49 native Hyperliquid crypto markets with at least 200 days of contiguous 1h history. This is the currently retained universe, not a historical survivorship-free universe.

Common raw period: 2026-03-30T11:00:00+00:00 to 2026-10-19T14:00:00+00:00. Latest 30% holdout: 2026-08-28T15:00:00+00:00 to 2026-10-19T14:00:00+00:00. Every outcome must end before the holdout end.

## Method

- Production oscillator formula: default 30D normalization, 0.25 CVD scale, prior-bar distance, time-window maximum-amplitude denominator. Also report the 90D setting.
- CCI uses HLC3, a 20-bar SMA, and 0.015 times mean absolute deviation. CCI6D uses six calendar days of bars to match the default oscillator price-band duration.
- CROSS_OUT fades the first outward threshold crossing: upper extreme short, lower extreme long. REENTRY waits for a crossing back inside the extreme. These are explicit trading hypotheses, not complete discretionary setups.
- All signals are evaluated at the plotted bar close. Entry is the next bar open. Production CVD's existing one-bar lag is preserved; delayed CCI is an additional timing control.
- One event per indicator/market per 72 hours, preventing overlapping 12/24/48/72h outcomes. Different markets remain correlated. No portfolio, leverage, stops or compounding is simulated.
- Subtract a fixed 10 bps round-trip cost. Funding, actual fees, execution latency and venue slippage are absent. MFE/MAE are gross intraperiod OHLC excursions, not realized returns or portfolio drawdown.
- Matched CCI thresholds are chosen from 50–350 in steps of 5 to match development event counts. No future returns are used for threshold selection. Holdout event counts need not match.
- MIDPOINT removes only the CVD baseline adjustment (scale=0), retaining price bands, lag and amplitude normalization.
- Composite deltas are reconstructed from retained 30m history and recent 5m bars, with chart-bar signed-volume fallback outside coverage. All contributing lower-timeframe bars must have closed before the display bar closes. Historical feed arrival/health and revisions cannot be replayed from this snapshot.
- No settings were selected for favorable holdout outcomes. The sample has already been observed by the project/user; a chronological holdout does not guarantee genuinely unseen market data.

## Verification

Python matched 30,144 production JavaScript output points; maximum absolute error 0. Passed 6 prefix-invariance checks and two analytic CCI checks.

## 1h, 30D, cross_out

| Indicator | Threshold | Signals | 24h win % | 24h net % | 48h win % | 48h net % | Median 48h % | 48h MFE % | 48h MAE % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CVD_0.80 | 0.80 | 380 | 54.21 | -0.48 | 48.42 | -0.59 | -0.20 | 5.67 | 7.31 |
| CVD_0.98 | 0.98 | 266 | 52.63 | -0.48 | 50.38 | -0.44 | 0.15 | 5.75 | 7.40 |
| CCI20_100 | 100.00 | 743 | 51.55 | -0.17 | 50.87 | -0.40 | 0.14 | 5.84 | 6.30 |
| CCI20_200 | 200.00 | 640 | 53.12 | 0.04 | 55.47 | 0.61 | 0.68 | 6.32 | 5.93 |
| CCI20_MATCHED | 255.00 | 438 | 59.36 | 0.12 | 57.08 | 0.57 | 0.92 | 6.29 | 6.43 |
| CCI6D_MATCHED | 170.00 | 403 | 56.33 | 0.43 | 58.81 | 0.46 | 1.05 | 6.22 | 6.28 |
| CCI20_DELAY1_MATCHED | 255.00 | 438 | 58.45 | 0.24 | 56.85 | 0.53 | 0.99 | 6.12 | 6.42 |
| MIDPOINT_0.80 | 0.80 | 383 | 55.09 | 0.01 | 50.13 | -0.10 | 0.07 | 5.89 | 6.69 |

## 1h, 30D, reentry

| Indicator | Threshold | Signals | 24h win % | 24h net % | 48h win % | 48h net % | Median 48h % | 48h MFE % | 48h MAE % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CVD_0.80 | 0.80 | 378 | 53.97 | -0.09 | 52.65 | -0.41 | 0.41 | 5.99 | 7.04 |
| CVD_0.98 | 0.98 | 266 | 50.38 | -0.59 | 50.38 | -0.61 | 0.03 | 5.69 | 7.44 |
| CCI20_100 | 100.00 | 745 | 47.92 | -0.26 | 45.50 | -0.51 | -0.51 | 5.62 | 6.34 |
| CCI20_200 | 200.00 | 637 | 51.33 | 0.14 | 55.89 | 0.46 | 0.70 | 6.09 | 5.92 |
| CCI20_MATCHED | 255.00 | 435 | 58.85 | 0.26 | 56.55 | 0.42 | 0.92 | 5.99 | 6.30 |
| CCI6D_MATCHED | 170.00 | 408 | 62.25 | 0.50 | 52.94 | 0.09 | 0.39 | 6.23 | 6.16 |
| CCI20_DELAY1_MATCHED | 255.00 | 435 | 56.55 | 0.24 | 59.31 | 0.46 | 1.04 | 5.98 | 6.19 |
| MIDPOINT_0.80 | 0.80 | 385 | 51.95 | -0.15 | 54.03 | 0.11 | 0.52 | 5.93 | 6.58 |

## 1h, 90D, cross_out

| Indicator | Threshold | Signals | 24h win % | 24h net % | 48h win % | 48h net % | Median 48h % | 48h MFE % | 48h MAE % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CVD_0.80 | 0.80 | 218 | 54.59 | -1.13 | 53.67 | -1.11 | 0.46 | 5.96 | 8.77 |
| CVD_0.98 | 0.98 | 132 | 53.79 | -0.89 | 52.27 | -1.16 | 0.66 | 6.21 | 9.20 |
| CCI20_100 | 100.00 | 743 | 51.55 | -0.17 | 50.87 | -0.40 | 0.14 | 5.84 | 6.30 |
| CCI20_200 | 200.00 | 640 | 53.12 | 0.04 | 55.47 | 0.61 | 0.68 | 6.32 | 5.93 |
| CCI20_MATCHED | 305.00 | 255 | 61.18 | 0.22 | 59.22 | 0.46 | 1.17 | 6.09 | 6.31 |
| CCI6D_MATCHED | 235.00 | 254 | 57.87 | 0.35 | 58.66 | 0.09 | 0.94 | 6.07 | 6.61 |
| CCI20_DELAY1_MATCHED | 305.00 | 255 | 61.57 | 0.50 | 60.00 | 0.53 | 1.05 | 6.07 | 6.14 |
| MIDPOINT_0.80 | 0.80 | 215 | 57.21 | -0.62 | 49.30 | -1.79 | -0.06 | 5.74 | 8.67 |

## 1h, 90D, reentry

| Indicator | Threshold | Signals | 24h win % | 24h net % | 48h win % | 48h net % | Median 48h % | 48h MFE % | 48h MAE % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CVD_0.80 | 0.80 | 222 | 54.50 | -0.76 | 58.11 | -0.84 | 1.09 | 5.87 | 8.33 |
| CVD_0.98 | 0.98 | 132 | 50.76 | -0.93 | 51.52 | -1.53 | 0.11 | 6.02 | 9.41 |
| CCI20_100 | 100.00 | 745 | 47.92 | -0.26 | 45.50 | -0.51 | -0.51 | 5.62 | 6.34 |
| CCI20_200 | 200.00 | 637 | 51.33 | 0.14 | 55.89 | 0.46 | 0.70 | 6.09 | 5.92 |
| CCI20_MATCHED | 305.00 | 255 | 60.39 | 0.49 | 58.82 | 0.49 | 1.07 | 6.06 | 6.06 |
| CCI6D_MATCHED | 235.00 | 252 | 59.13 | -0.24 | 55.95 | -0.01 | 0.43 | 5.87 | 6.53 |
| CCI20_DELAY1_MATCHED | 305.00 | 255 | 59.22 | 0.42 | 60.39 | 0.39 | 0.74 | 5.96 | 6.01 |
| MIDPOINT_0.80 | 0.80 | 212 | 52.83 | -1.03 | 49.06 | -1.59 | -0.24 | 5.59 | 8.48 |

## 2h, 30D, cross_out

| Indicator | Threshold | Signals | 24h win % | 24h net % | 48h win % | 48h net % | Median 48h % | 48h MFE % | 48h MAE % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CVD_0.80 | 0.80 | 125 | 56.00 | 0.38 | 50.40 | -0.09 | 0.08 | 5.99 | 6.38 |
| CVD_0.98 | 0.98 | 84 | 51.19 | -0.20 | 53.57 | -0.40 | 0.21 | 5.86 | 6.89 |
| CCI20_100 | 100.00 | 222 | 54.95 | 0.40 | 53.60 | 0.76 | 0.47 | 6.00 | 5.48 |
| CCI20_200 | 200.00 | 163 | 62.58 | 1.34 | 61.35 | 1.50 | 1.43 | 6.39 | 4.93 |
| CCI20_MATCHED | 220.00 | 142 | 63.38 | 1.28 | 62.68 | 1.84 | 1.39 | 6.55 | 4.80 |
| CCI6D_MATCHED | 155.00 | 132 | 56.06 | 0.52 | 59.85 | 0.60 | 1.34 | 6.02 | 6.05 |
| CCI20_DELAY1_MATCHED | 220.00 | 141 | 65.96 | 1.19 | 63.12 | 1.58 | 1.34 | 6.41 | 4.69 |
| MIDPOINT_0.80 | 0.80 | 127 | 54.33 | 0.21 | 54.33 | -0.04 | 0.76 | 5.70 | 6.18 |

## 2h, 30D, reentry

| Indicator | Threshold | Signals | 24h win % | 24h net % | 48h win % | 48h net % | Median 48h % | 48h MFE % | 48h MAE % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CVD_0.80 | 0.80 | 125 | 52.00 | 0.03 | 54.40 | 0.50 | 0.68 | 6.03 | 6.07 |
| CVD_0.98 | 0.98 | 84 | 53.57 | -0.24 | 54.76 | -0.16 | 0.30 | 5.82 | 6.88 |
| CCI20_100 | 100.00 | 224 | 57.14 | 0.36 | 52.23 | 0.33 | 0.28 | 5.69 | 4.93 |
| CCI20_200 | 200.00 | 164 | 60.98 | 0.96 | 60.37 | 1.09 | 1.31 | 6.06 | 4.98 |
| CCI20_MATCHED | 215.00 | 146 | 60.96 | 1.11 | 63.01 | 1.22 | 1.32 | 6.07 | 4.90 |
| CCI6D_MATCHED | 155.00 | 138 | 56.52 | 0.63 | 50.72 | 0.20 | 0.06 | 5.84 | 5.62 |
| CCI20_DELAY1_MATCHED | 215.00 | 146 | 62.33 | 1.30 | 56.85 | 1.23 | 0.78 | 6.00 | 4.91 |
| MIDPOINT_0.80 | 0.80 | 129 | 51.16 | -0.24 | 57.36 | 0.24 | 0.61 | 5.45 | 6.01 |

## 2h, 90D, cross_out

| Indicator | Threshold | Signals | 24h win % | 24h net % | 48h win % | 48h net % | Median 48h % | 48h MFE % | 48h MAE % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CVD_0.80 | 0.80 | 77 | 61.04 | 0.36 | 51.95 | -0.09 | 0.45 | 6.26 | 6.72 |
| CVD_0.98 | 0.98 | 44 | 63.64 | -0.33 | 54.55 | -1.00 | 0.31 | 6.02 | 8.10 |
| CCI20_100 | 100.00 | 222 | 54.95 | 0.40 | 53.60 | 0.76 | 0.47 | 6.00 | 5.48 |
| CCI20_200 | 200.00 | 163 | 62.58 | 1.34 | 61.35 | 1.50 | 1.43 | 6.39 | 4.93 |
| CCI20_MATCHED | 270.00 | 87 | 74.71 | 2.23 | 73.56 | 3.17 | 2.52 | 7.79 | 4.54 |
| CCI6D_MATCHED | 220.00 | 79 | 64.56 | 0.68 | 58.23 | 0.37 | 0.68 | 6.32 | 5.97 |
| CCI20_DELAY1_MATCHED | 270.00 | 87 | 71.26 | 1.64 | 73.56 | 2.47 | 1.46 | 7.20 | 4.73 |
| MIDPOINT_0.80 | 0.80 | 75 | 61.33 | 0.08 | 49.33 | -1.16 | -0.34 | 5.69 | 7.04 |

## 2h, 90D, reentry

| Indicator | Threshold | Signals | 24h win % | 24h net % | 48h win % | 48h net % | Median 48h % | 48h MFE % | 48h MAE % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CVD_0.80 | 0.80 | 81 | 48.15 | -0.42 | 51.85 | -0.31 | 0.09 | 5.63 | 6.76 |
| CVD_0.98 | 0.98 | 44 | 56.82 | 0.22 | 61.36 | 0.27 | 1.30 | 6.41 | 7.21 |
| CCI20_100 | 100.00 | 224 | 57.14 | 0.36 | 52.23 | 0.33 | 0.28 | 5.69 | 4.93 |
| CCI20_200 | 200.00 | 164 | 60.98 | 0.96 | 60.37 | 1.09 | 1.31 | 6.06 | 4.98 |
| CCI20_MATCHED | 270.00 | 87 | 70.11 | 1.38 | 71.26 | 2.55 | 2.12 | 7.15 | 4.79 |
| CCI6D_MATCHED | 220.00 | 81 | 61.73 | 0.22 | 49.38 | -0.19 | -0.12 | 5.58 | 5.98 |
| CCI20_DELAY1_MATCHED | 270.00 | 87 | 73.56 | 1.79 | 63.22 | 2.31 | 1.28 | 7.00 | 4.89 |
| MIDPOINT_0.80 | 0.80 | 76 | 48.68 | 0.40 | 46.05 | -0.69 | -0.39 | 5.19 | 6.54 |

## 4h, 30D, cross_out

| Indicator | Threshold | Signals | 24h win % | 24h net % | 48h win % | 48h net % | Median 48h % | 48h MFE % | 48h MAE % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CVD_0.80 | 0.80 | 169 | 56.80 | -0.21 | 53.25 | -0.13 | 0.71 | 5.83 | 6.88 |
| CVD_0.98 | 0.98 | 115 | 48.70 | 0.01 | 49.57 | -0.10 | -0.08 | 6.04 | 6.95 |
| CCI20_100 | 100.00 | 323 | 58.51 | 0.37 | 57.28 | 1.00 | 0.78 | 6.51 | 5.70 |
| CCI20_200 | 200.00 | 189 | 60.32 | 0.55 | 57.14 | 0.41 | 0.51 | 6.08 | 6.01 |
| CCI20_MATCHED | 195.00 | 195 | 59.49 | 0.50 | 57.44 | 0.54 | 0.89 | 6.10 | 6.01 |
| CCI6D_MATCHED | 175.00 | 177 | 57.63 | 0.44 | 55.93 | 0.11 | 0.61 | 5.90 | 6.24 |
| CCI20_DELAY1_MATCHED | 195.00 | 195 | 56.41 | 0.10 | 53.85 | -0.04 | 0.62 | 5.76 | 6.43 |
| MIDPOINT_0.80 | 0.80 | 166 | 53.01 | -0.60 | 50.60 | -0.83 | 0.03 | 5.56 | 7.29 |

## 4h, 30D, reentry

| Indicator | Threshold | Signals | 24h win % | 24h net % | 48h win % | 48h net % | Median 48h % | 48h MFE % | 48h MAE % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CVD_0.80 | 0.80 | 168 | 57.14 | -0.04 | 54.17 | -0.01 | 0.47 | 5.77 | 6.41 |
| CVD_0.98 | 0.98 | 114 | 55.26 | 0.06 | 54.39 | 0.11 | 0.61 | 6.01 | 6.41 |
| CCI20_100 | 100.00 | 320 | 58.12 | 0.48 | 49.69 | 0.18 | -0.02 | 6.04 | 5.52 |
| CCI20_200 | 200.00 | 191 | 55.50 | 0.13 | 50.79 | 0.01 | 0.04 | 5.75 | 5.97 |
| CCI20_MATCHED | 200.00 | 191 | 55.50 | 0.13 | 50.79 | 0.01 | 0.04 | 5.75 | 5.97 |
| CCI6D_MATCHED | 175.00 | 184 | 53.26 | 0.09 | 46.20 | -0.36 | -0.27 | 5.65 | 6.00 |
| CCI20_DELAY1_MATCHED | 200.00 | 191 | 54.97 | 0.02 | 51.83 | -0.13 | 0.21 | 5.85 | 6.00 |
| MIDPOINT_0.80 | 0.80 | 166 | 48.80 | -0.64 | 50.60 | -0.46 | 0.35 | 5.67 | 7.04 |

## 4h, 90D, cross_out

| Indicator | Threshold | Signals | 24h win % | 24h net % | 48h win % | 48h net % | Median 48h % | 48h MFE % | 48h MAE % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CVD_0.80 | 0.80 | 107 | 57.94 | 0.03 | 57.01 | -0.54 | 0.82 | 5.98 | 7.39 |
| CVD_0.98 | 0.98 | 64 | 51.56 | -0.14 | 54.69 | -0.99 | 0.68 | 6.45 | 9.04 |
| CCI20_100 | 100.00 | 323 | 58.51 | 0.37 | 57.28 | 1.00 | 0.78 | 6.51 | 5.70 |
| CCI20_200 | 200.00 | 189 | 60.32 | 0.55 | 57.14 | 0.41 | 0.51 | 6.08 | 6.01 |
| CCI20_MATCHED | 225.00 | 136 | 58.82 | 0.65 | 53.68 | 0.27 | 0.28 | 5.91 | 6.09 |
| CCI6D_MATCHED | 205.00 | 136 | 61.03 | 0.26 | 55.88 | -0.43 | 0.56 | 5.95 | 6.65 |
| CCI20_DELAY1_MATCHED | 225.00 | 136 | 61.03 | 0.72 | 55.88 | 0.46 | 0.95 | 5.90 | 6.12 |
| MIDPOINT_0.80 | 0.80 | 107 | 52.34 | -0.19 | 51.40 | -1.64 | 0.01 | 5.41 | 8.26 |

## 4h, 90D, reentry

| Indicator | Threshold | Signals | 24h win % | 24h net % | 48h win % | 48h net % | Median 48h % | 48h MFE % | 48h MAE % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CVD_0.80 | 0.80 | 112 | 48.21 | -0.53 | 54.46 | -0.51 | 0.64 | 5.73 | 7.32 |
| CVD_0.98 | 0.98 | 65 | 56.92 | -0.29 | 53.85 | -0.72 | 0.70 | 6.43 | 8.37 |
| CCI20_100 | 100.00 | 320 | 58.12 | 0.48 | 49.69 | 0.18 | -0.02 | 6.04 | 5.52 |
| CCI20_200 | 200.00 | 191 | 55.50 | 0.13 | 50.79 | 0.01 | 0.04 | 5.75 | 5.97 |
| CCI20_MATCHED | 225.00 | 136 | 58.09 | 0.51 | 51.47 | 0.35 | 0.15 | 5.75 | 5.82 |
| CCI6D_MATCHED | 205.00 | 138 | 57.25 | 0.20 | 47.10 | -0.46 | -0.26 | 5.50 | 6.12 |
| CCI20_DELAY1_MATCHED | 225.00 | 136 | 57.35 | 0.42 | 51.47 | 0.25 | 0.20 | 5.95 | 5.74 |
| MIDPOINT_0.80 | 0.80 | 106 | 41.51 | -1.22 | 44.34 | -2.18 | -0.48 | 4.93 | 8.20 |

## Uncertainty: paired calendar-week block bootstrap

Differences are percentage points; 2,000 fixed-seed resamples of calendar weeks preserve within-week cross-market clustering. There are few holdout weeks; these intervals are approximate and do not adjust for multiple comparisons.

- cross_out, CVD_0.80 minus CCI20_MATCHED: 48h mean net difference 95% interval [-2.7171836525072326, 0.46517370277859216]; win-rate difference interval [-17.5099913855192, 0.28502420988770893] (8 week clusters).
- cross_out, CVD_0.80 minus MIDPOINT_0.80: 48h mean net difference 95% interval [-1.2428239604459916, 0.4666567055926152]; win-rate difference interval [-6.584206716394419, 4.395538240580684] (8 week clusters).
- reentry, CVD_0.80 minus CCI20_MATCHED: 48h mean net difference 95% interval [-1.7705432897836253, 0.3780774630442436]; win-rate difference interval [-11.164021164021165, 4.172917291729171] (8 week clusters).
- reentry, CVD_0.80 minus MIDPOINT_0.80: 48h mean net difference 95% interval [-1.3513696217510651, 0.27219293411841394]; win-rate difference interval [-6.401778459871807, 4.420650435400745] (8 week clusters).

## Data coverage

| Timeframe | Markets | Minimum holdout composite-delta coverage % |
|---|---:|---:|
| 1h | 49 | 73.06 |
| 2h | 16 | 100.00 |
| 4h | 26 | 72.99 |

Universe: AAVE, ADA, AERO, ALT, APT, ARB, ASTER, AVAX, BNB, BTC, CRV, DOGE, ENA, ETH, FARTCOIN, FET, GRASS, HYPE, INJ, KAS, LINK, LIT, LTC, MON, NEAR, ONDO, OP, PAXG, POPCAT, PUMP, PURR, RENDER, RUNE, SEI, SOL, STRK, SUI, TAO, TIA, UNI, VVV, WIF, WLD, XMR, XPL, XRP, ZEC, ZRO, kPEPE.

## Artifacts and reproduction

Raw events, summaries, source coverage, parity fixture and JSON results: `/private/tmp/pez-cvd-cci-20261024`.

```sh
python3 scripts/cvd_validation/compare_cci.py \
  --snapshot /private/tmp/pez-cvd-cci-20261024/candle-snapshot.json.gz \
  --output /private/tmp/pez-cvd-cci-20261024
```

CVD source: `web/src/chart/cvd-oscillator.js`, `web/src/chart/cvd.js`, `internal/infrastructure/candlecache/cvd.go`. CCI formula: https://www.tradingview.com/support/solutions/43000502001-commodity-channel-index-cci/.

These results evaluate threshold-based mean-reversion rules on repaired historical candles. They do not establish live profitability, global superiority, or the quality of discretionary visual readings.

## Interpretation of this run

On the primary 1h/30D outward-crossing test, CVD had 380 signals, 48.42% net winners and -0.586% mean 48h net return. Frequency-matched CCI had 438 signals, 57.08% net winners and +0.573% mean 48h net return. Frequency matching used only development-period event counts.

The primary calendar-week bootstrap intervals include zero: this short sample does not establish a persistent performance difference. Results should not be read as calibrated live probabilities. The CVD adjustment does not improve the midpoint control consistently across settings.

## Side and coverage diagnostics: 1h / 30D

| Policy | Indicator | Subset | Signals | 48h win % | Mean 48h net % |
|---|---|---|---:|---:|---:|
| cross_out | CVD_0.80 | long | 154 | 55.84 | 1.47 |
| cross_out | CVD_0.80 | short | 226 | 43.36 | -1.99 |
| cross_out | CVD_0.80 | complete_holdout_composite | 267 | 47.57 | -0.54 |
| cross_out | CVD_0.80 | BTC_ETH_SOL_HYPE | 29 | 48.28 | -0.16 |
| cross_out | CCI20_MATCHED | long | 171 | 57.89 | 1.80 |
| cross_out | CCI20_MATCHED | short | 267 | 56.55 | -0.22 |
| cross_out | CCI20_MATCHED | complete_holdout_composite | 318 | 57.23 | 0.70 |
| cross_out | CCI20_MATCHED | BTC_ETH_SOL_HYPE | 39 | 61.54 | 0.23 |
| cross_out | MIDPOINT_0.80 | long | 174 | 57.47 | 1.63 |
| cross_out | MIDPOINT_0.80 | short | 209 | 44.02 | -1.53 |
| cross_out | MIDPOINT_0.80 | complete_holdout_composite | 271 | 49.08 | -0.09 |
| cross_out | MIDPOINT_0.80 | BTC_ETH_SOL_HYPE | 31 | 54.84 | 0.42 |
| reentry | CVD_0.80 | long | 155 | 57.42 | 1.27 |
| reentry | CVD_0.80 | short | 223 | 49.33 | -1.59 |
| reentry | CVD_0.80 | complete_holdout_composite | 265 | 52.08 | -0.51 |
| reentry | CVD_0.80 | BTC_ETH_SOL_HYPE | 28 | 50.00 | -0.55 |
| reentry | CCI20_MATCHED | long | 168 | 56.55 | 1.67 |
| reentry | CCI20_MATCHED | short | 267 | 56.55 | -0.37 |
| reentry | CCI20_MATCHED | complete_holdout_composite | 315 | 55.56 | 0.43 |
| reentry | CCI20_MATCHED | BTC_ETH_SOL_HYPE | 39 | 61.54 | 0.11 |
| reentry | MIDPOINT_0.80 | long | 175 | 58.86 | 1.56 |
| reentry | MIDPOINT_0.80 | short | 210 | 50.00 | -1.09 |
| reentry | MIDPOINT_0.80 | complete_holdout_composite | 275 | 54.55 | 0.16 |
| reentry | MIDPOINT_0.80 | BTC_ETH_SOL_HYPE | 31 | 64.52 | 0.63 |

Independently verified all 22,228 event timestamps, holdout bounds and 72-hour nonoverlap across 2,910 indicator/market groups.
