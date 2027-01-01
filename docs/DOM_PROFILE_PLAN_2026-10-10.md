# Persistent DOM volume-profile plan — October 10, 2026

Implemented; see [ownership, limits and verification](DOM_PROFILE_IMPLEMENTATION_2026-10-10.md).
The sections below retain the original accepted design plan.
The later [visual simplification](DOM_PROFILE_IMPLEMENTATION_2026-10-10.md#latest-visual-simplification)
supersedes the inspection requirements: the user prefers the existing visuals
and options without expanded DOM hover/tap/focus details.
Builds on the [visual DOM release](DOM_VISUAL_IMPLEMENTATION_2026-10-10.md).

## Intended result

The right column becomes an explicitly anchored, durable volume-at-price
profile. It continues to grow from actual executed trades, retains prices when
they leave the screen, and restores on reopening the app. The user can tell
when collection began and whether any observations were missed.

Keep live depth on the left, profile bars on the right, matching color
intensity, quantities in inspection and no best bid/ask lines. Whale marker
appearance, thresholds and existing lifecycle remain unchanged. Profile totals
must never be treated as evidence of a single whale print.

## Findings in the current implementation

- `web/src/state/dom-ladder-state.js` already folds accepted trades into
  per-price buy/sell totals. Display grouping sums those totals and does not
  reconstruct history from the rolling tape.
- The same map contains volume, whale identities and temporary flash fields.
  A profile needs its own lifetime so restoring/resetting its volume cannot
  change whale-marker state.
- `trimSessionPrices` deletes the farthest levels beyond 2,000 prices.
  `pruneMarketCoinCaches` deletes the profile when a coin leaves the warm set.
  These are appropriate cache bounds but weaken a durable historical profile.
- Session bars use the largest historically visible bucket as their scale.
  They do not calculate a common maximum over the entire retained profile.
- The profile has no explicit start, gap ledger or durable checkpoint.
- Frontend and backend flow identities currently use `tid` alone inside each
  coin. Hyperliquid documents the globally unique identity as time, coin and
  `tid`. The identity contract needs correction before durable accumulation.
  [Official trade format](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/websocket/subscriptions).

## 1. Establish a correct, independent profile store

Add a backend profile store fed once from the shared upstream trades ingress
in `internal/handlers/websocket/market_ws.go`, before browser fan-out. It must
not accumulate once per client or depend on the backend latest-500 flow sample.

Each profile has a coin/network, profile ID, explicit start timestamp, revision,
collection status, checkpoint timestamp and coverage intervals. Each price
record stores canonical exchange price, buy volume, sell volume, print count
and last-trade timestamp. Store prices independently of the ladder's current
zoom and mutable frontend tick metadata. Group only when preparing the view.
Validate positive finite prices/sizes, recognized sides and exchange timestamps
before recording identity or mutating totals.

Use `(time, coin, tid)` for public trade identity; retain a tested fallback for
messages without IDs. Correct both existing frontend/backend identity paths
consistently, preserving the whale display rules. Bound replay storage by an
explicit supported replay horizon. Historical data older than that horizon
requires separately proven deduplication and must not be folded in blindly.

Expose authoritative snapshots and revisioned absolute bucket updates. Reject
late snapshots, detect missed revisions, and obtain a new snapshot on a gap.
Client reconnect/resubscription restores profile state without replaying its
already-counted trades into the totals. Reset creates a new profile ID so
in-flight updates from the previous profile cannot recreate cleared volume.

## 2. Give history a deliberate lifetime

Default: **SESSION**, beginning when collection first starts and continuing
until the user resets that coin's profile. Reset archives the previous profile
and starts a new one. Show its actual start time in
inspection. A normal coin switch, browser refresh or unsubscribe preserves it.
Keep calendar-based profiles as a later option; no implicit midnight reset in
the initial implementation.

The backend collects the last selected market and accepted watchlist markets
while it runs. Reuse shared trade subscriptions and existing admission limits;
profile ownership adds trade references, not additional book/candle feeds.
Saved profiles outside that set are retained with collection marked PAUSED.
Resuming them records the unobserved interval. This avoids quietly subscribing
every previously visited market indefinitely.

Persist versioned aggregate checkpoints atomically, debounced at most once per
five seconds and flushed during normal shutdown. Persist replay identities and
coverage metadata with the same checkpoint. On restart, restore that checkpoint
and conservatively mark the interval since the durable observation boundary as
unverified. A crash can lose uncheckpointed volume; its coverage status must
make that visible. Browser closure while the backend remains healthy does not
create a collection gap.

Retain all price levels within the selected profile; remove the 2,000-level
near-market eviction from profile ownership. Archive inactive profiles and
load them on demand. Set explicit RAM/disk budgets after measuring actual
record size. At a budget limit, preserve existing data, stop affected collection
and show CAPACITY rather than silently deleting prices. Archive deletion is
an explicit user action. Retention and resource limits appear in documentation.

## 3. Make bar lengths comparable as price moves

For the chosen display grouping, aggregate the entire retained profile and use
its largest bucket as the denominator. Every right-side row uses that scale.
Update affected buckets incrementally for new trades; recompute grouping when
zoom changes. Panning or automatic recentering must not change the denominator.

Use linear total-volume lengths and the existing buy/sell split and intensity.
The maximum naturally grows as more volume arrives; bars can become relatively
shorter even though their underlying volume only increases. No time decay.
Changing grouping can change the peak bucket; that is an explicit view change.
Left depth and right profile continue to have separate scales and meanings.

## 4. Add useful context through the existing inspection

Keep the visual panel quiet. Use PROFILE as the right-column heading, retaining
SESSION as the default mode. Add a small status indicator only when collection
is paused, incomplete or at capacity. Its inspection provides start time,
collection periods, unverified gaps and checkpoint age.

Row inspection provides total volume, buy/sell proportions, percentage of total
profile volume, last-trade age and volume added over the last 30 seconds. Mark
the recent-growth figure unavailable/incomplete when its own window lacks
coverage. This helps distinguish an established concentration from a price
where volume is actively building without making old bars fade.

Calculate the point of control (POC), defined here as the highest-volume bucket
at the selected grouping across the whole profile. Use deterministic ties.
Expose its price in profile inspection and tag its row in row inspection.
Begin without an additional chart line or ladder marker. Value-area bands,
automatic node labels and extra overlays can follow after the base is verified.

## 5. Treat gaps as missing observations

Record upstream disconnects, intentionally paused collection, overloaded queues
and crash/checkpoint intervals. Quiet periods while a subscribed, healthy feed
is running are not gaps merely because no trade printed.

Process reconnect data with overlap-safe identities. Clear a recorded gap only
when recovery can demonstrate coverage of the entire missing interval. The
official reconnect guidance does not establish a general unlimited historical
public-trade archive. Do not synthesize price-level volume from candle totals
or infer that a nonempty reconnect batch proves completeness.
[Official reconnect guidance](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/websocket).

## Delivery and acceptance

1. **Correctness and ownership:** repair identity handling, introduce the
   independent profile accumulator, define start/reset/coverage, and run it
   alongside the current display with a shared comparison start boundary.
2. **Durability and rendering:** integrate checkpoint restoration, collection
   leases and revisioned snapshots; connect the right column to the new store,
   use the whole-profile scale and add inspection context.
3. **Verification and release:** test, rebuild, run isolated live checks, clean
   disposable artifacts and update the implementation/API/architecture/runbook.

Required evidence:

- One replayed trade counts once; the same `tid` at different timestamps counts
  as distinct trades; multiple browser clients do not multiply volume.
- Buy + sell equals total volume, and regrouping conserves total volume within
  a defined floating-point tolerance. Invalid trades cannot poison totals.
- More than 2,000 levels survive; leaving/revisiting a coin restores its profile.
- Recenter/pan does not change profile scaling. Reset/zoom are handled explicitly.
- Refresh and server restart restore checkpointed totals without double counting;
  stale revisions/profile IDs cannot overwrite the current profile.
- Interrupted feeds and capacity limits preserve totals and expose incomplete
  coverage; a quiet healthy feed remains covered.
- Resetting the profile does not reset whale identities or change marker styling.
- Live BTC/NEAR runs verify accumulating totals, switching, refresh/restoration,
  disconnect recovery, inspection and no runtime/HTTP failures. DOM p95 remains
  within the existing 50ms budget under the normal watchlist load.

Start collection from an explicit rollout boundary; do not claim a complete
earlier session from the current browser cache, whose coverage and evictions
cannot be reconstructed. Rollback retains the saved profile files and the
previous renderer. Acceptance is about data correctness and usability, not
validated predictive performance.
