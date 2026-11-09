# Whale wallet tracker expansion review — October 9, 2026

Subsequent implementation: [wallet evidence expansion](WHALE_TRACKER_EXPANSION_2026-10-09.md).
The research statements below describe the review before that implementation.

The best next expansion is richer, comparable evidence about the wallets already
being observed: current exposure, participation breadth, concentration, and a
position-change timeline. Better discovery and pinned wallets should follow.
These additions would make scanner explanations more useful while preserving
the existing separation between position observations and predictive scoring.

This is a research proposal. No application behavior, settings, release assets
or operator process changed. No new application tests or live verification were
run. API capabilities below were checked against official documentation on
October 9; they have not been integration-tested as proposed features.

## Background and code reviewed

- [Current project status](PROJECT_STATUS.md), [architecture](ARCHITECTURE.md),
  [API contracts](API.md), [roadmap](ROADMAP.md), and
  [scanner implementation status](SCANNER_IMPLEMENTATION_STATUS.md).
- [Initial wallet feature and provider research](WHALE_POSITION_TRACKING_2026-10-08.md)
  and [subsequent wallet audit](WHALE_POSITION_AUDIT_2026-10-08.md). The audit's
  schema 2 net-growth rules supersede the initial additions-only rules.
- [Scanner validation method](../scripts/scanner_validation/README.md) and
  [simulation limits](SCANNER_SIMULATION_VALIDATION_2026-10-08.md).
- Backend discovery, polling, decoding and aggregation in
  [whale_positions.go](../internal/handlers/websocket/whale_positions.go), its
  maintained tests, and integration in `coin_flow.go` / `market_ws.go`.
- Frontend normalization in `whale-position-growth.js`, scanner conflicts in
  `scanner-service.js`, and card/detail rendering in `scanner.js` /
  `scanner-detail.js`, with the wallet-specific regression tests.

## What the current tracker establishes

Fresh public prints of at least $100K admit both participants. Separate public
account-state reads then compare signed quantities. Long additions, short
additions, reductions and flips are distinguished using one fresh price for both
endpoints. Net totals include smaller changes; displayed gross components use
the $50K per-wallet threshold. Qualifying opposite growth adds a scanner conflict.
Aligned growth adds no intensity bonus or automatic promotion.

The sample is bounded to 24 wallet/DEX pairs globally. One address tracked on
both main and xyz uses two pairs. The worker attempts one request every 2.5
seconds, with at least a minute between attempts per pair. Latest state and
valuation must be within 90 seconds. Each pair holds at most 12 observations
over ten minutes; a gap exceeding three minutes resets its baseline.

Important expansion constraints found in the implementation:

| Current behavior | Consequence for expansion |
|---|---|
| Admission stays stable while the global sample is full | Preserves baselines, but continuously active early participants can occupy all slots and exclude later markets. |
| A wallet needs a recent qualifying print on a coin to contribute to that coin's aggregate | The account response contains other positions, but those positions do not currently expand that market's sample. |
| Only signed size and exchange time are retained from account responses | Position entry, margin, unrealized PnL and liquidation context are available upstream but discarded locally. |
| Comparisons use each wallet's first and latest retained observation | Aggregate changes can combine different elapsed periods. They are not a synchronized ten-minute flow measurement. |
| Gross additions/reductions split endpoint differences across wallets | They do not measure every intervening addition/exit. An add reversed before the latest snapshot can disappear from the comparison. |
| Discovery occurs when a large print arrives, before the first account baseline | The triggering print's position effect may already be included in the baseline. It cannot automatically be attributed as a new addition. |
| Growth can have one large contributing wallet | A dominant net-growth label does not establish broad participation. |
| Only three changes reach the detail preview | Useful summaries, but insufficient for inspecting the whole admitted sample. |
| Poll results enter trade annotations and subscription hydration snapshots | A richer wallet view needs independently versioned updates; polling alone does not currently push a dedicated wallet frame. |
| Wallet history is memory-only and admission expires after inactivity | Quiet large holders disappear; restart loses comparison history. |

## Expansion priorities

| Priority | Addition | Operator benefit | Main dependency |
|---|---|---|---|
| 1 | Current exposure, breadth and concentration | Shows whether a move comes from one wallet or several, and whether existing exposure is large. | Additional aggregates from current observations. |
| 1 | Explicit comparison periods and position-change timeline | Separates a fresh addition from a repeated summary or an earlier change that reversed. | Observation revisions and adjacent-snapshot events. |
| 2 | Fairer discovery and pinned wallets | Gives xyz and less active markets a chance; follows selected holders through quiet periods. | Admission policy within a measured request budget. |
| 2 | Persistent history and fixed horizons | Distinguishes sustained positioning from brief changes; enables 30m/1h/4h views. | Bounded journal, gap tracking and enough retained observations. |
| 3 | Entry, PnL and liquidation pressure | Adds context about sampled holders under stress. | Validated optional account fields and fresh mark prices. |
| 3 | Selected-wallet fill enrichment and activity profiles | Explains intrainterval activity and maker/taker participation. | Separate, slower enrichment budget. |
| Later | Measured wallet cohorts and scanner outcome evaluation | Tests whether specific positioning patterns add information. | Prospective history and evaluation without future-data leakage. |

### Current exposure, breadth and concentration

Add current sampled long/short notional alongside changes. A wallet already
holding $20M and adding $200K differs from one opening its first $200K position.
Absolute current exposure can use one fresh valid snapshot; growth still needs
two comparable observations. Give those two displays their own eligibility and
coverage counts.

Report wallets adding, reducing, opening, closing and flipping. Define a side's
largest-wallet share against that side's positive additions, rather than against
net growth, which can approach zero after reductions. Also show the side's net
change after excluding its largest contributor. Count addresses as wallets;
do not label them independent owners.

For example, “LONG net +$4M · 6 adding wallets · largest contributor 72%” offers
more context than “LONG growth.” This is illustrative UI copy, not a live result.
Use a detail drawer to inspect all admitted wallets and copy or pin an address;
the existing three-row preview can remain compact.

As an optional later context measure, compare sampled directional exposure with
market OI using aligned timestamps and consistent units. Treat it as the known
sample's share, never an estimate of all whale ownership. OI has matched long
and short sides; a combined long-plus-short numerator needs an explicit
two-sided denominator convention.

### Comparison periods and position-change timeline

Expose actual per-wallet comparison spans now. For fixed-horizon comparisons,
select real observations near a common target time within a declared tolerance,
report observed endpoints, and exclude wallets without suitable history. Do not
fill a gap or assume constant position between distant snapshots.

Create events from adjacent valid snapshots: opened long, added long, reduced
long, closed long, and the equivalent short events; represent a flip as a linked
close/open. Store signed quantity deltas, valuation price/time and both snapshot
times. Event USD values can use their own contemporaneous common-endpoint price;
they need not sum to a later summary valued at a different price. Preserve base
quantities so that distinction can be explained.

An event says a change was observed between two timestamps, not exactly when
it executed. An entire round trip between polls remains invisible. An initial
position is “first observed,” not “opened.” Deduplicate events by pair, coin and
observation transition, so a trade replay or reconnect cannot create a new alert.

A wallet feed under FEEDS can show these transitions even when its market has no
OPPS card. Keep scanner qualification separate: a tracked wallet or liquidated
holder should not bypass the scanner's OI/volume floors.

Local alerts can cover large additions, flips, exits or changed concentration.
Alert on new observations with configurable materiality and cooldown; continuously
re-rendering the same ten-minute total must not repeatedly alert. Browser sound
or desktop notification is a separate operator preference.

### Fairer discovery and pinned wallets

Retain a bounded candidate queue distinct from the active polling set. Allocate
active slots across native/xyz markets and operator pins with explicit capacity
rules. Avoid an equal quota per market: the current cap cannot support meaningful
fresh samples for every scanner market simultaneously. Evaluate coverage over
time and rotate only after a minimum observation tenure so baselines survive.

Consider cumulative participant activity over a short interval to discover
wallets splitting activity into sub-$100K prints. Such admission needs trade-ID
deduplication and bounded aggregation; changing it is a sampling change, not
evidence that these wallets are skilled.

Reuse all supported positions in an admitted pair's complete account response
for a separate “held by sampled wallets” view. Keep discovery provenance visible
and maintain valid quotes for newly included coins. This broadens context without
an extra account request, but the cohort still originates in another market's
prints. A disappearing row proves flat only in a complete valid response.

Pinned addresses should persist independently of recent prints and have names,
per-DEX selection and their own limit. Imported addresses can seed discovery;
verify position evidence directly and label how each address entered the sample.
The October 8 third-party provider assessment is historical; no new vendor quota
comparison or integration is claimed in this review.

### Persistent history and fixed horizons

Use a small rotating backend journal for normalized observations and transitions,
with explicit byte/age limits. Start with a bounded one-day history for selected
wallets; longer research retention can be opt-in. Record exchange time, receipt
time, coin/DEX identity, schema version, discovery/admission/removal events,
failed intervals and quote provenance. Sample membership changes must not become
position additions or exits.

Restore historical displays after restart, then revalidate current state. A
restart gap cannot establish uninterrupted position behavior. Historical events
remain historical even when live eligibility expires. Avoid adding this data to
the large candle snapshot or blocking market-stream rendering on disk writes.

The existing scanner observation journal was deliberately removed September 30.
This would be a narrowly scoped new wallet-history feature with explicit
retention, rather than restoring the removed scanner optimization machinery.

### Entry, PnL and liquidation pressure

The official account-state response includes entry price, leverage, margin used,
unrealized PnL, liquidation price and signed size. Its documentation also directs
unified/portfolio-margin account balance interpretation to spot balances.
Optional fields can enrich valid size observations without making a missing
liquidation price invalidate position size.
See [official perpetual account summary](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals#retrieve-users-perpetuals-account-summary).

Possible displays: sampled longs/shorts near their reported liquidation prices,
notional grouped into distance bands, and reductions by positions with negative
unrealized PnL. Use fresh mark price for liquidation distance, identify the price
source, and expose state/quote ages. Entry price is a position average, not the
price or timestamp of the latest addition.

Treat reported liquidation levels as changing account context: deposits,
withdrawals and other positions can alter them. This is a sampled pressure view,
not a guaranteed liquidation map or proof an exit was forced. Require an explicit
liquidation event to make that stronger claim. Wallet rotation across assets
can also be observed, but the display should describe concurrent changes without
claiming why capital moved or overlooking outside-venue hedges.

### Fill enrichment, cohorts and measured usefulness

Official fills expose direction, starting position, maker/taker participation,
closed PnL and fees, including HIP-3 examples. The time-range endpoint returns
up to 2,000 fills per response with only the most recent 10,000 available.
Portfolio history and account roles are also documented. These can support
selected-wallet investigation, subject to history truncation and completeness.
See [official info endpoints](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint#retrieve-a-users-fills).

Fill enrichment could help recover changes around initial discovery or between
position polls. Reconcile a complete fill interval with account snapshots before
claiming an exact reconstructed path; partial histories must remain partial.
Maker-heavy activity, frequent flips or persistent directional positions are
observable profiles. None proves a market-maker business, profitable trader,
independent owner or hidden hedge. Keep unknown profiles explicit.

Record cohorts when they become eligible and evaluate their future behavior.
Avoid selecting today's winning wallets and retrospectively treating them as
known winners. Separate descriptive past PnL from evidence that following their
future additions improves outcomes after costs. Use prospective periods and
minimum sample counts; adjust for funding, fees, risk and deposit effects where
relevant data is available.

For scanner research, capture wallet features together with the contemporaneous
scanner state, other evidence, receipt times and subsequent price outcomes.
Compare otherwise similar setups with and without wallet alignment, breadth and
concentration. Purge overlapping outcome periods and evaluate chronological
holdouts. Candle-only historical tests cannot reconstruct these observations.
Wallet prints and wallet growth can arise from the same activity, so treating
them as independent confirmations would double-count evidence.

## Request budget and architecture

Current documented limits give `clearinghouseState` weight 2, fills weight 20
plus returned-item charges, and `userRole` weight 60. There is a per-IP allowance
of 1,200 weight/minute and a limit of ten distinct users across user-specific
WebSocket subscriptions. See [official limits](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/rate-limits-and-user-limits).

The current 24 reads/minute cost at most 48 account-state weight/minute.
Increasing only the pair cap is insufficient: 48 pairs at the same worker pace
have an ideal two-minute sweep, already exceeding 90-second freshness. These
are calculated best-case schedules; latency, governor waits and backoff make
real schedules slower. Twenty-four maximum-sized fill responses could cost
2,880 weight, so continuous fill polling for the whole cohort is unsuitable.

Prefer richer fields and aggregates from existing reads first. Keep a shared
budget and fair scheduling; pins consume capacity. Fills should use occasional,
on-demand or incremental reads through the existing enrichment lane. Measure
state age, admission waits, excluded candidates, per-market coverage and request
weight before increasing active capacity.

The official WebSocket API documents both per-DEX account state and
`allDexsClearinghouseState`. Streaming a small pinned cohort is a later option;
reserve user capacity for the terminal's own account and other consumers, and
filter accepted data to native + xyz. Broad public discovery still needs polling
or a separately budgeted provider. See [official subscriptions](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/websocket/subscriptions).

Keep acquisition, persisted observations, freshness and reconciliation backend
owned. Give wallet evidence its own monotonic revision and downstream updates;
quiet markets must not need a new trade merely to display a new account poll.
The frontend should normalize and render the backend view. Change the schema
deliberately and update strict count/size bounds on both ends. Keep current
scanner weight rules until any proposed change has its own evidence.

## Recommended first implementation

Deliver one bounded feature increment:

1. Current sampled exposure with its own freshness/coverage, adding/reducing
   counts, largest-contributor share and actual comparison periods.
2. Independently delivered observation updates and a detail drawer listing the
   full admitted sample, with copyable addresses.
3. Adjacent-snapshot transitions and a bounded in-memory FEEDS timeline. Persistent
   storage, pins and fixed longer horizons can follow after its semantics settle.

Verify equal-price signed arithmetic; opens/closes/flips; differing baselines;
concentration with offset reductions; failed/empty responses; no fabricated
initial open; repeated-event deduplication; and stale/reconnect rejection.
Live checks should demonstrate updated wallet evidence without a new market
trade, inspect native and nonempty xyz data where available, and record request
cost and scanner responsiveness. Do not claim broader coverage from a single
BTC comparison. Test performance at the maintained caps and retain bounded
payload sizes as the full sample becomes inspectable.

This increment answers three useful questions immediately: how much exposure is
held, how many wallets changed it, and when those changes were observed. Fairer
sampling and historical persistence would then make that evidence more durable
and representative.
