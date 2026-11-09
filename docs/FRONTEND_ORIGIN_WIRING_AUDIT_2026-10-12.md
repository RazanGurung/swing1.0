# Frontend-to-origin wiring audit — October 12, 2026

This audit began October 11 and continued October 12. The implementation is
mostly coherent, but the edge cases were concentrated at asynchronous ownership
boundaries: a response could be valid for the exchange and still be wrong for
the browser's current market, wallet, request, or polling lifecycle. The fixes
below address those boundaries without changing the trading strategies.

## Scope and evidence

- Inventoried **53 registered API operations on 51 paths**, including both
  WebSocket upgrades, aliases, conditional routes, and extension APIs.
- Located **81 distinct actions in the static HTML shell**. Dynamic account,
  watchlist, chart, and Jev controls were followed through their corresponding
  services and existing action-contract tests.
- Inventoried **320 first-party production modules / 90,424 lines** at the
  inventory checkpoint: 219 frontend modules, 10 server composition modules,
  89 internal modules, and two utility modules. This is a structural count,
  **not a claim that every source line was manually reviewed**.
- Manually traced each API family from frontend entry and transport through
  handler, service, adapter/cache/store, and upstream or persistence origin.
  Reviewed shared ownership, cancellation, units, ordering, admission, replay,
  and rendering contracts. Compiler, regression, race, and live checks provide
  additional coverage; they do not establish absence of all defects.
- Compared current source with a source-only baseline under
  a temporary source-only baseline. The workspace has no Git repository.
  Runtime secrets were excluded. The reviewable source patch and per-file hashes
  remain after disposable baseline/build copies are cleaned.
- The reproducible literal/import scanner is
  [endpoint_inventory.py](../scripts/architecture_audit/endpoint_inventory.py).
  Its JSON contains route registration and handler locations, frontend literal
  references, import ancestors, authentication policy, and source fingerprints.
  Registry references are explicitly distinct from actual live callers below.

Companion artifacts: [endpoint inventory](FRONTEND_ORIGIN_ENDPOINTS_2026-10-12.json)
and [validation evidence](FRONTEND_ORIGIN_WIRING_EVIDENCE_2026-10-12.json).

The inventory has **zero unregistered frontend API paths and zero unresolved
handlers**. That establishes route-name correspondence, not semantic correctness.

## Repaired findings

### 1. History could rewind the current quote and manufacture freshness — high

`chart-candle-service.fetchCandles` committed the final history candle's close
into `allMids/currentPrice` after waiting for REST, rendering imports, or deep
history. A newer BBO/mid could already have arrived. `setMarketPrice` also
stamped that historical value as a fresh quote, affecting market-order admission
and ticket consumers.

History now uses an explicit fallback write. It can seed an empty display but
cannot replace an existing valid price or advance its live-price timestamp.
The asynchronous price-display callback reads the latest canonical price.
Regression: live quote 119 survives a delayed history close of 101; a history-only
101 display has no fabricated live timestamp.

Files: [chart-candle-service.js](../web/src/services/chart-candle-service.js),
[market-state.js](../web/src/state/market-state.js),
[candle-recovery.test.js](../web/src/services/__tests__/candle-recovery.test.js).

### 2. A late REST depth snapshot could replace a newer BBO — medium

The fallback `/api/l2-snapshot` response bypassed the timestamp-aware book
merger used by streaming depth/BBO. The coin-switch callback prevented applying
to a different coin, but did not prevent same-coin rollback.

REST depth now enters `mergeLiveBook` with its exchange timestamp, or request
start time when missing. A newer BBO continues to own the touch while deeper
levels can still be useful. The default apply predicate checks the active coin.
Regression: old 99/101 depth retains the newer 110/112 touch.

### 3. Order previews had no ownership fence — high

Two previews could complete in reverse order. A preview could also arrive after
a side, leverage, market, or account change, including leaving and returning to
the same account. Even editing a field during the 200 ms debounce left the old
request free to paint.

Preview requests now have a generation, an account read controller, and checks
for the captured account epoch, wallet, market, side, and leverage. A debounced
edit invalidates and aborts the old request immediately. Only the current
request can paint or hide the rows. The request's controller is released on
completion. A legacy null response is handled safely.

Files: [ticket-order-preview-runtime.js](../web/src/ui/ticket-order-preview-runtime.js),
[preview regressions](../web/src/ui/__tests__/ticket-order-preview-runtime.test.js).
Three ownership regressions failed on the original code and pass after repair.

### 4. Jev responses and ticket preparation could target the previous market — high

Signal requests unconditionally replaced `lastSignal/signalsByTf`, even when an
older BTC request finished after the newer ETH request. The fill-ticket action
did not verify the signal's coin against the ticket. Retained wrong-coin signals
could remain actionable while a new market was loading.

Signal and analysis commits now check request generation and selected market;
signals also check the selected horizon. Cached horizon adoption invalidates
older work. The renderer and ticket-preparation functions reject mismatched
market/horizon data. A toxic countdown ends when its market is no longer current.
Preparing a ticket remains a user action, separate from actual order submission.

Files: [jev-service.js](../web/src/services/jev-service.js),
[Jev regressions](../web/src/services/__tests__/jev-service.test.js).
The original cross-market ticket and response-ordering tests failed before repair.

### 5. Mutation responses could alter a replacement account's local state — high

Backend signed routes already captured an immutable signer/funded owner. Some
frontend success paths did not mirror that guarantee: late modify/cancel/close
results could register or remove local orders/positions in the replacement
account. Existing placement/TWAP checks compared only the wallet address, so
an away-and-back account transition could pass.

Modify, bulk cancel, single cancel, position close, bulk close, placement, scale,
and TWAP completion paths now fence local writes using the account epoch.
Scale intent is checked again before sending. TP/SL prompts capture the account
before awaiting input and reject account changes before dispatch and local
completion. A previous account's valid exchange result is reported as requiring
reconciliation in that account; it is not replayed. Mutations themselves are
not aborted merely because the UI changes account.

Files: [order-modify.js](../web/src/services/order-modify.js),
[order-cancel.js](../web/src/services/order-cancel.js),
[trading-service.js](../web/src/services/trading-service.js),
[scale](../web/src/services/trading-service-scale.js),
[TWAP](../web/src/services/trading-service-twap.js).
The account-session helper now reads the canonical leaf state directly.
Optimistic position/order suppression also checks the wallet epoch before use;
a pending close on account A cannot hide account B's same-coin position. Account
epoch changes clear the pending builder-close marker. A dedicated regression
checks that an optimistic BTC hide ends immediately on an account-epoch change.

### 6. Partial/failed full closes hid exposure from reconciliation — high

A full-close request suppressed the position before sending. A successful
response with `partial:true` still removed the entire local position and kept
the suppression active. Failure also left the suppression active until expiry.

Only a full close without an explicitly reported residual performs the optimistic
removal. Partial and failed closes release the position suppression and pending
builder-close marker so the authoritative residual can appear immediately.
Bulk close follows the same rule. The interim row can retain its old size until
the authoritative account refresh; it remains visibly exposed.

The exchange's IOC semantics cancel the unfilled remainder; they do not prove
the entire requested position was closed. See the
[official exchange contract](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/exchange-endpoint).
The existing backend residual tolerance is unchanged.

### 7. Slow REST order reads could erase newer backend acceptance — high

The account HTTP handler and initial trading-stream snapshot gave REST order
reads a fresh runtime revision on completion. A placement accepted during the
read could consequently disappear from the backend's canonical order set.
Builder polling and event-triggered repair had the analogous same-DEX race.

The runtime now offers a REST revision fence. The HTTP and initial-stream paths
capture the revision before reading and preserve the newer runtime if it has
changed. Builder reconciliation compares the relevant DEX slice against its
pre-read snapshot, so an update on another DEX does not discard independent
reconciliation. Tests verify both rejection of old same-DEX data and acceptance
of an independent DEX read.

Files: [account_runtime.go](../internal/services/account_runtime.go),
[account_handler.go](../internal/handlers/http/account_handler.go),
[account_stream.go](../internal/handlers/websocket/account_stream.go),
[user_ws.go](../internal/handlers/websocket/user_ws.go),
[backend regressions](../internal/services/wiring_audit_test.go).

### 8. Identical stream orders could leave freshness permanently stale — medium

The upstream order fast path skipped identical order sets before updating
`orderFresh`. After `MarkOrdersStale`, the next healthy identical snapshot could
leave stale status pinned indefinitely. The no-op path now requires matching
freshness as well as matching order content. A freshness recovery advances the
revision once; subsequent identical healthy ticks do not churn revisions.

### 9. Zero lot decimals were treated as missing metadata — medium

Order preview and Jev price normalization accepted cached decimals only when
greater than zero. A known integer-lot asset therefore used a fractional-lot
default. Preview also used the isolated builder formula only for `xyz:`.

A shared metadata helper distinguishes a loaded zero from a missing entry using
cache membership, retaining the fallback for unknown assets. Preview recognizes
the existing generic builder classifier. Tests verify an integer-lot $250/100
preview floors to two units and $40 initial margin at 5x, and verify a small
Jev price retains the decimal precision permitted by zero size decimals.

This follows the exchange's asset-specific size and price precision rules:
[official tick and lot sizes](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/tick-and-lot-size).
The product's native-plus-xyz market admission policy is unchanged.

### 10. Poller lifecycle ownership was incomplete — medium

- Movers could schedule a retry after stop and older responses could overwrite
  newer rankings. It now checks request sequence and lifecycle epoch; repeated
  starts are idempotent.
- Repeated 24h starts created multiple intervals. Concurrent explicit reads
  could also create parallel 19-market fallback sweeps. Starts are idempotent,
  concurrent reads coalesce, and stopped work cannot apply rows or begin later
  fallback batches.
- Preload acknowledgements could re-enable watchlist hydration after leadership
  was lost, or replace a newer watchlist with an older accepted set. Lifecycle
  and request-sequence checks now reject both cases.
- A CVD scan started by the former leader could finish after stop and emit
  alerts or proceed into more batches. It now fences each batch and its results
  by lifecycle epoch. Alert hysteresis rejects older closed bars, preventing an
  old bar from rearming and duplicating an excursion alert.

Stopping these read owners discards obsolete results and future batches; a
currently dispatched read can still finish. Existing server deadlines bound it.

### 11. News requests shared one mutable pending slot across markets — medium

A BTC request's cleanup could erase the pending ETH request. Its failure could
also clear ETH's loading state and display a BTC error in the ETH panel. Pending
reads now live in a map keyed by coin set. Each request cleans up only its own
entry; loading/error/freshness UI changes require ownership of the current view.
Valid old-coin news still merges into its own cache.

### 12. A REST fills snapshot could discard fills received during the read — medium

REST replaced the fills list outright after validating only the account session.
Streaming fills received during the read could disappear. The old streaming
dedupe key also conflated distinct trades sharing time, coin, price, size, side.

The read captures its starting objects, then merges the REST snapshot with fills
that arrived during the read. Shared normalization prefers trade identity when
available, deduplicates replay, sorts newest first, and retains the 100-row cap.
Regression: two distinct same-time trades remain alongside the newer live fill.

### 13. Chart transport completion was mistaken for successful loading — medium

The chart session controller marked the chart ready when `fetchCandles` returned
null after handling a failure. It now returns failure without completing the
session when the fetch returns null or an empty array. Subsequent successful
service recovery can still complete the chart normally.

### 14. Read retry classification omitted HTTP 503 — medium

The shared retry ladder and blank-chart recovery recognized 500/502/504 but not
503, including the server's own initializing/unavailable response. Both now
classify 503 as transient. GET errors expose their status and URL consistently,
support an optional abort signal, and use the existing token prompt on 401.
Signed actions retain their no-replay-on-ambiguous-transport behavior.

### 15. Reference-data compatibility paths could commit obsolete private/context data — medium

`refreshExchangeInfo` could apply old account leverage after an account switch;
its active-data cache/dedupe identity did not include the account epoch. Private
active data is now fenced by wallet and epoch, while public metadata can still
paint. The legacy VWAP result applies only to its current coin, and invalid
numeric inputs cannot poison the calculation. Dedicated production RVWAP
hydration remains owned by its existing source service.

### 16. Jev remote text was interpolated into HTML — medium

Descriptions, model labels, errors, and dynamic string attributes used raw
`innerHTML` interpolation. They now use the existing HTML escaping helper.
Regression fixtures verify markup in a remote reason/model/error remains text
and creates no image or script element. Numeric/strategy payloads remain raw
data for calculations.

## Complete endpoint trace

All operations are registered in [main.go](../cmd/server/main.go). Common
middleware includes request-body bounds, CORS/origin handling, security headers,
startup readiness, API-token policy, and request metrics. Signed mutations also
require the managed signing-session ID and funded account; the handler captures
that identity before calling the service.

The following origin families name the actual ownership boundaries:

- **O**: `OrderService` → exchange adapter → typed wire actions / signing →
  Hyperliquid `/exchange`; accepted orders → account runtime/publication;
  protected entries → durable protection workflow; submissions → execution journal.
- **A**: `AccountService` → exchange adapter `/info` (clearinghouse, spot,
  account mode, open orders, fills, active-asset data) → normalized account/risk
  payload. Close/leverage/margin additionally use the signed execution adapter.
- **C**: dedicated chart request → candle store coverage/provenance → verified
  memory hit or lane-bounded `/info candleSnapshot` → merge and budgeted repair.
- **M**: `MarketDataService` → exchange context/metadata caches and market read
  models. Native and xyz are the admitted market universe.
- **N**: news aggregator/provider service → independently scheduled RSS/Atom
  sources and ticker news → curated snapshots/stream deltas.
- **J**: `JevService` → exchange book/context + backend candle callback →
  TypeSafe structured response, with existing deterministic fallback/cooldowns.
- **B**: backend bot runtime → original owner/key → candle callback,
  `OrderService`, exchange actions, persisted unresolved order identities.

### Execution and account operations

| Method / route | Frontend entry | Handler → service / origin | Contract reviewed |
|---|---|---|---|
| POST `/api/order` | Ticket → `trading-service-order-api` | `PlaceOrder` → O | Explicit order type; USD size; cloid; acceptance vs unknown; protection |
| POST `/api/bulk-orders` | Scale/bulk submission adapter | `PlaceBulkOrders` → O | Positional statuses; partial acceptance; no blind transport replay |
| POST `/api/scale-preview` | Scale preview | `ScalePreview` → `BuildScalePreview` | Price/size normalization, per-leg rounding, minimum notional; no signed execution |
| POST `/api/cancel-order` | `cancelOid` | `CancelOrder` → O | Confirmed cancel before local suppression |
| POST `/api/bulk-cancel` | Cancel all/selected and shared cancel service | `BulkCancel` → O | Confirmed OIDs only; partial cancellation remains explicit |
| POST `/api/trigger-order` | Position TP/SL intent | `PlaceTrigger` → O | Exact coin size forwarded; reduce-only protection; exchange acceptance |
| POST `/api/modify-order` | Order drag/edit and trigger move | `ModifyOrder` → O | Atomic replace; trigger shape; minimum notional; returned replacement OID |
| POST `/api/close-position` | Position close / close all | `ClosePosition` → A + O | Captured funded owner; signed position size; coin units; partial IOC residual |
| POST `/api/twap-order` | TWAP ticket | `PlaceTwap` → O | Duration/size; explicit running ID; pending state belongs to captured account |
| POST `/api/twap-cancel` | TWAP cancel button | `CancelTwap` → O | Explicit successful cancellation before removing the TWAP |
| POST `/api/schedule-cancel` | Schedule-cancel UI | `ScheduleCancel` → O | Whole milliseconds; transport headroom; null clears schedule |
| POST `/api/set-leverage` | Defaults, prompt, slider | `SetLeverage` → A + O | Positive integer; coin/epoch checks; builder margin mode |
| POST `/api/account` | Coalesced/enriched account read | `GetAccount` → A + runtime + burst cache | Mainnet; snapshot start stamp; stale flags; revision-fenced orders |
| POST `/api/fills` | Fills service | `GetFills` → A | Mainnet, account abort/epoch, deadline classification, live-fill merge |
| POST `/api/active-asset-data` | Leverage and reference data | `GetActiveAssetData` → A | Mainnet, address/coin cache identity, stale-account result rejection |
| POST `/api/order-preview` | Debounced ticket preview | `OrderPreview` → A + optional J | USD/coin units, integer lots, leverage, estimated margin/liquidation; advisory |
| GET `/api/journal/executions` | Journal compatibility service | `GetJournalExecutions` → journal memory/disk | Filter/limit, units and submission phase; not a ledger of actual filled volume |
| GET `/api/journal/summary` | Journal compatibility service | `GetJournalSummary` → journal aggregation | Same submission-phase/unit limitations |
| POST `/api/cancel-by-cloid` | Extension API; signing registry reference | `CancelByCloid` → O | Captured session, official client-ID cancellation; no current shell caller |
| POST `/api/bulk-modify-orders` | Extension API; signing registry reference | `BulkModifyOrders` → O | Partial replacement OIDs; captured owner; no current shell caller |
| POST `/api/update-isolated-margin` | Extension API; signing registry reference | `UpdateMargin` → A + O | Signed six-decimal integer wire conversion; no current shell caller |

### Wallet, market, chart and persistence operations

| Method / route | Frontend entry | Handler → origin | Contract reviewed |
|---|---|---|---|
| POST `/api/key-address` | Connect / auto-login | `KeyAddress` → key derivation | Proposed signer validation; managed sentinel; derivation does not commit identity |
| GET `/api/has-saved-key` | Auto-login | `hasSavedKey` → key cache/env/file fallback | Presence flags only; no secret returned |
| POST `/api/set-key` | Serialized identity change / restore | `setKey` → key/account cache, signing session, user WS | Full key/address validation; new session ID; immutable later mutation identity |
| POST `/api/clear-key` | Disconnect | `clearKey` → session/key/account/user WS clear | Browser epoch advances; late connect cannot undo a queued disconnect; bot lifecycle separate |
| GET `/api/coin-meta` | Startup metadata | `GetCoinMeta` → M metadata cache | Whole-universe maps or one-coin response; zero decimals are valid |
| GET `/api/24h-changes` | Watchlist/scanner/chrome poller | `Get24hChanges` → M asset contexts | Source timestamp; OI in USD; funding in percent points; legacy string fallback |
| GET `/api/market-movers` | Topbar poller | `GetMarketMovers` → M ranking | Backend owns liquidity/OI cohort and rank; hide-list filtering stays local |
| GET `/api/stock-mispricing` | Mispricing poller | `GetStockMispricing` → session registry/reference resolver | Mark vs close, source/session expiry, asynchronous reference resolution |
| GET `/api/news-config` | News enable/startup | `GetNewsConfig` → N provider health | Separate news enable/config state |
| GET `/api/news` | News panel / market switch | `GetNews` → N | Bounded coin list; IDs/retention; snapshot and stream merge; stale provider errors |
| POST `/api/hl` | Metadata/funding compatibility adapter | `proxyHL` → allowlisted `/info`; candles → C | Semantic cache keys, TTL/size eviction, coalescing, malformed response rejection |
| POST `/api/chart-candles` | Chart/history/prefetch/RVWAP/scanner hydration | `chartCandleHandler` → C | Visible/prefetch lanes; hydrate-only 202/204 contract; provenance headers |
| POST `/api/cvd-scan` | Leader-owned compact monitor | `cvdScanHandler` → C + closed-bar oscillator/weekly CVD | 40-coin cap; bar proof; provisional vs final; correction revision and delta method |
| POST `/api/preload-hint` | Leader-owned watchlist hints | `preloadHintHandler` → hints → warm coordinator + persisted hint file | 50-coin cap; known universe; exact accepted identities; TTL/reassertion |
| GET `/api/dom-profile` | Profile refresh / stream gap repair | `DOMProfileHandler` → durable profile store | Coin/profile/generation/revision; absolute levels; snapshot/delta coverage |
| POST `/api/dom-profile/reset` | Explicit archive/reset control | `DOMProfileResetHandler` → profile reset/archive | Current-profile-ID conflict check; saved session retained |
| GET `/api/color-palette-templates` | Colors popover | `getColorPaletteTemplates` → preferences JSON | Four normalized slots; revision; corruption fallback |
| PUT `/api/color-palette-templates` | Save/clear slot | `putColorPaletteTemplates` → atomic preference persistence | Palette validation; atomic revision compare/save; cross-tab conflict retry |

### Streams, autonomous runtime and optional analysis operations

| Method / route | Frontend entry | Handler → origin | Contract reviewed |
|---|---|---|---|
| GET `/api/market-stream` | Market socket lifecycle | `MarketStreamHandler` → market upstream / public auxiliary feeds | Per-client routing/queues; reconnect epoch; market-only frame ownership |
| POST `/api/market-subscribe` | Market intent controller | `MarketSubscribeHandler` → subscription refs/admission | Client session + intent generation; stale intent rejection; pending intent; exact accepted feeds |
| GET `/api/trading-stream` | Account socket lifecycle | `TradingStreamHandler` → user upstream/account runtime/bot publisher | Captured account session; account-only routing; snapshot/order revisions; fallback polling |
| GET `/api/bot/status` | Bot bridge polling | `Status` → B runtime snapshot | Process-wide autonomous bot status; original-owner lifecycle |
| POST `/api/bot/start` | Bot start control | `Start` → B | Captured account/key; stop prior cycle; durable unresolved placement/cancel; admission config |
| POST `/api/bot/stop` | Bot stop control | `Stop` → B | Cycle cancellation and drain; unresolved cleanup retained; acknowledgement is not final cleanup proof |
| GET `/api/jev/status` | Optional runtime enable/status | `Status` → J availability/model | No provider credential returned |
| POST `/api/jev/analyze` | Jev audit button | `Analyze` → J | Book/context/ATR model, current-market commit, remote-text escaping |
| GET `/api/jev/signal` | Signal refresh / horizon / market switch | `Signal` → J | Horizon cache/cooldown, ticket market identity, no direct order submission |
| POST `/api/jev/signal` | Backend alias; browser uses GET | Same `Signal` handler → J | JSON/query parsing; explicit coin required |
| POST `/api/jev/classify-news` | Compatibility analysis helper | `ClassifyNews` → J | Read-only model decision; separate from market-news trade truth |
| POST `/api/jev/pre-trade-audit` | Compatibility helper; optional preview uses service directly | `PreTradeAudit` → J live-book audit | Positive USD size, book depth/slippage context, no signed mutation |
| POST `/api/jev/evaluate-mispricing` | Compatibility helper | `EvaluateMispricing` → J | Read-only verdict; does not place arbitrage orders |

Jev and preload route registration is conditional. The JSON inventory captures
the source registration, rather than asserting availability in every configuration.

## Shared wiring and efficiency assessment

### Market/chart ownership

Market intent is centralized through `market-session` and desired subscription
state; acknowledged subscription membership stays separate from desired intent.
The server checks the downstream session/generation before changing reference
counts. Active + watchlist + recent markets drive warm feeds; movers do not
automatically multiply book/trade subscriptions.

The market socket routes mids, complete depth/BBO snapshots, trades, candles,
wallet samples, news and liquidation frames to their canonical state owners.
Snapshot allMids and loopback heartbeats do not count as upstream freshness.
The stream epoch resets replay bookkeeping on reconnect. Book source merging
keeps freshness and deeper coverage separate. Trade flow and wallet-position
observations have independent source identity/revision/freshness contracts.

Chart history, CVD enrichment, snapshots, verification and gaps stay backend
owned. Frontend caches paint immediately but do not prove source completion.
Foreground/prefetch admission is separate; aborted selection work cannot borrow
another request's cancellation identity. Dedicated RVWAP source history stays
separate from display history and scanner preparation. Worker/render scheduling
and bounded paint caches remain the existing chart implementation.

### Account/execution ownership

The browser account epoch protects reads and local mutation completion. The
server-issued signing session protects actual dispatch, including agent keys
and funded-owner routing. Order size input is USD; exchange order/fill sizes are
coin units. Trigger protection preserves exact coin size rather than deriving it
again from a rounded trigger price. Canonical responses expose acceptance,
unknown acceptance, partial status and replacement OIDs.

The HTTP account route performs account/open-order reads concurrently. The
1.5-second burst cache avoids repeated upstream fan-out. Decorative portfolio
history is background work; optional builder states consume their own repair
owner. The runtime fence added here prevents receipt order from masquerading as
source order. Existing removed-OID tombstones, browser locks, and stream revisions
remain necessary and are not replaced by the new fence.

Unknown signed dispatch is reconciled by client ID; frontend read retries are
separate from signed mutation retries. Bot state retains its original account/key
and unresolved IDs through stop/restart; clearing the browser key does not imply
that the independent bot has stopped. Protection dispatch/persistence remains
backend owned, including restart and unknown-acceptance recovery.

### Request and rendering cost

The process-wide HTTP transport governs Hyperliquid request weight. The info
governor provides concurrency priorities; candle visible/prefetch/Jev lanes and
the store's background budget constrain their own work. These layers regulate
different resources rather than representing independent upstream quotas.
Canceled waits release capacity; transport body lifetime remains tied to the
RTT timeout. Existing malformed-response checks prevent bad HTTP 200 bodies
from entering the shared success cache.

This audit removes avoidable overlap and retry resurrection in 24h/movers,
preload, CVD, news, preview and stale result processing. It does not establish
new CPU/latency percentiles. The live probes below validate behavior, not a
controlled before/after performance benchmark.

News remains independent of order execution and scanner ranking. Provider polling,
backoff, stable IDs and retention remain server responsibilities. Browser merges
do not replace exchange risk truth. DOM profile aggregation is server-owned
and persistent; browser caches validate absolute totals/revisions and remain
disposable. Public wallet exposure is a bounded observed sample, not a census.

## Follow-up repairs and acceptance limits

These are concrete source observations or explicit validation limits, not claims
that every item caused a failure in this run.

The follow-up request expanded the repair scope to all remaining confirmed
source defects. These are now repaired:

| Area | Completed behavior |
|---|---|
| Builder positions | Read-start stamps in adapter/cache/polls; timestamped compatibility aliases; per-DEX stale rejection through stream and REST account continuity; fresh empty slices close positions. |
| Jev analysis | Current valid book before bounded five-second cache; unaged, stale, nonfinite and crossed-book fallbacks cannot establish the analysis midpoint. |
| Preview work | Explicit `advisory` / `liquidationSource` provenance and “Est. liquidation” label; known-zero collateral avoids extra account reads; unused automatic Jev audit and injection removed. Explicit audit remains available. |
| Palette persistence | Durable revision CAS with `409`; serialized slot edits, cross-tab rebase, click-time palette capture, confirmed-state preservation on failure, required initial document read before writes, and late-GET fences. |
| Duplicate tabs | Leader-only movers/24h/mispricing with public snapshot replay; initial follower callback is delivered before boot can promote its pollers; startup/resume reads use the same coordinator; handoff and unsupported-channel fallback remain explicit. |
| Bot stop | Canonical `stopping` status and `202` while cleanup is pending; start disabled during cleanup; failed stop/status reads preserve prior UI state. |
| Compatibility funding | Newest 20 hourly records; simple percentage APR (`rate × 24 × 365 × 100`); coin/request ownership before success or error paint. |
| Chart admission | Both chart and compatibility candle boundaries reject malformed coin, interval, timestamp range and DEX combinations; unknown urgency returns `400`. Supported legacy intervals remain available. |
| Cache ownership/retention | Address normalization and source ordering in account burst cache; bounded reference/VWAP and query-specific journal caches; idle empty runtime eviction with process-monotonic revisions. Unresolved orders are retained. |
| DOM header | Removed the redundant BOOK meter above Flow at the user's request. The live DOM depth stays visible; Flow/Whale coverage and lifecycle rendering remain. Unused book-balance computation and its retired tests were removed. |
| Ticket completion | Accepted previous-market responses still reconcile account orders but cannot reset the newly selected ticket/scale form. |
| Smoke lifecycle | Chart/book harness uses the shared bounded CDP session and finite HTTP/connection waits; browser disconnect no longer leaves cleanup hanging. |
| Protection fixture | Retry test waits for the asynchronous leg commit, rather than treating recorded exchange calls as completed worker state. |

Funding annualization uses the hourly settled history rate as a simple APR,
consistent with [Hyperliquid's hourly funding contract](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding).
The raw [funding-history schema](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals)
is separate from UI conventions that advertise an eight-hour rate.

Regressions cover delayed old position reads, authoritative empty closes,
parallel palette saves, cross-tab conflict rebase, stale loading during a save,
failed persistence, funding navigation/annualization, failed/pending bot stop,
public snapshot replay and initial follower orchestration, cache identity/source
order/retention, known-zero preview collateral and analysis price precedence.
The historical source diff was removed during the October 15 archive cleanup;
the audit findings and evidence remain.

Remaining limits are architectural observations or unexecuted acceptance cases,
not confirmed source defects left unrepaired:

- A 38-module frontend import cycle remains. Import/build/regression checks do
  not expose a TDZ failure; wholesale module replacement is not justified by
  that structural observation alone.
- Preview liquidation remains an estimate. A universal portfolio-risk policy
  was not specified; existing execution checks and explicit audit are retained.
- Idle runtime eviction deliberately preserves live orders/removal fences, so
  256 is a guarded empty-owner retention target rather than a hard total cap.
- Funded order placement, real partial fills, trigger fills, autonomous bot
  cancellation and protection after funded restart were not executed. Live
  smoke uses an isolated runtime without copied signing credentials or bot state.
- Short live recovery does not establish OS-sleep, overnight/calendar-boundary,
  profitability or long-session memory-soak acceptance.

## Validation record

Final results and source/artifact fingerprints are recorded in the
[companion evidence](FRONTEND_ORIGIN_WIRING_EVIDENCE_2026-10-12.json). Repository
`hyperliquid-server` and `web/dist` are rebuilt offline and signature/compression
verified. The live harness launches that release in its own credentials-free
runtime and browser profile; the existing operator process is not restarted.
Restart the normal launcher and refresh to activate all frontend/backend changes.

The record preserves intermediate failures: the original preview/Jev race
fixtures, a corrected Go scope error, outdated abort-call assertions, serial
frontend runs started before final edits, stale-mid test fixtures updated to
move their live book consistently, the asynchronous protection-test commit
race, a scanner warming threshold, an uncovered DOM observation, a chart zoom
timeout, and the legacy CDP cleanup hang. The header assertions were updated for the explicitly requested BOOK-meter
removal; live depth, Flow/Whale coverage and all other gates remain. No retained
threshold was relaxed.

Final automated checks are **1,815 frontend tests / 190 files**, the complete
Go race suite across **22 tested packages**, Go vet, **166 Python tests**, and
**12 harness tests**. **44 JavaScript and 14 Go regressions** were added across
the initial and follow-up repairs; two old tests for the removed book meter were
retired with that feature; existing lifecycle fixtures were also corrected.
The complete source manifest is checked for drift after testing and building.

The **frozen final release passed all eight live gates**: harness, readiness,
health, recovery, chart, scanner, book and unchanged artifacts. Recovery passed
**8 checks**, chart **363**, scanner **25**, and book/DOM **42**. Scanner observation
was 360 seconds plus 60 seconds in background; book observed BTC and NEAR for
60 seconds each. The two-tab probe passed all four checks: shared mover
membership, zero follower chrome requests, leader reads, and automatic polling
handoff after leader close. The initial failed two-tab probe is retained in the
evidence and led to the startup/resume coordinator repair.

Release: `main-XW5334JK.js`, `styles-CDL3EN2U.css`; **42 reachable JavaScript assets**
resolve, all **88 gzip/Brotli variants** decode exactly, and strict server
signature verification passes. Server SHA-256:
`8549be690cae71f4bcb7643220cfe66723a54573fc9e0ec80c2af7cd463129b5`.
The 685-file frozen source manifest and the live artifact manifest have no drift.
The source-only patch covers 91 changed source/support/test files (58 production
or support, 33 test files). Counts are relative to the captured baseline and
explicit saved shell/harness checkpoints.

The [final DOM screenshot](FRONTEND_ORIGIN_DOM_2026-10-12.png) shows the requested
Flow/Whale header and live DOM depth, with no redundant BOOK meter.

## Cleanup and activation

Preserved the audit, endpoint inventory, compact evidence, before/after source
patch and final DOM screenshot before removing temporary source/build copies,
raw repeated reports, the task Go cache and Vitest results. No Python
bytecode, test-storage or build-staging leftovers remained. Removed **10,075 files / 1,066,181,694 file bytes** (1,100,865,536 allocated file bytes).
Application dependencies, vendor/browser/toolchains, release artifacts, older
immutable raw assets and all operator credentials/preferences/journals/history/
profiles remain. The live harness cleaned its own runtime and browser profile.
The operator process was not restarted. **Restart the normal launcher and
refresh** to activate the rebuilt frontend/backend together.
