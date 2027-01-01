# DOM design research — October 10, 2026

Implementation and final validation: [visual DOM release](DOM_VISUAL_IMPLEMENTATION_2026-10-10.md). The recommendations below retain their original audit/research context.
Follow-up to [the source audit](DOM_VISUAL_AUDIT_2026-10-10.md).
Research uses first-party manuals for Bookmap, Sierra Chart, Jigsaw, ATAS,
Quantower and Trading Technologies. These establish design precedents, not
evidence that a particular display improves trading outcomes. Recommendations
below are design interpretations for PEZ's narrow panel. No application code
changed and no vendor platform was operated during this review.

## Relevant precedents

| Product | Documented behavior | Relevance to PEZ |
| --- | --- | --- |
| Bookmap | Columns support bars, numbers or both; single/split histograms; current-book relative bars; optional cumulative aggregation. | Numeric quantities are optional. Individual-level and cumulative depth answer different questions. [Column manual](https://bookmap.com/knowledgebase/docs/KB-SettingUpAndOperating-Columns) |
| Sierra Chart | DOM graph quantities can be hidden; large-volume levels can be selected. Its manual warns that large outlying quantities compress other bars. | A clean graphical view is established practice. Scaling needs attention once numbers are removed. [DOM graph](https://www.sierrachart.com/index.php?page=doc/TradeMenu.html#DrawDOMGraphOnChart) |
| TT MD Trader | Uses a static price axis, a spread center bar, and optional volume-at-price histograms with tooltip values and reset/restore controls. | Retain the stable price spine; offer graphical history and inspection. [First-party help](https://library-staging.tradingtechnologies.com/trade/basic-order-entry/md-trader/description-md-trader/market-data-in-md-trader/) |
| Jigsaw | Separate trade, depth and snapshot-change power meters. The default depth meter sums five levels. | Separate aggression from resting support and observed depth change. [Power meters](https://daytradr.jigsawtrading.com/dspower.html) |
| ATAS | Separate session/profile columns, current trades and rolling footprints over N seconds; best-quote highlighting and configurable grids. | Recent activity deserves distinct semantics from session history. [Columns](https://help.atas.net/en/support/solutions/articles/72000602469-smart-dom-window-columns), [DOM appearance](https://help.atas.net/en/support/solutions/articles/72000602463-dom-trader) |
| Quantower | Distinguishes liquidity changes, cumulative size and imbalance columns. | Size, change and imbalance should not share an ambiguous visual encoding. [DOM columns](https://help.quantower.com/quantower/trading-panels/dom-trader/dom-trader-columns) |

TT's production help URL could not be opened; the accessible first-party
staging manual is cited instead. No third-party trading claims were used.

## Recommended additions to the initial audit

### 1. Reveal liquidity concentrations at individual prices

The current cumulative bars are useful for total depth encountered moving
outward, but they carry previous liquidity forward. A large wall at one price
can therefore appear as a broad shelf extending through later rows.

Offer a `LEVEL / CUMULATIVE` depth mode. For the clean pressure view, prototype
LEVEL bars using raw size per grouped price bucket and one shared scale for both
sides. Keep cumulative mode available, and calculate the overall book balance
from raw levels regardless of presentation. An alternative preserving the
current cumulative default is a small notch indicating an unusually large
increment. Do not put two competing full histograms in the same column.

This follows Bookmap's documented distinction between current-book bars and
aggregate display, rather than assuming cumulative depth is the only useful
visual. [Bookmap columns](https://bookmap.com/knowledgebase/docs/KB-SettingUpAndOperating-Columns)

### 2. Make the header an immediate pressure read

Use broad graphical rows with consistent buyer-left/seller-right orientation
across header and ladder. A split bar with a fixed midpoint preserves the
existing proportions. Alternatively, prototype a signed bar that grows from
the center toward the dominant side, calculated as `(B - A) / (B + A)`.
The latter is a proposed PEZ design, not a claim that it is more readable.

Bookmap documents separate book and aggressive-volume imbalance indicators,
with configurable depth range and weighting. PEZ should expose its sampling
range and keep the header calculation independent of ladder viewport changes.
[Bookmap imbalance](https://bookmap.com/knowledgebase/docs/KB-Indicators-Imbalance)

For 50/50 proportions show a neutral state; for no data show an empty state.
Those must remain distinguishable. Use activity strength/sample adequacy as a
secondary cue, rather than making a tiny one-sided sample appear authoritative.

### 3. Offer RECENT alongside SESSION

Prototype an explicit `RECENT / SESSION` choice for the traded-volume column.
Recent could aggregate a selectable short interval; exact lengths such as
10/30/60 seconds are prototype candidates, not research-derived defaults.
Retain existing session history and historical whale footprints separately.

ATAS documents rolling footprints and current-trade clearing; Jigsaw documents
clearing current trades after leaving a price for a configured interval. These
are different models of recent activity, so PEZ should choose and label one
clearly. [ATAS columns](https://help.atas.net/en/support/solutions/articles/72000602469-smart-dom-window-columns),
[Jigsaw settings](https://daytradr.jigsawtrading.com/dsparam.html)

The existing 500-print sample is not a fixed time interval, and the per-price
session map cannot reconstruct a recent window by subtraction alone. This
feature requires retained timestamped trades or separate rolling buckets,
including explicit warmup, coverage and reconnect behavior.

### 4. Show where price just moved

Add a short, subdued trail along the price spine to make recent upward/downward
movement visible. Keep best bid, best ask and last trade distinct from mid.
Jigsaw's momentum-tail feature is a precedent for visualizing recent price
movement without requiring the user to remember every tick.
[Jigsaw explanation](https://www.jigsawtrading.com/blog/how-to-improve-your-order-flow-reading-skills-using-a-depth-of-markets/)

Combine a recent aggression read with that trail to describe `BUY PRESSURE —
ADVANCING` or `BUY PRESSURE — STALLED`, using a matching time window. A stalled
price is not sufficient evidence for a definitive absorption label. Keep the
trail behind prices and outside whale-marker lanes, and avoid another persistent
full-row flash competing with the existing print pulse.

### 5. Add persistence/change cues selectively

Bookmap's heatmap provides time history of resting liquidity. A narrow PEZ
adaptation could use a quiet edge mark for a level observed repeatedly, or an
optional short history strip. This is a proposal inspired by the time dimension,
not a feature documented in that exact form.
[Bookmap heatmap](https://bookmap.com/knowledgebase/docs/KB-SettingUpAndOperating-HeatmapMainChart)

Jigsaw and Quantower also expose depth changes. PEZ could briefly mark observed
size increases/decreases, but Hyperliquid's public L2 feeds are snapshots with
limited depth. Compare only genuinely observed overlapping prices in successive
snapshots from a compatible source. Disappearance outside coverage is unknown;
decreased size cannot by itself distinguish a cancellation from an execution.
Use `DEPTH CHANGE` rather than claiming exact pulling, stacking or iceberg
identity. [Hyperliquid feed formats](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/websocket/subscriptions)

### 6. Make scaling and motion serve readability

Use linear, shared bar lengths initially. Keep low-volume bars quiet and give
large concentrations stronger emphasis. If outliers flatten the display,
prototype capped/percentile or nonlinear scaling only with an explicit mode
indicator and a visible overflow cue. A transformed scale must not silently
pretend that displayed lengths remain proportional.

Sierra documents the outlier problem; Bookmap provides heatmap contrast and
percentile controls. Those establish available approaches, not a reason to
silently rescale every DOM frame.
[Sierra graph scaling](https://www.sierrachart.com/index.php?page=doc/TradeMenu.html#DOMGraphLinesAreTooShort),
[Bookmap heatmap settings](https://bookmap.com/knowledgebase/docs/KB-SettingUpAndOperating-HeatmapSettings)

Keep current book/price updates immediate. Stabilize derived labels and slowly
release display maxima separately. Jigsaw distinguishes processing all updates
from its presentation cadence, but its documented interval is not a prescribed
PEZ latency target. [Jigsaw settings](https://daytradr.jigsawtrading.com/dsparam.html)

## Proposed scope

For the first prototype: hidden side quantities; clearer price and quote cues;
wide existing FLOW/WHALE meters; a LEVEL/CUMULATIVE selector; clearly labeled,
quiet session volume; hover/keyboard/touch detail. Evaluate RECENT and a short
price trail next. Add depth-change or history marks only if they remain legible
in the 165–175px column.

Prototype evaluation should ask whether the operator can quickly identify the
dominant aggression, nearest liquidity concentration, current price movement,
and missing/stale evidence. Use recorded or synthetic cases with clear expected
observations, including balanced flow, thin one-sided activity, large opposing
depth, stalled aggression and missing depth coverage. Vendor feature presence
does not establish the outcome of this usability check.
