# Visual DOM implementation — October 10, 2026

Implemented the [design audit](DOM_VISUAL_AUDIT_2026-10-10.md) and
[online research recommendations](DOM_DESIGN_RESEARCH_2026-10-10.md) as a compact
visual order-book display. Numerical side quantities are hidden by default;
prices, relative liquidity, recent aggression and price response take priority.

The later [durable profile implementation](DOM_PROFILE_IMPLEMENTATION_2026-10-10.md)
replaces this release’s browser-owned session volume and visible high-water scale.
The original visual release record below is retained for its verification evidence.
The latest [visual simplification](DOM_PROFILE_IMPLEMENTATION_2026-10-10.md#latest-visual-simplification)
removes expanded DOM hover/tap/focus details while retaining the visuals and options.

## Display

- BOOK, FLOW and WHALE have full-width split meters with a 50% reference.
  Dollar amounts, proportions, sample counts, source age and measured range
  remain available on hover, keyboard focus or touch inspection.
- BOOK compares raw bid/ask notional inside an equal distance from mid, up to
  ±10bp and shortened to the common supplied depth. It uses current fast/deep
  snapshots with a newer BBO overlay at the touch. Missing fresh two-sided depth
  shows NO DEPTH. The calculation is independent of ladder zoom and never sums
  cumulative displayed rows.
- FLOW and WHALE use the **same 30-second interval** of accepted, deduplicated
  public prints. The whale threshold follows the backend's published flow
  threshold, falling back to $100k. Existing scanner/watchlist latest-500 ALL and
  independent latest-500 WHALE samples and API payloads are unchanged.
- LEVEL depth is the default; CUMULATIVE remains selectable. Grouping still
  buckets bids down and asks up. The two sides share a linear scale; display
  maxima release over 2.5 seconds after a peak, rather than expanding abruptly.
- The traded-volume column defaults to **SESSION**, retaining traded history at
  its prices as before. Optional 10s, 30s and 60s RECENT views are available.
  Session totals and largest-print whale identities retain their established
  subscription lifecycle. History bars use the same 0.65 color opacity as fresh
  depth bars and the original high-water scale. Their lengths show accumulated
  relative volume, not recency. Recent volume cannot be reconstructed from session totals;
  it has its own bounded timestamped cache.
- Prices use 10px text, 11px at mid, and 16px rows. The spine adapts to label
  length while reserving separate mirrored whale lanes. Last trade underlines
  its price. Best bid/ask lines and ticks are omitted; quote identities remain
  available in inspection. Live depth stays in the left lane. The right column is persistent
  traded history by default. Whale markers retain their original filled center,
  five concentric-square stages, mirrored buy/sell positions, logarithmic
  opacity (0.35–1.00), sticky identity and existing halo behavior.
  Grey trade pulses remain time-limited.
- Clicking a side bar opens detail without editing the ticket. Price clicks
  still load the limit ticket. Arrow keys move row focus; Enter/Space loads the
  focused price; Escape closes detail. Existing drag grouping and double-click
  AUTO reset remain intact. Inspection updates stay attached to pooled rows.

## Coverage and descriptive states

`state/dom-pressure.js` stores at most 60 seconds and 12,000 prints per coin.
It receives normalized entries after the existing replay dedupe. Window expiry
uses trade timestamps, including out-of-order entries; no new print is needed
for an old print to expire. Quiet visible panels repaint on a bounded timer.

A new market-stream epoch clears recent observations. Upstream disconnects also
clear them; quote gaps longer than 3.5 seconds restart coverage and price history.
The cache is pruned with the subscribed coin set. Truncating dense activity
marks affected windows LIMITED until the missing prefix expires. Full fresh
coverage is required before a directional response description.

Labels use a 45–55% neutral band. Ordinary directional changes must persist
600ms; warming, empty, thin and unavailable states apply immediately. FLOW needs
at least five prints and WHALE needs three to leave THIN SAMPLE.

The response line compares 30s aggression with the mid-price change over a
matching observed interval. It requires a price baseline and uses movement
outside ±max(0.5bp, one nominal tick) to describe ADVANCING or OPPOSED; movement
inside that band is STALLED. Balanced activity is MIXED. Incomplete coverage
shows WARMING, unavailable transport shows OFFLINE, and an empty covered sample
shows NO RECENT TRADES. These are descriptive display heuristics, not calibrated
predictions, independent whale confirmation or proven absorption.

Unknown/expired depth is muted, with last-known status on inspection; unavailable
levels are not assumed to contain zero liquidity.

## Verification

- Full frontend: **184 files / 1,733 tests passed**. The final left-book,
  persistent-history and preserved-marker revision additionally passed
  **6 files / 117 focused tests**.
  The final equal-intensity history bars and removed quote marks passed all
  **42 DOM tests**.
- Complete Go race suite: **all 21 tested packages passed**, including tests
  using local TCP listeners. Go 1.26.9 was invoked directly with vendored deps.
- Go vet passed. The focused browser-harness self-tests passed all 12 cases.
- `make release` rebuilt the server and frontend. After the final session/quote
  adjustment, the frontend was rebuilt again. `codesign --verify --strict`
  passed for the server.
- Reachable production graph: **42 JS/CSS assets / 382 import edges** and
  **86 matching Brotli/gzip variants**, including HTML. No missing import target.
- Entry: `/dist/main-HODGYJTV.js`; stylesheet: `/dist/styles-ZC5YFYPR.css`.
- Server SHA-256:
  `1b73297853db145777997c534a529648c02a4c283c8122258d4f7d3c0d5206c1`.

The earlier full frontend attempt exposed shared-fixture mutation in an older
memoization test. Book fixtures now copy their levels; the final full run passed.
This was a test-isolation correction, not an application-depth defect.

## Live verification

The isolated `live` run passed readiness, health, **8 recovery checks**, **341
chart checks**, **25 scanner checks** and unchanged artifact hashes. Its book
phase ended early because the browser CDP socket closed; the aggregate run was
therefore recorded as failed, rather than counted as a complete pass.

After the final user-requested layout and color refinements, isolated scope
`book` passed all **26 DOM checks** plus harness, readiness, health and unchanged
artifact gates on the final `main-HODGYJTV.js` release. This is the affected-gate
rerun, not a claim that the entire live scope was repeated on the final hash.

| Market | Live book updates in 30s | Receive-to-DOM p95 | Fast-feed interval p95 |
| --- | ---: | ---: | ---: |
| BTC | 178 | 15.6 ms | 645.1 ms |
| NEAR | 185 | 15.7 ms | 689.5 ms |

The browser checked session defaults, hidden quantities, readable prices, wide
pressure meters, covered windows, equally bright history, absence of quote
lines, optional recent/cumulative controls, side inspection without ticket
changes, keyboard navigation/Escape and explicit price loading. No runtime
exceptions or failed HTTP responses occurred. The live screenshot was reviewed
for price alignment and the left-depth/right-history split. Whale appearance
and persistence were verified by regression tests; no NEAR whale marker was
present in the captured live frame.

The six-minute scanner run collected 34 samples and passed 25 checks. No
qualifying positive wallet transition was observed; the empty feed agreed with
source identities. The runtime copied only public candle history, with no
account keys or bot state. No funded action was exercised.

## Cleanup and activation

Removed the disposable task Go cache (about **747 MiB**), frontend Vitest cache,
generated validation directories and raw task reports after recording their
outcomes here. Production history, preferences, account settings, regression
fixtures, current release assets, offline dependencies and raw hashed assets
needed by already-open pages are retained. The runner removed its isolated
runtime and browser profile; the final release graph and compressed variants
were verified again after cleanup.

The rebuilt workspace measures approximately **295 MiB**, including the
**36.9 MiB** signed backend. Saved data, offline web dependencies and vendored
Go dependencies account for most of the remaining footprint.

The running port-5001 operator process is left alone. Restart the normal launcher
and refresh the browser to activate the rebuilt server/frontend together.

## October 12 header follow-up

Removed the BOOK meter above Flow at the user's request. The DOM ladder remains
its source for live resting depth; the header keeps Flow and Whale meters and
price-response status. The renderer now checks the Flow element, expiry repaint
uses that element, and unused book-balance computation/tests are removed.
The live smoke explicitly requires two header meters and no redundant BOOK row,
while retaining depth, taker flashes, profiles, Flow/Whale coverage and navigation
checks. Final release verification is recorded in the
[wiring audit](FRONTEND_ORIGIN_WIRING_AUDIT_2026-10-12.md).
