# Scanner simulation validation — October 8, 2026

Scoring implementation passed expanded simulation checks. Historical evaluation
had real correctness defects that are now repaired. Predictive optimization of
the live eleven-factor scanner remains incomplete: the saved data does not
contain historical observations of all its inputs, and larger intensity scores
did not consistently correspond to better returns in this reduced experiment.
Live weights, thresholds, classifier revision and frontend assets were unchanged
during this research-only phase. The subsequent [live ranking optimization](SCANNER_RANKING_OPTIMIZATION_2026-10-08.md)
changed ordering, diagnostic revision and release assets while preserving factor weights.

## Changes

- Guard insufficient history: 397 complete 2h candles are the minimum for a
  decision after the 360-bar warm-up and its complete 72h outcome. The old loop
  crashed on exactly 360 candles.
- Use exactly 360, 84 and 12 bars for 30-day VWAP, 7-day VWAP and daily volume.
  The old inclusive slices used 361, 85 and 13 bars.
- Use HLC3 candle-proxy VWAP, consistent with the live candle calculation;
  close × volume remains a separate approximation of daily notional volume.
- Timestamp a decision when its candle closes, instead of at candle open;
  exclude unfinished candles and unfinished outcomes using the input as-of time.
- Share a chronological cutoff across markets. Purge development events whose
  72h outcomes reach that cutoff, including exact-boundary cases. Earlier scoring
  features remain unchanged when future prices are modified.
- Apply an exact 12h sampling interval; the old counter skipped six further
  bars and actually allowed the next event after 14h.
- Reject missing, duplicate, out-of-order, gapped, nonfinite or invalid OHLCV
  histories. Missing bars are not fabricated. Zero volume remains valid.
- Include the entry price as the zero reference for MFE/MAE. Favorable excursion
  cannot be negative; adverse excursion cannot be positive. Report unbounded
  ratios as `∞` and undefined ratios as `—`, replacing the arbitrary `999`.
- Calculate rolling sums using prefix arrays rather than summing every lookback
  on every evaluation. Remove unused research imports.
- Add a read-only saved-snapshot CLI path and report actual input dates instead
  of claiming every dataset covers 180 days. Reports can be placed outside the
  codebase, with no downloads or new research cache.

Hyperliquid's [candle API example](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint#candle-snapshot)
shows separate `t` and `T` fields. The simulator follows the repository's interval
convention: `t` is open time, inclusive `T = t + interval - 1`, and the closed bar
is available at `T + 1`.

## Verification

| Check | Result |
|---|---|
| Python scanner/backtest suite | 84 tests passed; previously 66 |
| Seeded full-classifier parity | 2,000 scenarios passed against production JavaScript |
| Seeded factor-weight boundaries | 3,000 scenarios passed against production JavaScript |
| Additional invariants | 250 price-unit rescalings and 100 repeatability/input-mutation cases passed |
| Full-loop regression scenarios | 14 tests, including malformed histories, snapshot formats, purging and causal inputs |
| Frontend scanner regression | 203 tests passed across five files |
| Operator readiness | `/readyz` ready; Bybit 280/280 requested topics, zero rejected |

The seeded simulations use seed `20261008` and cover combinations of missing
inputs, price/range states, volume/OI, funding, CVD, weekly divergence, flow,
liquidations, profile levels, news and Jev. They assert score/decision parity and
bounded scores. These checks establish consistency and selected invariants,
not forecast accuracy. The new tests invoke the actual JavaScript module through
Node; no browser installation is required for them.

During this research-only phase, the production scanner's SHA-256 remained
`daa2a13c84f707b0ee91c04e29d9f8170d0ade313997d43fe0c6366a537b1d14`.
That phase did not require a release rebuild and did not restart the operator
server or submit orders. The later ranking update rebuilt the release and passed
an isolated live smoke; its separate report records the current assets.

## Research-loop speed

Five serial runs on 5,000 synthetic bars with the classifier replaced by a
constant `WATCH` isolate the historical loop. Median full-loop time changed
from 443.0 ms to 41.8 ms (10.6× faster).
This measures the simulator's rolling-window work; it is not a dashboard or
production scoring latency measurement.

## Saved-history experiment

Seven available 2h series were streamed directly from the active saved snapshot:
AVAX, SOL, BTC, AERO, SUI, NEAR and ENA. SEI, OP and JUP were absent from the
requested snapshot cohort. This is an availability-selected sample, not a
representative universe. The snapshot was only read; no exchange candles were
downloaded or added to the project.

The repaired loop produced 1,611 tracked directional events, of which
757 scored at least 60 and 173 were score-qualified holdout events.
Eight archetypes are tracked, but some have no or very few observations.
These are score-qualified events, not proof that each market met the live
historical OI/volume eligibility rules.

Funding is fixed at 0.005, OI is estimated from candle notional volume, and
range extremes are cumulative observations of the available history rather than
verified lifetime extremes. VWAP uses 2h candle proxies, whereas the live
scanner derives its source indicators from 4h history. Historical order flow,
whale prints, liquidations, CVD, profiles from live sources, news, Jev and actual
funding/OI are not replayed. Entries assume the candle-close price, with fixed
10 bps round-trip costs and no measured fills, funding payments or slippage.
Overlapping outcomes and correlated markets are not independent observations.

## Score Calibration Diagnostics

These diagnostics include only the eight tracked directional archetypes, sampled at most once per 12 hours per market. Forward returns overlap across time and markets, so observations are not independent. Score bands and thresholds are descriptive only; none is selected or applied automatically. Compare development and holdout separately, and treat small samples as inconclusive.

| Score band | Development N | Dev win rate 48h | Dev mean 48h | Holdout N | Holdout win rate 48h | Holdout mean 48h |
|:---:|---:|---:|---:|---:|---:|---:|
| 0-59 | 694 | 48.3% | +0.02% | 160 | 55.6% | +3.19% |
| 60-69 | 183 | 42.6% | -0.72% | 40 | 62.5% | +6.91% |
| 70-79 | 311 | 46.0% | -0.25% | 66 | 51.5% | +1.27% |
| 80-89 | 86 | 45.3% | +0.16% | 58 | 50.0% | +0.32% |
| 90-100 | 4 | 25.0% | -0.73% | 9 | 44.4% | -3.31% |

### Candidate Score Cutoffs (48h)

| Minimum score | Development N | Dev win rate | Dev mean return | Holdout N | Holdout win rate | Holdout mean return |
|---:|---:|---:|---:|---:|---:|---:|
| 60 | 584 | 44.7% | -0.34% | 173 | 53.2% | +2.02% |
| 65 | 522 | 44.6% | -0.29% | 155 | 51.6% | +1.37% |
| 70 | 401 | 45.6% | -0.17% | 133 | 50.4% | +0.55% |
| 75 | 220 | 45.9% | -0.06% | 103 | 47.6% | -0.52% |
| 80 | 90 | 44.4% | +0.12% | 67 | 49.3% | -0.16% |
| 85 | 28 | 50.0% | +0.33% | 31 | 48.4% | -0.82% |
| 90 | 4 | 25.0% | -0.73% | 9 | 44.4% | -3.31% |


The higher-score bands do not show a consistent increase in outcome quality.
For example, holdout score 60–69 has a 62.5% net-positive rate at 48h (40 events),
while 90–100 has 44.4% (nine events). The nine-event group is too small for a
reliable inference. No threshold or weight was selected from these tables.

Shared holdout cutoff: `2026-07-10T22:48:00+00:00`.
Input as-of cutoff: `2026-10-08T07:41:53.073000+00:00`.

| Market | Closed bars | First open (UTC) | Last close (UTC) |
|---|---:|---|---|
| AVAX | 5057 | 2025-07-31T06:00:00+00:00 | 2026-09-25T16:00:00+00:00 |
| SOL | 5516 | 2025-06-27T12:00:00+00:00 | 2026-09-30T04:00:00+00:00 |
| BTC | 5612 | 2025-06-27T12:00:00+00:00 | 2026-10-08T04:00:00+00:00 |
| AERO | 4917 | 2025-08-20T00:00:00+00:00 | 2026-10-03T18:00:00+00:00 |
| SUI | 5478 | 2025-06-27T12:00:00+00:00 | 2026-09-27T00:00:00+00:00 |
| NEAR | 5612 | 2025-06-27T12:00:00+00:00 | 2026-10-08T04:00:00+00:00 |
| ENA | 5556 | 2025-06-27T16:00:00+00:00 | 2026-10-03T16:00:00+00:00 |


## What remains before predictive score optimization

1. Define the outcome independently of intensity: a specific direction,
   horizon, execution assumption and cost-adjusted target. Keep an intensity
   label separate from any proposed probability or entry-confidence estimate.
2. Obtain historical, timestamped inputs for the full live model, including
   source availability/freshness and the then-eligible market universe. Synthetic
   feed scenarios cannot establish outcome accuracy. Observation journaling
   remains retired; no new background capture was enabled.
3. Evaluate fixed candidates in several chronological windows and market/regime
   groups, with purged labels, cost sensitivity and uncertainty that accounts
   for overlapping observations. Compare against simple baselines and measure
   changes to individual factors. Keep a final period untouched by tuning.
4. Apply a weight or threshold change only after repeatable out-of-sample
   improvement. The current results provide no basis to claim maximum accuracy,
   a calibrated probability or reliable profitability.

## Repeat without increasing the project cache

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover \
  -s scripts/scanner_validation -p 'test_*.py'
python3 scripts/scanner_validation/backtest_scanner.py \
  --snapshot data/candle-snapshot.json.gz \
  --report /private/tmp/pez-scanner-history.md
```

The report changes if saved history changes. The old checked-in
`scripts/scanner_validation/BACKTEST_REPORT.md` remains a historical record of
the earlier simulator; use this dated report for the repaired method. Only small
maintained test sources and Markdown evidence are retained in the project.
Generated Vitest cache and temporary staging/benchmark artifacts were removed
after verification; dependencies and active dashboard data are preserved.
