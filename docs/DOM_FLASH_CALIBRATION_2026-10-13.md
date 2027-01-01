# DOM market-order flash calibration

Implemented: BTC's full-brightness threshold stays at $100,000; every other supported market scales by its typical historical execution dollar value relative to BTC. This is a practical normalization of executed size; it does not guarantee equal burst percentiles, market impact, or flash frequency.

## Calculation

Use the completed hourly candles in a fixed seven-day range (up to 168 hours), excluding hours with no executions. Require at least 24 active hours and 1,000 executions before accepting a baseline. For each hour:

```
estimatedDollarVolume = baseVolume * (high + low + close) / 3
averageExecutionDollars = estimatedDollarVolume / executionCount
```

The price conversion estimates notional from OHLCV; actual trade-level dollar volume is preferable when available. The application's supported native and HIP-3 perpetual markets use dollar-denominated prices. A future non-USD spot extension must convert quote values before using this dollar calibration; this change does not add spot routing or FX conversion.

Define `typicalExecutionDollars` as the median of these hourly averages. This is the median of hourly MEANS, not the median individual trade size. It reduces the influence of individual unusually busy hours while retaining the contribution of large executions within each hour.

```
fullBrightnessDollars[coin] = max(
  1000,
  100000 * typicalExecutionDollars[coin] / typicalExecutionDollars[BTC]
)
intensity = min(1, max(0.08, sqrt(flashDollars / fullBrightnessDollars[coin])))
alpha = (1 - ageMs / 1200) * (0.18 + 0.20 * intensity)
```

BTC always stays at $100,000. The $1,000 floor is a display policy to keep tiny executions from reaching full brightness on extremely quiet markets, not an empirically validated cutoff. Load history lazily for the visible ticker and a shared BTC reference through the existing backend candle cache. Deduplicate pending reads, use the background request lane, and refresh on the first visible connected render after an hour boundary. No exchange-wide polling or new trade subscriptions are added. Cache at most 128 completed navigation entries. Exchange-qualified keys distinguish native and builder books. Missing or insufficient history falls back to $100,000. Failed requests retain previous baselines and retry after 60 seconds; baselines older than 24 hours fall back to $100,000. Inactive or hidden views do not initiate reads.

## Evidence

Public metadata was read for all perpetual DEXs returned by `perpDexs` (338 active perpetual markets in this snapshot), plus spot metadata. Historical hourly candles were sampled for 14 representative native and xyz perpetual markets; thresholds for every remaining ticker were not individually estimated.

The companion CSV records seven days of completed hourly candles for the sample. BTC's typical hourly mean execution was about $7,636, so the $100,000 anchor represents approximately 13.1 times this estimate. Scaling other markets by the same multiplier gives comparable execution size relative to their own history.

Daily volume alone combines execution size and execution frequency. A direct daily-volume ratio can push quiet-market thresholds too low; a square-root volume ratio is a heuristic without an execution-size justification. Execution count makes the historical estimate more directly relevant to a display of executed dollar size.

## Rolling flash and layout

`web/src/state/dom-ladder-state.js` retains only executions newer than `now - 1200ms` for the flash meter. Matching exchange timestamps are combined; delayed executions inside the window contribute size without rewinding the latest taker color. Older executions can still contribute to session history and whale identities, but never to a fresh flash.

The renderer recomputes flash buckets on fade repaints independently of memoized historical volume. Expired contributions are removed before price grouping, so a fresh execution cannot revive a stale neighboring price's flash meter. Session buy/sell totals and historical whale markers persist. Wider price grouping still aggregates more executions, so this is not a guarantee of equal burst rarity across grouping levels.

Both buy and sell historical whale markers occupy the right lane with the volume profile. Market-order flashes occupy the 15px lane to the left of price, between the live book and price digits. Colors, the brightness floor, maximum opacity and the 1.2-second fade retain their existing behavior.

## Implementation and verification

- `web/src/state/dom-flash.js`: historical estimator, confidence gates, BTC-relative thresholds, freshness fallback and brightness curve.
- `web/src/services/dom-flash-service.js`: lazy history loading, shared BTC reads, hourly refresh and failure backoff.
- `web/src/state/dom-ladder-state.js`: rolling flash contributions with persistent session history.
- `web/src/render/dom-ladder.js`: independent flash grouping and calibrated rendering in the left lane.
- Full frontend validation: **1,873 tests pass across 194 suites**. The focused calibration, loading, DOM state, ladder and durable profile subset passes **75 tests**. Tests cover continuous streams, expiry without another trade, delayed arrivals, grouped stale prices, history freshness, minimum sample sizes, deduplication, recovery and layout.
- Running the production estimator against the 14 saved real-market samples reproduces the reported thresholds, including BTC $100,000, ETH $84,278, HYPE $16,752 and xyz:SP500 $39,015.
- The running app's `/api/chart-candles` endpoint returned 168 BTC hourly candles with valid OHLCV and execution counts; the production estimator accepted the response.
- The live browser smoke harness now checks the left flash lane and verifies that the price background stays clear. Its syntax check and two chart-harness regression tests pass. A new live browser smoke run was not performed for this update.
- Production frontend build succeeds (`main-ZVMVPLWT.js`, `styles-CDL3EN2U.css`). `make prune-dist clean-caches` removes obsolete hashed assets and disposable caches while retaining current production assets and market history.

## Sources and scope

- Live reads: `https://api.hyperliquid.xyz/info`, request types `perpDexs`, `metaAndAssetCtxs`, `spotMetaAndAssetCtxs`, and `candleSnapshot`.
- API: https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint#candle-snapshot
- Official candle schema (volume and execution count): https://github.com/hyperliquid-dex/hyperliquid-python-sdk/blob/master/api/info/candle.yaml
- Raw samples and calculations: `/private/tmp/pez-flash-calibration/`.

The CSV records the research snapshot; runtime thresholds are recalculated from current history rather than hardcoded from that snapshot.
