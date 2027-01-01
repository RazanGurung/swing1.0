# Chart stability repair — October 15, 2026

The chart now preserves exact indicator samples while retaining dense-candle
conflation. The 7D/30D curves in the supplied screenshots were consistent with
an upstream rendering defect: sparse VWAP points inherited the candle spacing's
aggregation and could move in time/price or end before their confirmed endpoint.

## Changes

- RVWAP centers/boundaries, manual AVWAP centers/boundaries, CVD histogram/outline/
  reset markers, oscillator histogram/outline, and week-path quantiles use
  `conflationThresholdFactor: 0` at series creation. Calculations, source times,
  colors, widths, price scales and intentional autoscale exclusions are retained.
- After a container resize, the adapter reapplies the time scale's existing
  conflation smoothing option. This refreshes 5.2.1's stale aggregation factor
  through the public API without `setData`, chart recreation, or range changes.
- Queued resize notifications from a removed chart cannot affect its replacement.
  A failed forced resize restores automatic sizing so recovery remains retryable.
- The release's existing hash/version-checked missing-bar patch is shared with
  the rendering regression through `web/lightweight-charts-build.mjs`. Its
  replacement logic and original input hash remain unchanged.
- A stale static test-inventory entry for the absent Market Radar button was
  removed. Its callable action remains available. The build-failure fixture now
  copies the shared patch module before checking compilation failure behavior.

`autoSize` and `lockVisibleTimeRangeOnResize` were already enabled. These options
preserve a responsive viewport but cannot prevent indicator conflation errors.

## Reproduction and regression

The original controlled reproduction used 20,000 five-minute candles and 417
four-hour indicator rows with fixed data. At 1400px, the inherited line ended
26.872px early and 6.972px from its correct vertical coordinate. Its 52 rendered
vertices differed from the 417 original samples. A per-series zero override
eliminated the error through 1400 → 800 → 500 → 1400 resizing and repeated zooms.
The stroke remained 2 CSS pixels in both cases.

The maintained browser fixture now uses the actual RVWAP factory and the same
minified, patched library as the release. It intercepts canvas paths, converts
using each canvas's actual bitmap/media ratios, and compares visible interior
anchors and the last point with the public time/price coordinate APIs. The
inherited-conflation control must still reproduce distortion, preventing a
regression from passing because no line was measured.

Across DPR 1, 1.25, 1.5, 2 and 3, checks cover:

- Resizing, repeated inward/outward zoom, fixed source data and CSS stroke width.
- Solid VWAP endpoint and dashed confirmed-level continuation alignment.
- Fractional logical range and manual price-range preservation.
- Candle aggregation after resize compared with a subsequent explicit refresh.
- Every RVWAP center/boundary retaining its exact-sample option.

The normal chart smoke runs this fixture before loading the rebuilt app.
`--stability` runs only the deterministic checks. The fixture lives in
`scripts/lib/chart-stability-fixture.mjs`; it is bundled in memory and creates
no additional production assets or retained browser profiles.

## Verification

- Deterministic browser rendering: **167 checks passed**.
- Frontend regression: **1,876 tests across 194 files passed**; the maintained
  harness tests also pass.
- Rebuilt-release live chart: **528 checks passed**, zero failures; harness,
  readiness, health and unchanged-artifact gates also passed.
- Live checks include actual wheel zoom, 1m through 1M switching, source invariance,
  AVWAP/RVWAP autoscale, 5m/1h continuation rays, native 4h lines, drawings in
  multiple panes, history expansion, responsive resizing and coin churn.
- Frontend release and signed Go executable rebuilt offline. All **84** current
  gzip/Brotli variants decode exactly to their raw assets.
- All **8 live recovery gates passed**; the final runner's unchanged-artifact
  check passed after pruning and server shutdown. Results and release/source
  hashes are recorded in the [durable evidence](CHART_STABILITY_EVIDENCE_2026-10-15.json).

## Cleanup

Explicit import-graph pruning removed **26 obsolete build files / 1,147,655
bytes**. The retained release has 42 reachable assets and 84 valid compression
variants. Disposable test/build caches and 20 temporary paths (866,767 bytes) were
removed; 701 source/support
fingerprints and all 58 saved-data paths survived cleanup unchanged/present.
The project remains approximately 277 MB, slightly smaller than the starting
snapshot. Refresh open browser tabs after old-asset pruning. The operator's
server on port 5001 was not restarted.

## Scope and limits

Stability preserves a market window during layout changes and preserves values
at a source time during deliberate zoom. Geometry compresses with the viewport;
new confirmed market data can legitimately update the indicators.

Zero's exact-sample behavior is verified against pinned 5.2.1; official docs
provide the series override but do not explicitly promise a disable sentinel.
The browser regression protects this assumption during upgrades. Native
min/max bar-spacing limits still apply at extreme dimensions. Synthetic DPR
checks do not establish physical cross-monitor/GPU behavior. The screenshot's
exact historical viewport was not replayed. No funded orders were submitted.

## References

- [Official horizontal scale options](https://tradingview.github.io/lightweight-charts/docs/api/interfaces/HorzScaleOptions)
- [Official series conflation override](https://tradingview.github.io/lightweight-charts/docs/api/interfaces/SeriesOptionsCommon#conflationthresholdfactor)
- [Official automatic sizing](https://tradingview.github.io/lightweight-charts/docs/api/interfaces/ChartOptionsBase#autosize)
- [Official pixel-perfect drawing](https://tradingview.github.io/lightweight-charts/docs/plugins/pixel-perfect-rendering)
- [Chart runtime contract](CHART.md)
