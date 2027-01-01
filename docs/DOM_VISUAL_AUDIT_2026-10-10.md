# DOM visual audit — October 10, 2026

Implementation and final validation: [visual DOM release](DOM_VISUAL_IMPLEMENTATION_2026-10-10.md). The recommendations below retain their original audit/research context.
Recommendation: make relative depth and taker-flow bars the primary display,
retain the price spine, and move exact size/notional values into inspectable
detail. Keep resting liquidity, recent aggression, and session history visibly
distinct. A bid-heavy book should read as bid support, rather than automatically
becoming a buyer-control claim.

## Scope and evidence

Read the root README, documentation index, current project status, relevant
architecture contracts, and October 4 realtime/cumulative DOM verification
records. Inspected current HTML, CSS, ladder rendering, header rendering, book
merging, trade-flow metadata, session activity and existing regression tests.
This is a source and documentation audit; it does not include a fresh browser
screenshot or live usability measurement. No application code or build changed.

Focused verification passed: **4 files / 66 tests**, covering DOM rendering,
flow headers, per-price session activity and book merging.

## Findings

| Priority | Current behavior | Suggested change |
| --- | --- | --- |
| High | Actual desktop book width is 175px, shrinking to 170/165px at narrower breakpoints. Renderer comments still describe 240px. Prices and side values are mostly 8px in 12px rows. | Remove default side numerals, give bars more contrast, and keep prices readable. Assess the result at the actual supported widths. |
| High | ALL/WHALE allocate separate columns to two dollar totals and a small central meter. Proportions are already computed, but visible totals take priority. | Use one broad split meter per row, with a midpoint and one direction label such as `BUY LEAN`. Keep dollar totals on inspection; optionally show one percentage. |
| High | Left bars show cumulative resting size; right bars show retained session traded volume. Their similar geometry has no permanent column legend. | Add compact `DEPTH / PRICE / SESSION` labels. Use quieter styling for session history so it cannot dominate the current-pressure readout. |
| High | ALL is the latest 500 valid prints; WHALE is an independent latest-500 qualifying-print sample. Their durations differ. Oldest/newest timestamps are cached but omitted from the rendered header detail. | Expose each sample's elapsed span and latest-print age. Do not treat agreement between the two as independent confirmation or claim they describe the same interval. |
| High | Book-source ages appear only in the ladder tooltip. Missing/expired depth and genuinely empty levels can both produce blank rows. | Give current status a small visible cue; mute unavailable regions and show partial-depth coverage. Connection health and time since the latest trade should remain separate. |
| Medium | Depth widths share one visible maximum across both sides; that maximum can change with updates, zoom or recentering. | Preserve the shared bid/ask scale. Consider a brief held/slow-release maximum for visual stability, while updating raw data immediately. Do not normalize each side separately. |
| Medium | Session volume uses a high-water maximum. Sticky whale footprints represent the largest historical print at a price, with a separate recent halo. | Preserve the established session semantics. Make old footprints quiet and recent activity more prominent; include age in inspection detail. If offered, a recent-volume mode should be explicitly labeled. |
| Medium | The zero-print warmup gate belongs to ALL. Once ALL has prints, an empty WHALE sample renders `$0` on each side. | In a visual redesign, show empty WHALE as `NO SAMPLE`, rather than balanced activity. Keep thin samples visibly provisional. |

Source anchors:

- [Panel/header structure](../web/index.html#L558)
- [Panel width](../web/styles.css#L159), [header layout](../web/styles.css#L4250)
- [Cumulative depth bucketing](../web/src/render/dom-ladder.js#L412)
- [Row geometry](../web/src/render/dom-ladder.js#L593)
- [Source-age tooltip](../web/src/render/dom-ladder.js#L683)
- [Shared depth scale and session high-water scale](../web/src/render/dom-ladder.js#L756)
- [Side values and relative bars](../web/src/render/dom-ladder.js#L798)
- [Flow meters and sample handling](../web/src/render/trades.js#L201)
- [Available sample timestamps](../web/src/state/market-trades.js#L134)
- [Book-source expiry during merging](../web/src/state/market-book.js#L37)
- [Session activity contract](../web/src/state/dom-ladder-state.js#L1)

## Meaning of relative amounts

The current ladder's left widths are **relative magnitude against one shared
maximum**, not a per-row bid/ask ratio. Above and below the spread, most rows
contain only one resting side. A per-row ratio there would usually say 100%
ask or 100% bid and erase the useful size differences.

For a separate book-balance meter, calculate `B / (B + A)` from raw, unique
levels inside an equal price-distance band on each side of mid. Express the
band in basis points, expose its width, and require supplied depth to cover
both sides. If coverage is insufficient, shorten the band equally or show
partial/unavailable status. Do not calculate the summary from the visible
viewport or sum cumulative row values: that would change with scrolling and
count the same underlying liquidity repeatedly. A nearer-price weighting is
an optional later refinement, not necessary for the first visual pass.

For the existing ALL/WHALE meters, `buy notional / total notional` already
provides the useful split. A ratio conveys direction but loses activity scale:
90% of a tiny sample should not look equally authoritative as 90% of sustained
activity. Preserve total amount, sample count, duration and freshness in
inspection detail, with a quiet visible thin-sample state.

## Suggested default appearance

1. Broad `FLOW` and `WHALE` split bars at the top, with a 50% reference and
   concise `BUY LEAN`, `BALANCED`, `SELL LEAN`, or `NO SAMPLE` labels.
2. Optional compact `BOOK` balance row once the equal-band calculation and
   depth-coverage status exist. Label its direction `BID HEAVY` / `ASK HEAVY`.
3. An unchanged fixed price spine, clearer depth bars on the left, subdued
   session-volume bars on the right, and no default side quantities.
4. Stronger best-bid/best-ask cues when grouping can distinguish them; explain
   both sides on inspection when grouping places them in the same displayed
   row. Preserve click-to-ticket, drag-to-group, AUTO reset and pooled rendering.
5. Exact quantities, buy/sell totals, sample span, source ages and whale-print
   age available through hover and keyboard/touch inspection.

Avoid stacking many new indicators. The first pass can improve the existing
two header meters and ladder without adding a composite control score.

## Interpreting control

Use the term `pressure` for a flow split alone. Reserve a stronger control
description for evidence that includes price response over a matching window:

| Observed combination | Suggested description |
| --- | --- |
| Buy aggression with upward price response | Buyers advancing |
| Sell aggression with downward price response | Sellers advancing |
| Buy aggression with little upward response | Buy pressure; possible sell absorption |
| Sell aggression with little downward response | Sell pressure; possible buy absorption |
| Conflicting evidence, insufficient coverage or thin samples | Mixed / insufficient data |

These are proposed descriptive states, not a calibrated signal. A flat price
alone is insufficient to establish absorption; persistence and replenishment
would strengthen that hypothesis. Existing ALL and WHALE windows overlap and
should not be counted as independent evidence. Historical session bars and
sticky largest-print markers should not determine a current-control label.

The distinction is consistent with research relating short-term price response
to order-flow imbalance across limit orders, trades and cancellations, rather
than trade volume alone. That study used US equities and does not validate a
Hyperliquid control score:
[Cont, Kukanov and Stoikov, The Price Impact of Order Book Events](https://arxiv.org/abs/1011.6402).

Hyperliquid documents separate trades, BBO and L2 snapshot streams, including
five-level fast and twenty-level slow books. A snapshot-size change cannot by
itself identify a specific cancellation or execution:
[Hyperliquid WebSocket subscriptions](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/websocket/subscriptions).

## Recommended sequence

First implement the visual hierarchy: hidden default quantities, wider existing
flow meters, clear column labels, visible sample/freshness cues, quieter history.
Then add an equal-band book-balance meter if it earns its space. Develop a
price-response/control description only after defining a common time window and
testing its descriptive accuracy. Any numeric thresholds, smoothing and label
hold times would need verification across BTC, a lower-priced market and HIP-3.
