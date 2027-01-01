# RVWAP lower-timeframe continuation — October 10, 2026

## Behavior and ownership

The latest closed 4h RVWAP centerline and enabled band boundaries now extend
horizontally to the right price scale on timeframes below 4h. Dashed strokes
distinguish held confirmed levels from calculated historical points. Existing
palette colors and preset line widths are preserved. The 365D TWAP continues
as a centerline only. No additional continuation fill or settings are added.

The source calculation, closed-candle policy, lookbacks, Kalman/band math,
historical timestamps and display-axis clipping are unchanged. At 15:55 UTC,
the value of the completed 08:00–12:00 source candle remains plotted at 08:00;
the ray makes it visible next to the 15:55 native candle.

`web/src/chart/vwap-bands.js` retains the last calculated source row separately
from clipped series data. The existing candle-attached primitive draws partial
price lines and provides visible-ray autoscale information and center labels.
It handles a viewport entirely beyond the RVWAP endpoint, including a loaded
display containing no source timestamp. Historical windows before the source
endpoint do not inherit the latest ray or its autoscale range. Native center
labels remain on 4h/coarse charts; lower-timeframe historical labels use the
historical series value. Source warmup, empty axes, band toggles, coin changes
and teardown remain explicit.

Native chart redraws refresh geometry without recomputation, synthetic candles,
new LineSeries, future data points or new shared-axis indexes. Source updates
still follow the closed 4h incremental path, preserving append ordering.
The source service and backend are unchanged.

Reference patterns: TradingView's [Partial Price Line](https://tradingview.github.io/lightweight-charts/plugin-examples/plugins/partial-price-line/example/)
and [5.2.1 Trend Line source](https://github.com/tradingview/lightweight-charts/blob/v5.2.1/plugin-examples/src/plugins/trend-line/trend-line.ts).
The implementation uses the installed 5.2.1 public API; no new dependency is
required. The partial-price-line example alone lacks the autoscale and
offscreen-source coordinate handling needed by this application.

## Verification

- Full frontend: **1,752 tests across 187 files pass**.
- Focused VWAP/chart/closed-candle suite: **63 tests pass**. Coverage checks
  frozen values, no future series timestamps, offscreen rays/labels, source
  rollover outside the display clip, band-aware autoscale, historical hiding
  and labels, empty axes and teardown.
- Smoke harness: **12 tests pass**, and the expanded chart smoke passes its
  JavaScript syntax check. New live assertions cover 5m/1h rays, enabled bands
  inside the candle price scale, labels after tight 5m zoom, source timestamp
  preservation and disabling rays on 4h.
- `make release` with Go **1.26.9** passes; the final frontend is rebuilt and
  `codesign --verify --strict hyperliquid-server` passes. Current assets:
  `main-3SAEHACE.js`, `styles-PYMH7S5I.css`. All **88 gzip/Brotli variants** decode
  exactly to their raw assets. Server SHA-256:
  `e2e653869859ff0822091dee9a38ca59032ba24c307bc820b55a06c28af4c8d1`.
- **363 isolated live chart checks pass** on the rebuilt release against live
  Hyperliquid data. Harness, readiness, health and unchanged-artifact gates pass. The maintained
  smoke verifies 5m/1h confirmed rays, enabled band values within the candle
  scale, closed-source timestamps without future series points, offscreen
  center labels on tightly zoomed 5m, and disabling continuation on 4h.
  There are no runtime errors or unhandled rejections; projection worker jobs
  complete without errors or synchronous fallbacks.
- Browser inspection of the tightly zoomed 5m screenshot confirms all four
  dashed centerlines reach the right scale and keep their preset labels while
  their source endpoints are offscreen. Enabled band boundaries also continue;
  the historical fill does not extend into the held-value region.

Initial restricted attempts could not resolve Hyperliquid or bind the local
listener. The permission update resolved that block. The first permitted smoke
passed 362 checks but failed the new offscreen assertion because five wheel
events did not zoom tightly enough. The harness now zooms until it confirms the
source endpoint is offscreen; the final run passes all 363 checks. This correction
changes the smoke harness only; the release rendering is unchanged between runs.

Repeat the maintained isolated chart smoke:

```sh
PEZ_LIVE_REPORT_DIR=/private/tmp/pez-rvwap-live \
PEZ_RVWAP_SMOKE_SCREENSHOT_DIR=/private/tmp/pez-rvwap-live \
bash scripts/live_smoke.sh chart
```

The release changes frontend rendering only; backend source and execution/
transport contracts are unchanged, so Go/Python suites are not rerun here.

## Activation and cleanup

The operator runtime and saved data are left untouched. Start the normal launcher and
refresh the browser to activate the rebuilt release. Smoke runs use an isolated
runtime and browser profile without copied credentials. Disposable task reports
and test caches are removed after their results are recorded; saved data,
dependencies, source tests and raw release assets are retained.

Cleanup removed twelve task report/log/cache paths (989,827 bytes). All **565
retained release files**, including the signed server executable, kept their
pre-cleanup SHA-256 hashes. No operator server or saved-data path was removed.
