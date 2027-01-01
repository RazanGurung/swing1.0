# Performance follow-up — October 4, 2026

Later investigation: [UI smoke review](UI_SMOKE_INVESTIGATION_2026-10-04.md)
confirmed unnecessary DevTools interception of public reads and verified
auto-recovery after a ten-second cold-chart target miss. Test-harness and unit
fixture corrections leave production source and strict budgets unchanged.

The acceptance goal is reliable, reasonably responsive operation. The operator
explicitly accepted ballpark performance and asked to stop chasing the last
millisecond. The strict benchmark budgets remain unchanged and their failures
remain recorded; they are not being relabeled as passing.

## Confirmed issues repaired

- Layout scheduling emitted production User Timing marks unconditionally.
  Diagnostics are now opt-in and retain only the newest mark per event name.
  Observers still receive every sample. A real PerformanceObserver regression
  checks all 1,000 emitted samples with one retained mark.
- A canceled watchlist frame could clear the pending flag for a newer frame.
  The generation check now precedes that write, preserving coalescing.
- Repeated hexadecimal/alpha conversions consumed chart painting time. The
  conversion cache is bounded to 512 entries and preserves output. The recorded
  paired fixture measured medians of 115.65 ms before and 52.74 ms after, with
  exact parity across 88 additional inputs.
- Current-month occupancy repeatedly recalculated unchanged drawing geometry
  on quote-only repaints. One bounded display list now replays on the original
  canvas context. Data, color, dimensions, pixel ratio, price/time scales and
  shared logical-slot changes invalidate it; detach releases it. Browser pixel
  comparisons passed all 23 cases, including pan, zoom, logarithmic/inverted
  scales, retina resize, palette and live candles. The unchanged occupancy
  fixture took 98.7 ms for 100 direct draws versus 43.3 ms with geometry reuse.
  An intermediate bitmap was rejected after pixel comparison showed changed
  antialiased/translucent overlap. Candle-layer reuse was also rejected where
  its overhead outweighed the benefit; the existing candle painter is retained.
- Deferred closed-bar catch-up applied every overlay in one frame after a
  frame-sliced cold rebuild. Catch-up now uses the same shared frame queue,
  coalesces later closed bars, and retains the existing ownership checks.
- Coin navigation fetched settled funding history even when fresh metadata
  already provided current predicted funding. These unnecessary weighted reads
  produced the four captured `fundingHistory` timeouts during the diagnostic
  run. Navigation now uses metadata and requests history only when that funding
  field is unavailable or invalid. Explicit history/table reads remain intact.

## Findings that do not establish another application defect

The five-minute cold UI soak is not a steady dataset. In
`live-smoke-20261004T161554Z`, RVWAP cache rows expanded from **15,229 to 67,762**
and scanner readiness from **4/27 to 25/27**. Post-GC heap increased from
33.63 MB to 38.36 MB (14.06%). Nodes changed by two, listeners and documents
were unchanged, and retained performance marks stayed at nine. Earlier heap
sampling attributed substantial retention to parsed/normalized history rows.
This demonstrates startup cache filling, not proof that all heap growth is a
leak. A long steady-state leak claim has not been established or disproved.

That pre-final run also exceeded the strict interaction/task budgets and missed
the ten-second cold 1m readiness deadline. Its 144/144 static actions passed
with zero runtime exceptions. The final funding/catch-up changes came afterward;
the exhaustive five-minute UI benchmark was not repeated after the operator
accepted ballpark performance. No overall strict UI-performance pass is claimed.

The larger static import cycle remains maintenance work. Tests and live
switching did not reproduce an initialization failure that justifies another
structural refactor here. Sleep/wake socket resets in the supplied overnight log
were followed by reconnect/subscription restoration; those lines do not show a
server crash. Deeper orderbook cadence is still source-limited, as documented in
[realtime verification](REALTIME_ORDERBOOK_VERIFICATION_2026-10-04.md).

## Final checks

- Final frontend: **175 files / 1,624 tests passed**. The resume test now awaits
  outstanding reference refreshes before counting requests, including the
  conditional history fallback.
- Production frontend and signed backend rebuilt; backend source was unchanged.
  Backend signature verification passed. The complete 21-package Go race/vet
  checks from the earlier realtime repair remain applicable.
- Final live chart: **341 checks passed**, with no runtime/HTTP errors, on
  `main-YHVVPRJ5.js`. Evidence: `live-smoke-20261004T163250Z`.
- Final live orderbook: **16 checks passed** with the saved **38 public symbols**.
  BTC/NEAR receipt-to-DOM p95 was **19.4 / 20.4 ms**, maxima **21 / 24.6 ms**,
  with zero measured long tasks and zero runtime/HTTP errors. Fast near-depth
  median intervals were **546 / 548 ms**. Evidence: `live-smoke-20261004T163552Z`.
- Reachable release graph: **48 files / 470 import edges / 96 matching compressed
  variants** checked, including HTML; backend signature valid.
- Production `:5001` remains healthy, ready, and serves the rebuilt frontend.
  Reload an already-open tab to load that release.

Raw reports in `performance-results/`, including failed benchmarks, were removed
during the October 4 saved-data cleanup. The measured results and limitations
above remain historical summaries; future validation runs can recreate raw reports.
The [saved-data cleanup record](SAVED_DATA_CLEANUP_2026-10-04.md) documents the
approximately 13 MB removed from the project, unchanged release/data checks,
and explicit `make clean-generated-data` command.
The browser checks use an isolated runtime/profile without copied credentials;
they do not establish funded-order lifecycle acceptance.
