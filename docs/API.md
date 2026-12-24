# API Contracts

Wallet schema 2 replaces schema 1 for growth inference. Net totals include
changes below the per-wallet gross display threshold. Direction requires net
growth of at least $50K and a qualifying wallet addition; reductions cannot
produce a new opposite-side position claim. Old/missing schemas fail closed.
See [audited rules](WHALE_POSITION_AUDIT_2026-10-08.md).

## Wallet exposure and transition updates (October 9)

The market lane adds `channel: "whalePositions"` with a version-2 growth object
in `data`, scoped to the client's accepted trade coins. A process-local monotonic
`revision` orders these observations independently of trade-flow revisions.
The existing polling worker publishes the view at most once per ten seconds
after its poll tick; upstream latency and backoff can delay publication. Wallet
frames neither establish an upstream market tick nor renew trade-flow freshness.
Subscription acknowledgements also carry the full wallet view. Trade annotations
remain compact; after a full view arrives, independent frames own the browser
wallet cache for that downstream epoch. Reads require connected state, accepted
membership and the current epoch; normalization independently checks source age.

Optional `sample` version 1 carries current sampled long/short exposure, separate
exposure/comparison counts, adding/reducing counts, material opens/closes/flips,
largest qualifying addition share per side, net change excluding that addition,
actual minimum/maximum comparison spans, and all admitted wallet rows. One fresh
complete account observation can establish exposure; two time-separated fresh
observations are required for growth. Both endpoints use one fresh public-trade
price. The frontend checks the backend's sample aggregates against the wallet
list and expires exposure per wallet; invalid enrichment cannot invent exposure
or change numeric factor scoring.

Rows contain `wallet`, `status`, eligibility flags, signed `beforeSize`/`afterSize`
and actual `fromMs`/`toMs`. Missing or failed reads remain unknown. `events` retains
material adjacent-observation transitions, with stable IDs, coin, address, kind,
signed endpoints, interval and valuation-price provenance. First observations and
gaps over three minutes create no transition. Repeated/older observations create
no duplicates. History is in memory, bounded to 100 events globally over ten
minutes and 20 per market payload; FEEDS displays the newest 50 across accepted
markets. Events are observed intervals, not exact execution times or a complete
fill tape. No new account requests, signing permissions or execution actions are
added. Current account polling and 24 wallet/DEX bounds are unchanged.

## Sampled public wallet positions (October 8)

Market stream trade `_flow` metadata and cached flow acknowledgements may include
optional `whalePositionGrowth` version 2, source `hyperliquid-clearinghouse`.
It carries canonical coin, status, sampled/verified counts, four add/reduce USD
totals, signed `longNetUsd`/`shortNetUsd` across all eligible changes, adding-wallet counts, conservative verification timestamps and up to
three signed before/after wallet previews. Legacy payloads omit this field.
Only two fresh signed account-state samples establish growth; failures and
warming states do not establish zero exposure. This is a bounded public sample,
separate from authenticated account/execution streams. No new proxy allowance
or client account-polling endpoint was added. See [schema rules and bounds](WHALE_POSITION_AUDIT_2026-10-08.md).

## Runtime Paths

Frontend runtime:

- REST calls go through `web/src/services/api.js`
- account/execution realtime data uses `GET /api/trading-stream`
- market/chart realtime data uses `GET /api/market-stream`
- historical chart reads use `POST /api/chart-candles`
- multi-coin CVD alert reads use `POST /api/cvd-scan`
- client market intent is posted through `POST /api/market-subscribe`
- split-origin deploys should configure `PEZ_WEB_API_BASE_URL` and frontend `window.__PEZ_CONFIG__.apiBaseUrl` or the `pez-api-base` meta tag

Backend runtime:

- signed handlers validate the originating signing-session ID and capture the server-owned signer/funded account
- frontend-provided private keys are compatibility input only
- Hyperliquid mainnet and xyz/HIP-3 are handled by the exchange adapter

## Authentication

- The desktop server binds to `127.0.0.1` by default. To expose it intentionally, set `PEZ_BIND_ADDR` (for example `0.0.0.0`) **and** a non-empty `PEZ_API_TOKEN`; startup refuses a non-loopback bind without that token.
- `PEZ_API_TOKEN` gates the fund-moving / key / proxy / resource-control / bot-control routes. When set, those routes require `Authorization: Bearer <token>` (or `X-PEZ-Token`) and return `401` otherwise. When unset (default for local single-user use) the gate is a no-op. Protected routes include all order/key/bot routes plus `/api/hl`, `/api/chart-candles`, `/api/cvd-scan`, `/api/market-subscribe`, `/api/preload-hint`, `GET /api/bot/status`, `GET /api/has-saved-key`, `POST /api/key-address`, and `GET /metrics`.
- Health/readiness (`/health`, `/healthz`, `/readyz`) and ordinary market-read routes stay open so the page can load before a token exists. Identity and Prometheus must not leak on a bound interface when the token is set.
- CORS `Access-Control-Allow-Methods` is `GET, POST, PUT, OPTIONS` (PUT is required for `/api/color-palette-templates`). The HTTP server sets `ReadHeaderTimeout` 10s and `IdleTimeout` 120s; Gin `SetTrustedProxies(nil)`. `Strict-Transport-Security` is sent only on TLS requests.
- The frontend attaches the token in `api.js` `apiPost` and legacy `bot.js`; the token is read from `window.__PEZ_CONFIG__.apiToken` or `localStorage['pez.apiToken']`. A `401` prompts for the token once and never auto-retries a mutating request.
- When `PEZ_API_TOKEN` is configured, both WebSocket handshakes require it too. Browsers send a base64url-encoded token in the `pez-token.<value>` WebSocket subprotocol (never in the URL); origin-less tooling may use `Authorization: Bearer <token>`. All WebSocket endpoints are also constrained by `PEZ_ALLOWED_ORIGINS`: an unset list permits same-origin browser handshakes and local origin-less tooling; a configured list requires a matching non-empty browser origin.
- The trading stream requires an `account` query parameter and is scoped to that exact normalized address. If a signing session is active, a different requested account is rejected. Account-targeted broadcasts never treat an empty account as a wildcard.
- HTTP middleware rejects state-changing requests with untrusted or `null` Origin before side effects, including simple POST bodies. Same-origin loopback and explicitly configured origins are allowed; origin-less CLI requests still require the token when configured. CORS read visibility and token authentication remain separate contracts.
- Every protected mutating/fund-moving route outcome is audit-logged as one structured `slog` line (route, method, status, duration — never request bodies, which can carry key material). High-volume read routes (`/api/hl`, chart/radar candles, and CVD scan) are represented by metrics instead of one INFO line per request. Signed execution routes validate and capture a server-owned signing-session snapshot; raw input is accepted only for session establishment and read-only proposed-key address derivation (the frontend sends the `__AUTO__` sentinel).

## Identity, network, and journal contracts (September 28 repair)

`POST /api/key-address` derives an address from a proposed key without installing it; `__AUTO__` uses the managed key. `POST /api/set-key` validates exact normalized 64-hex/nonzero/in-range scalar and an optional funded account address before replacing the session. Invalid replacement returns 400 and preserves the prior identity. Omitting the account derives the new signer rather than reusing an old funded address. An API wallet may provide its approved funded account explicitly. Success returns
`signingSessionId` alongside `accountAddress`. Every activation creates a new opaque
ID, including switching away and back to the same account; clear invalidates it.

Every signed order, cancel, modify, trigger, position close, TWAP, leverage,
isolated-margin, scheduled-cancel, and bot-control request requires
`X-PEZ-Session: <signingSessionId>` and `X-PEZ-Account: <funded account>`.
This requirement also applies on localhost when `PEZ_API_TOKEN` is unset. Missing,
mismatched, or stale identity returns **409 before exchange dispatch**. API-token
authentication remains independent. The captured signer/owner is immutable through
execution, publication, runtime reconciliation, and rate limiting. Browser retries
reuse their originating session. Autonomous bots retain their captured funded
owner through placement and stop cleanup after a browser account switch.

`POST /api/account`, `/api/fills`, and `/api/active-asset-data` support mainnet reads only: explicit `testnet:true` or `mainnet:false` returns 400. Omitted network keeps the existing mainnet default. Signed adapter flags retain their existing contract; the frontend has no testnet account session.

`POST /api/clear-key` clears the runtime browser/key/stream session. It does not delete an environment/file credential or implicitly stop an autonomous bot. Unknown bot/protection execution remains durable and must be reconciled before replacement. A stopping bot reports not running while unresolved ownership remains retained.

Execution journal schema 2 includes `sizeUnit`, `phase`, and `quotedSlippageBps`. Successful placement volume uses USD notional directly. Unversioned ambiguous sizes are excluded from that aggregate and counted in `legacyAmbiguousEntries`. Average realized slippage accepts explicit fill-phase records only; no live fill-slippage collector is introduced here. Current and one archive file are bounded at 64 MiB each, and write failures are observable.

The method-aware authorization/browser-test inventory is `internal/middleware/api-route-policy.json`. Its public JSON is also served at `/internal/middleware/api-route-policy.json` for the unbundled module fallback; the rest of the internal source tree is not served.

## Market-wide liquidations feed

**Repository-wide contract:** Bybit is strictly for liquidations and
liquidation-related processing. This includes recording/display and
liquidation aggregates or context; it excludes general prices, candles, books,
trade/whale flow, CVD, volume profiles, funding, positions and execution data.
Bybit event prices must never seed a general market-price cache or fallback.
See [the architecture source boundary](ARCHITECTURE.md#bybit-source-boundary).

The backend runs the market-wide liquidation feed (Bybit `allLiquidation.*`
plus QuickNode HyperCore fills when `HL_QUICKNODE_WS` is configured) and
broadcasts normalized events on one `liquidations` channel. Events preserve `venue`, `originalSymbol`, `priceKind`, and `priceComparable`. Bybit prices are bankruptcy prices; SPY/QQQ aliases set comparability false, retaining USD context while excluding those ETF prices from index chart levels. There is no
frontend source selection, and each source applies the configured
`HL_QUICKNODE_MIN_NOTIONAL` USD floor.

Price comparability is a scale check, not evidence of execution at that price.
Bybit documents `p` as a bankruptcy price in its
[all-liquidation schema](https://bybit-exchange.github.io/docs/v5/websocket/public/all-liquidation).
The scanner requires native execution provenance for price-rejection evidence:
explicit non-Hyperliquid venues, bankruptcy price kinds and incomparable prices
are excluded from its sweep gate. Bybit liquidation totals, forced side and
burst/squeeze context remain available. QuickNode liquidation-tagged fills are
stamped `venue: hyperliquid`, `priceKind: execution` using their actual fill
price. Untagged legacy native records remain supported. See the
[October 13 repair](SCANNER_REPAIR_2026-10-13.md).

Before each Bybit connection, the backend fetches every paginated linear
instrument page, keeps only instruments whose current status is `Trading`, and
intersects that set with the canonical Hyperliquid/HIP-3 universe and maintained
aliases. Topics are sorted, deduplicated, and subscribed in deterministic
10-topic batches. Every batch carries a unique `req_id`; the feed is not ready
until every acknowledgement succeeds. A missing, unknown, or rejected
acknowledgement tears down the socket, refreshes instruments, and retries.
Instrument eligibility is refreshed through a graceful reconnect every six
hours. Bybit's `S` field is the liquidated position side and is flipped to the
app's forced-order-side convention before broadcast. xyz markets that do not
have a real Bybit linear instrument are skipped.

- `HL_QUICKNODE_WS` — A QuickNode HyperCore `/hypercore/ws` endpoint (incl. token). When set, the backend subscribes to the QuickNode node-fills stream as an additional liquidation source (HL-native ground truth via the fills' `liquidation` tag). The public Hyperliquid `trades` feed carries no liquidation tag, so HL-native market-wide truth needs this node fills stream. No frontend flag is exposed.
- `HL_QUICKNODE_MIN_NOTIONAL` — USD floor applied to every market-wide source to drop dust liquidations (default `10000`).

## Market mispricing (closed-session HL close deviation)

`GET /api/stock-mispricing` keeps its historical path for compatibility. It scans the exact supported non-24/7 product registry on the **xyz HIP-3 dex only** (other builder dexs are not loaded as markets) and compares each closed market's current Hyperliquid mark with the Hyperliquid 1-minute close at the underlying venue's latest completed close:

`deviationPct = (markPx - closePx) / closePx × 100`

- **Close reference:** `closePx` is the latest valid Hyperliquid 1m candle ending at or before `sessionCloseMs`. A post-close candle is never accepted as a fallback. This is a Hyperliquid candle reference, not an external official-close feed.
- **Closed sessions only:** an entry is omitted while its underlying venue is open. Session classification uses IANA time zones, weekends, ordered cash windows (including TSE/HKEX/SSE lunch intervals), CME/ICE maintenance, split KRX futures windows, continuous-week FX hours, and maintained closure/early-close tables. Dates outside maintained coverage fail closed and do not enter the scanner. Product-specific futures holiday schedules are also conservatively excluded instead of being guessed from one generic early-close time.
- **Exact product eligibility:** a full canonical ID such as `xyz:AVGO` must exist in `mispricingInstruments`; a familiar bare ticker on another DEX does not inherit that registration. Non-`xyz` builder markets are never registered. Crypto and unknown listings are omitted until their actual session is verified and registered. `make mispricing-audit` performs a read-only comparison between the checked-in active-universe fixture and Hyperliquid's current `xyz` metadata.
- **Renderable and liquid only:** the canonical coin must exist in the production metadata cache and have valid leverage/precision metadata. It must also clear the shared notional-OI and 24h-volume floors (`PEZ_MIN_TICKER_OI`, default $3M; `PEZ_MIN_TICKER_VOL`, default $1M). The same liquidity definition gates `/api/market-movers`.
- **Non-blocking resolution:** candidate discovery does not depend on reference availability. Endpoint requests serve resolved rows immediately and single-flight missing `(coin, sessionCloseMs)` references in the background. Resolution is capped at three jobs, uses the candle store's shared budgeted/serialized background lane, and retries failures only after a five-minute cooldown. A new session-close key cannot reuse the prior close. One failed DEX/reference does not suppress healthy rows.
- **Observation age:** `asOfMs` retains the exchange adapter’s `_sourceAsOfMs` when a cached mark is served. Malformed or future source timestamps are omitted; a successful handler call cannot refresh an old mark’s observation time.
- **UI cadence:** the primary tab begins polling after 15s and refreshes every 15s. The browser recomputes against `allMids[coin]`, falling back to `markPx`, and animation-frame-batches mid-driven renders. It displays only `|deviation| ≥ 1%`, live-sorted by absolute magnitude. The tooltip shows session-close price → current HL price plus DEX, exchange, and closed-session state.

Each row is `{coin, dex, exchange, sessionState, sessionCloseMs, asOfMs, markPx, closePx, deviationPct, jevVerdict?, jevConfidence?, jevAction?}`. When Jev is available and deviation $|deviationPct| \ge 0.20\%$, the row is automatically evaluated to distinguish mean-reverting basis noise (`fade_arbitrage`) from informed off-hours macro repricing (`stand_aside`).

Calendar maintenance sources: [Nasdaq US trading calendar](https://www.nasdaqtrader.com/trader.aspx?id=Calendar), [JPX market holidays](https://www.jpx.co.jp/english/corporate/about-jpx/calendar/), [HKEX calendars](https://www.hkex.com.hk/News/HKEX-Calendar), [SSE closures](https://www.sse.com.cn/disclosure/announcement/general/c/c_20251222_10802507.shtml), [KRX holiday rules](https://global.krx.co.kr/contents/GLB/06/0602/0602010201/GLB0602010201T1.jsp), and [CME holiday hours](https://www.cmegroup.com/trading-hours.html).

## Endpoint Set

| Method | Endpoint | Use |
|------|---------|-----|
| `GET` | `/api/color-palette-templates` | Load four durable Colors popover templates from disk (`data/color-palette-templates.json`); survives browser cache clears |
| `PUT` | `/api/color-palette-templates` | Replace the four template slots (token-protected when `PEZ_API_TOKEN` is set) |
| `GET` | `/healthz` | Liveness probe |
| `GET` | `/readyz` | Readiness probe; `503` until the default-chart admit set is history-ready (pinned/liquid universe × `4h` + CVD sources, coverage to `ReachableLookbackMs` / Hyperliquid's 5000-candle retention). Other startup timeframes hydrate after admission. `/healthz` is available earlier, including during snapshot restore. Payload reports Bybit liquidation transport/topic status without making that feed a gate |
| `GET` | `/health` | Detailed health probe (readiness/API/stream/market-ws/Bybit liquidation status); the upstream API result is cached for 10s so monitoring cannot amplify `/info` load |
| `GET` | `/metrics` | Prometheus metrics (Go/process defaults + `pez_*` app series: route latency, candle serving/budget, upstream limits, market subscriptions, and requested/subscribed/rejected liquidation topics). Token-gated when `PEZ_API_TOKEN` is set |
| `GET` | `/api/coin-meta` | Cached coin metadata (decimals, tick, max leverage) |
| `GET` | `/api/24h-changes` | Per-coin trading-trigger snapshots for native + xyz contexts. Each value is `{asOfMs, change, dayNtlVlm?, oi?, funding?, markPx?, ath?, atl?}` (`change` is a `%.2f` string percent; `oi` is notional USD; `funding` is percent points). `asOfMs` is the successful upstream context observation time in Unix milliseconds, retained on cached reads/failures; `0` means an invalid/unknown observation. Legacy clients that only need the percent can read `entry.change`. |
| `GET` | `/api/market-movers` | Backend-ranked `{gainers, losers}` rows (high-OI cohort, change-sorted) for the topbar; each entry is `{coin, change, oi}` |
| `GET` | `/api/stock-mispricing` | exact-registry, renderable, liquid non-24/7 markets across registered DEXes, closed-session only, with non-blocking HL 1m session-close references; each entry is `{coin, dex, exchange, sessionState, sessionCloseMs, asOfMs, markPx, closePx, deviationPct}` |
| `GET` | `/api/news-config` | Enabled news providers and per-source health |
| `GET` | `/api/news` | Read-only news snapshot; the browser merges global and per-coin items into one chronological feed |
| `GET` | `/api/has-saved-key` | Whether a backend signing key is loaded (token-gated when `PEZ_API_TOKEN` is set) |
| `GET` | `/api/trading-stream` | Isolated account/order/fill/TWAP/bot WebSocket |
| `GET` | `/api/market-stream` | Isolated mids/book/trade/candle/liquidation WebSocket |
| `POST` | `/api/chart-candles` | Backend-owned visible/prefetch chart candle reads |
| `POST` | `/api/cvd-scan` | Backend-owned compact CVD alert read model. Accepts `{coins:[...]}` (maximum 40 per request) and returns 1h OHLCV-proxy oscillator readings with explicit finalization/source provenance and an optional closed-history weekly companion |
| `POST` | `/api/market-subscribe` | Client-scoped market subscription intent; may shed background symbols under upstream capacity pressure |
| `GET` | `/api/dom-profile` | Incremental DOM profile trade snapshot since `{profileId, revision}` for a given `coin` |
| `POST` | `/api/dom-profile/reset` | Reset DOM trade volume accumulator and profile baseline for a `{coin, profileId}` |
| `GET` | `/api/dom-profile/reset-policy` | Read the universal UTC profile/whale reset schedule |
| `POST` | `/api/dom-profile/reset-policy` | Persist `{mode, revision}` for all markets; weekly Monday 00:00 UTC by default |
| `POST` | `/api/preload-hint` | Primary tab posts its watchlist (`{watchlist:[...]}`) so the warm coordinator keeps those charts warm; coins are validated against the loaded perp universe, capped, and TTL-aged |
| `POST` | `/api/account` | Enriched account payload `{ state, orders }` |
| `POST` | `/api/set-key` | Cache backend signing key, start user WS |
| `POST` | `/api/clear-key` | Clear backend key/session |
| `POST` | `/api/key-address` | Derive address from key (token-gated when `PEZ_API_TOKEN` is set) |
| `POST` | `/api/hl` | First-party Hyperliquid `/info` proxy. Allowlisted types only: `metaAndAssetCtxs`, `fundingHistory`, `allMids`, `l2Book`, `meta` (plus `candleSnapshot`, which is redirected to the chart-candle passthrough). `userRole`, `userFills*`, `historicalOrders`, and other high-weight types return `400` |
| `POST` | `/api/order` | Single order |
| `POST` | `/api/bulk-orders` | Batch orders |
| `POST` | `/api/scale-preview` | Scale ladder preview; rejects when the coin tick is unknown rather than guessing |
| `POST` | `/api/order-preview` | Advisory margin/liquidation estimate; uses supplied collateral metrics including zero; explicit Jev audit has its own route |
| `POST` | `/api/cancel-order` | Cancel one order |
| `POST` | `/api/bulk-cancel` | Cancel multiple orders; reports `partial` + `cancelledOids` for backend-confirmed oids only. Missing per-oid venue statuses are nacked, not treated as success |
| `POST` | `/api/cancel-by-cloid` | Cancel by client order id |
| `POST` | `/api/close-position` | Partial/full position close (IOC). App clients send optional signed `positionSzi` to avoid a redundant direction lookup (`positionSize` remains the absolute compatibility field); fractional size is floored to venue precision and can still be rejected when the resulting reduce-only notional is below Hyperliquid's $10 minimum. Success returns `{status, requestedSzCoin, filledSzCoin, avgPx?, residualSzCoin?, partial?, cloid?}` so an IoC shortfall under the ±1% slippage bound is visible (`partial:true` when filled is under 97% of requested coin size) |
| `POST` | `/api/trigger-order` | TP/SL reduce-only trigger. A single leg uses `grouping=na`. Entry-attached TP+SL is one `positionTpsl` action so Hyperliquid sibling-cancels the other leg. Market triggers (`isMarket:true`) set wire `p` to the official ±1% slippage IOC price, not the trigger itself |
| `POST` | `/api/modify-order` | Modify order (limit or TP/SL trigger); returns replacement `oid`. Trigger modifies send `LimitPx` from `triggerExecPrice` and the trigger wire type from the trigger itself |
| `POST` | `/api/bulk-modify-orders` | Modify multiple orders; returns replacement `oids` |
| `POST` | `/api/schedule-cancel` | Dead-man's-switch schedule cancel; a supplied `time` must be at least 5 seconds in the future or returns 400. UI delays require 10 seconds of headroom. Canceling the prompt makes no request; explicitly empty input removes a schedule. Earlier manual runs observed an exchange volume-eligibility rejection; exchange errors remain authoritative |
| `POST` | `/api/set-leverage` | Requires coin and positive integer leverage (400 on invalid input); exchange enforces instrument-specific limits. Optional `isCross` follows official `updateLeverage`. Omitted `isCross` is `false` on builder/HIP-3 coins (typically isolated-only) and `true` on standard perps. Failed leverage/schedule service calls log error reasons without request keys |
| `POST` | `/api/update-isolated-margin` | Isolated margin update. Client `ntli` is a signed **USD** delta (positive add, negative remove). The backend converts it with the official 6-decimal integer (`1 USD = 1_000_000`) and always sends `isBuy: true` until hedge mode exists |
| `POST` | `/api/twap-order` | Place TWAP |
| `POST` | `/api/twap-cancel` | Cancel TWAP |
| `POST` | `/api/fills` | Fill history |
| `GET` | `/api/journal/executions` | Immutable execution journal query (filtered by coin/action, paginated) |
| `GET` | `/api/journal/summary` | Aggregate execution journal statistics (fill rate, slippage bps, latency ms) |
| `POST` | `/api/active-asset-data` | Active asset data |
| `POST` | `/api/l2-snapshot` | L2 snapshot |
| `GET` | `/api/bot/status` | Backend bot status/logs (token-gated when `PEZ_API_TOKEN` is set) |
| `POST` | `/api/bot/start` | Start backend bot |
| `POST` | `/api/bot/stop` | Stop backend bot; canonical status, `202` while cleanup remains pending |
| `GET` | `/api/jev/status` | Copilot System One availability and model identity |
| `POST` | `/api/jev/analyze` | Copilot live orderbook and macro momentum analysis with dynamic visibility ladder |
| `GET`/`POST` | `/api/jev/signal` | Real-time multi-timeframe trade signal generation with visibility ladder, Schmitt trigger, Gates 1–7, and subgoal deduplication |
| `POST` | `/api/jev/classify-news` | Copilot semantic news and catalyst classification |
| `POST` | `/api/jev/pre-trade-audit` | Copilot programmable permissions pre-trade audit (`allow`, `ask`, `deny`) |
| `GET` | `/api/research/*` | Read-only Research Lab views (status, activity, hypotheses, experiments, findings, model-evaluations, performance, paper-trading, data-sources, resources); see [RESEARCH_LAB.md](RESEARCH_LAB.md) |
| `POST` | `/api/jev/evaluate-mispricing` | Copilot synthetic equity / HIP-3 basis dislocation audit |

Removed compatibility operations return `404`: the former multiplexed
`GET /api/account-stream` has been replaced by the two scoped WebSockets, and
the former no-op `POST /api/news-config` and scanner capture
`POST /api/scanner-observations` have been removed. The saved scanner JSONL file
was also deleted; execution-journal routes remain active. News providers are
configured through server environment variables and remain readable through
`GET /api/news-config`.

## Important Payload Notes

### Chart candles

`POST /api/chart-candles` accepts `{coin, interval, startTime, endTime, dex?, urgency?}`. Both this route and `/api/hl` candle reads validate symbol shape, the supported interval set, integer nonnegative ordered ranges, and a supplied DEX matching the symbol. Unknown urgency returns `400` before admission. Supported intervals are `1m, 3m, 5m, 15m, 30m, 1h, 2h, 4h, 8h, 12h, 1d, 3d, 1w, 1M`. `urgency` is `visible` by default; `prefetch` uses the isolated one-wide background lane. `hydrate` is store-only and non-blocking: a safe covered series returns `200` with the candle array and `X-PEZ-Candle-Store: 1`; a miss returns `202 {"status":"warming"}` plus `Retry-After: 1` after starting/joining the budget-paced background warm. With `PEZ_CANDLE_PRELOAD=0` it is an intentional `204` no-op. It never falls through to an interactive upstream passthrough. Candle arrays may include `cvdDelta` on every bucket the backend's health-gated 5m/30m composite can verify.

Successful candle arrays negotiate `gzip` through `Accept-Encoding`, set `Vary: Accept-Encoding`, and preserve exact decoded JSON bytes and candle-provenance headers. Responses below 1 KiB normally stay uncompressed. Encoding quality preferences are honored; a request forbidding both supported encodings returns `406`. This applies to covered store reads, upstream passthrough and hydrate hits. WebSocket frames and private account responses use their own paths.

`POST /api/preload-hint` returns both `accepted` and the exact ordered `acceptedCoins` subset. Browsers must use `acceptedCoins`, rather than assuming the first `accepted` inputs survived validation and the process-wide 50-coin cap, when scheduling watchlist hydration.

Startup selects curated pinned markets plus the most liquid markets under the configured OI threshold/cap. The listener exposes liveness while snapshot restore and verification run; `/readyz` opens after each default `4h` chart and its declared CVD sources meet the reachable display-history requirements. Remaining startup timeframes and deep history warm afterward. This applies equally to standard and builder-dex (`xyz:*`) markets while deliberately excluding the illiquid long tail from the startup barrier. A connected CVD-enabled chart also holds client refs for its primary interval and declared sources outside the 64 cache-owned feed cap. Nil values remain valid only outside source retention/coverage or across a runtime unverified gap, and mean that the renderer must use directional per-bar fallback.

For a market outside the startup set, the first visible request never waits on
the background warm queue: it uses the protected passthrough lane, folds that
response into the store, registers the series for live updates, and starts a
single-flighted full-lookback warm. Declared 5m/30m sources warm automatically
and the active series receives coordinator priority. The first price chart is
therefore normally one upstream round trip, but it may be head-truncated at the
exchange's 5,000-candle response cap and may initially omit `cvdDelta` until the
background chunks and source histories finish. The frontend requests the same
indicator-stable reachable window as the store (`190d` display, clamped to the
5,000-bar cap per interval), extends only if that snapshot is still short, and
retries missing CVD on bounded backoff; subsequent covered reads are memory hits.

**Timeouts and client retries (September 28, 2026):** candle passthroughs
have a **two-minute parent request budget** including admission/limiter wait.
The **25s transport RTT timeout starts after rate-limit admission** and remains
active through response-body close; it is not `http.Client.Timeout`. General
metadata/probe RTT uses 10s. A local scheduling hint is not a whole-request
deadline. Hard timeouts and upstream errors still schedule
background warm so a retry can hit the store. The browser posts through the
same transient-retry ladder as `/api/hl` (429/500/502/504/deadline); intentional
cancels on coin/timeframe switch (abort / 499 / 504 `request canceled`) are
silent and not retried. A blank active chart self-heals on 1s/2s/5s/10s after
throttle or timeout. Builder perps send `dex` for any well-formed
`<dex>:<symbol>` id, not only the legacy `xyz:` prefix.

### CVD scans

`POST /api/cvd-scan` accepts `{coins:[...]}` with at most 40 unique normalized coin keys. It returns `{readings, asOf, requested, errors}`, where each reading contains `{coin, barTime, value, finalized, verifiedThroughMs, sourceRevision, deltaMethod, enrichmentCoverage, resultId, computedAtMs}` for the latest closed 1h bar. Eligible readings may also contain `weeklyCvd: {weekStartMs, currentCvd, previousCvd, previousClose, currentPrice, priceChangeWowPct, isBullDiv, isBearDiv, trend}`. The weekly companion requires gap-free store coverage spanning the prior Monday UTC week, bars near both ends of that week, and at least one current-week closed bar. `weekStartMs` lets clients reject a companion from the wrong week. The volume delta values are OHLCV-derived estimates, not signed taker flow; clients refresh the price-dependent comparison using the current market price. Closed cache reads carry existing REST proof independently of live-tail age; an unverified closed bar remains provisional while suffix verification runs. The frontend keeps the previous finalized bar until a newer reading is finalized, subject to its three-hour age limit. Per-coin store/upstream failures are omitted from `readings` and counted in `errors`; an empty input returns an empty reading set. The frontend scans the qualified scanner universe plus movers and watchlist, de-duplicates the union, and sends sets larger than 40 as sequential batches. It never raises the server limit or overlaps timer-driven scan passes. See [the provenance contract](#scanner-candle-and-cvd-provenance-september-28-2026) for method disclosure and finalization rules.

`resultId` is a 64-character lowercase SHA-256 identity of the complete published
reading, excluding `resultId` itself and `computedAtMs`. It versions derived
oscillator/weekly/method/coverage changes that can arise from independently
repaired 5m/30m sources while the 1h `sourceRevision` is unchanged.
`computedAtMs` is server epoch milliseconds captured at the start of that coin's
computation, before dependency reads; it orders observations, not bar age or
REST finalization. The browser accepts a distinct same-bar derived result only
with later computation time and no older known source revision. An unchanged
result advances the ordering watermark. Equal-millisecond results wait for a
later poll; stale responses and same-bar versioned-to-legacy downgrades are
ignored. Legacy readings retain the previous source-revision merge rules.
Scanner correction and alert hysteresis are separate: historical same-bar
repairs refresh scanner evidence without rearming or replaying an alert.
Values outside the normalized `[-1, 1]` range are rejected.

The oscillator sign is **price minus scaled CVD**, not the sign of signed volume
delta. Its existing closed-bar formula uses the preceding bar and remains
unchanged. An oscillator-only reversal/follow-through hypothesis stays WATCH;
a matching weekly OHLCV-delta divergence has a separate `weekly-cvd-candidate`
evidence kind. Neither estimates signed taker flow.

### Orders

`POST /api/order` and each status in `POST /api/bulk-orders` return the
normalized envelope:

```json
{
  "accepted": true,
  "oid": 123456789,
  "cloid": "0x0123456789abcdef0123456789abcdef",
  "filled": { "avgPx": "65000", "totalSz": "0.001", "oid": 123456789 },
  "latencyMs": 820
}
```

`cloid` is always the 128-bit hex client order id submitted on the wire. When the
request omits `cloid`, the backend generates one before signing and echoes it
here so clients can reconcile or call `/api/cancel-by-cloid` without guessing.
Caller-supplied valid cloids are preserved. On exchange rejection the envelope
still includes the attempted `cloid` when one was assigned.

A transport/`http 429`/`5xx` failure that cannot prove the venue rejected the
action returns `accepted:false` with `ambiguous:true`. Clients must not retry
that round-trip with a new cloid; poll order status instead. Explicit venue
rejects (`Order must have minimum value of $10.`, etc.) are not ambiguous.

Place/Bulk that would open below Hyperliquid's $10 minimum notional are rejected
locally. The backend does not silently size the order up to the floor.

Frontend order `sz` is USD notional.

```json
{
  "coin": "BTC",
  "isBuy": true,
  "sz": 250,
  "limitPx": 65000,
  "reduceOnly": false,
  "mainnet": true
}
```

Backend converts notional to exchange coin size. Hyperliquid open-order `sz` values are coin amount, so UI display must compute:

```text
sizeUsd = sz * displayPrice
```

Public `/api/order` requests require `orderType: "limit"` or `"market"`; every
`/api/bulk-orders` entry requires the same explicit intent. Limit orders require
a finite, positive `limitPx`, including after frontend tick rounding. Market
orders require `limitPx: 0` and submit a direction-bounded IOC market order. Standard and builder-perp execution preserve `reduceOnly` exactly as
provided: `true` may only reduce an existing position, while `false` may open
or increase one. The backend does not infer or rewrite that flag. In
Hyperliquid's exchange schema, reduce-only (`r`) is an independent order field;
IOC is only the time-in-force inside the limit-order type.

For TP/SL orders, display/chart price should prefer trigger price:

- `triggerPx`
- `triggerPrice`
- `stopPx`
- `stopPrice`
- nested `orderType.trigger.triggerPx`

TP/SL identity may come from:

- `tpsl`
- nested trigger `tpsl`
- `orderType`
- `triggerCondition`

Note: Hyperliquid's stop-loss `orderType` text is `"Stop Market"` / `"Stop Limit"` —
the string "stop loss" never appears, so classifiers must match a standalone
`stop` (after checking take-profit).

### Modify (chart drag)

A Hyperliquid modify is **cancel + replace**: the resting order comes back under
a new `oid`. `/api/modify-order` returns it (`{"status":"ok","oid":<new>}`;
`/api/bulk-modify-orders` returns `"oids"` aligned with the request). Clients
re-key optimistic state to the replacement oid immediately — waiting for the
next account snapshot leaves a ghost order at the old price, which on HIP-3
dexes (slow/partial user-stream coverage) made chart drags flicker.

`/api/modify-order` also natively moves TP/SL triggers (one atomic exchange
action — no cancel-then-place window) when trigger fields are present:

```json
{
  "coin": "BTC",
  "oid": 123,
  "isBuy": false,
  "sz": 0.00032,
  "limitPx": 58000,
  "triggerPx": 58000,
  "isMarket": true,
  "tpsl": "sl",
  "reduceOnly": true,
  "mainnet": true
}
```

Modify `sz` is **coin units** (unlike `/api/order`'s USD notional) — it passes
through unchanged. Trigger modifies are forced reduce-only.

### TWAP

`POST /api/twap-order` request:

```json
{
  "coin": "BTC",
  "isBuy": true,
  "sz": 250,
  "limitPx": 0,
  "minutes": 30,
  "randomize": false,
  "reduceOnly": false,
  "mainnet": true
}
```

Sizes are USD notional. Duration is an integer from 5 to 1,440 minutes.
The ticket applies the same entry/reduction risk check before TWAP dispatch.
A bounded reduction is sent reduce-only.

The backend wraps the signed exchange envelope once; the frontend accepts that
full envelope and the legacy flattened form. The full HTTP response id is at:

```text
response.response.data.status.running.twapId
```

Placement requires a positive safe-integer id. Cancellation requires the
exchange status `success`; missing/unknown status retains local ownership.
Nested `data.status.error` is a rejection, even when outer status is `ok`.

`POST /api/twap-cancel` requires:

```json
{ "coin": "BTC", "twapId": 123456, "mainnet": true }
```

### Wallet And HIP-3

Builder-perp trading is handled inline by the exchange adapter during order placement
(wallet-existence validation, venue metadata, encoded asset routing, and signing; see
`internal/infrastructure/exchange/hyperliquid_execution_hip3.go` and `WarmUpForKey`).
The server detects and reports account abstraction mode but never changes it;
mode changes belong in the user's Hyperliquid account settings.
There are no standalone wallet-onboarding / dex-abstraction REST endpoints — the
former `/api/check-wallet-initialized`, `/api/approve-agent`,
`/api/dex-abstraction-status`, and `/api/set-dex-abstraction` routes were unused and
removed. A wallet that has never been funded still surfaces the upstream
`User or API Wallet ... does not exist` error; the fix is to deposit USDC on
Hyperliquid.

## WebSocket Contract

The application uses two independent data planes. `GET /api/trading-stream`
delivers account and execution events; `GET /api/market-stream` delivers market
and chart events. Each owns its own queue, sequence counter, heartbeat and
reconnect lifecycle. There is no multiplexed compatibility stream.
`{type:"heartbeat"}` keeps the local socket alive and is **not** market data.
`{type:"upstream","connected":true|false}` reports the backend's Hyperliquid
market socket. Chrome Live requires that upstream plus an allMids/book/trades/candle
tick within 15s.

Query params:

- `account`: required exact active wallet address for the trading stream; omitted for the market stream
- `clientId`: stable per-tab client id (market stream only)

When `PEZ_API_TOKEN` is non-empty, the handshake must carry the authenticated
subprotocol described above. The token is deliberately absent from query
strings, browser history, proxy access logs, and reconnect URLs.

On market-stream connect the server immediately pushes:

1. an `allMids` message built from the server-side BBO cache (only entries
   fresher than 60s **and** only while the upstream Hyperliquid market socket
   is connected — timestamps are `UnixMilli`, never monotonic `time.Since`.
   After a server wake, pre-sleep prices are excluded and arrive when the
   upstream stream recovers), so prices paint without waiting for the next
   upstream mids push. If upstream is down the snapshot is empty even though
   the local `/api/market-stream` is connected. Connect-time BBO frames set
   `data.snapshot: true` so the browser paints prices without treating them as
   a live tick.
On trading-stream connect the server pushes:

1. `{"type":"initialState","channel":"webData2"}` with orders (runtime
   snapshot, REST fallback), `orderRevision`, `ordersFresh`, and account state
   (positions/margin/withdrawable/spot/risk) when an account is resolvable
2. `botStatus` when a bot session is running for the connecting account

Account channels (browser-facing labels):

- `webData2` — the backend subscribes upstream to Hyperliquid's `webData2` feed
  (main-dex clearinghouseState + openOrders). Do NOT subscribe `webData3`: probed
  live (June 2026), it returns only account meta (`userState`) and per-dex
  skeletons (`perpDexStates`) with no clearinghouse/positions/orders data. The
  `dex` param on `webData2` subscriptions is silently ignored (main-dex only).
- `xyzPositions` — compatibility alias for xyz position repairs. New code
  should consume `builderPositions`.
- `builderPositions` — generic additive builder-dex repair channel with
  `{dex, assetPositions, asOf, fresh}`. `asOf` is the REST read start or official
  stream receipt time. The frontend rejects older stamps and replaces only that
  dex's slice, including authoritative empty closes. `xyzPositions` carries the
  same stamp and freshness so its compatibility delivery cannot bypass ordering.
- `orderUpdates`
- `userFills`
- `twapStates`
- `botStatus`

Market channels:

- `allMids` — the backend subscribes to the default feed and one feed for each
  dex discovered from `perpDexs` (keys remain dex-qualified). Builder mids keep the
  frontend price-age guard satisfied (market entries on thin xyz markets were
  previously blocked as "stale") and prime the adapter's hip3 mid cache so
  xyz order placement skips the metaAndAssetCtxs fetch on the hot path
- `l2Book`
- `candle`
- `trades`
- `bbo`
- `activeAssetCtx`

Rules:

- enriched account snapshots add `accountMode`, `accountModeSource`,
  `riskSummaryFresh`, and `builderDexStates`; existing fields remain unchanged

- `allMids` is broad fan-out
- subscription-bound market channels are scoped by `clientId` intent
- payloads include lane-local `eventId` values for frontend dedupe; market
  volume cannot advance the trading sequence
- one broadcast shares its lane-local `eventId` and immutable encoded bytes
  across recipients; targeted snapshots allocate their own ID, and browser
  dedupe remains scoped to each socket lifetime
- stalled downstream clients are disconnected instead of blocking relay writes
- handshake origin is validated against `PEZ_ALLOWED_ORIGINS` (empty list preserves same-origin/localhost)
- TP/SL attach failures publish `protectionError`; a failure is retried
  automatically, not left silent or lost (see below)
- Builder-perp state does not arrive completely via the upstream user stream
  (`webData2` is main-dex only). Both ends treat snapshot absence as unknown,
  not closed/cancelled. The generic repair poll is authoritative per dex;
  legacy xyz preservation remains until its compatibility alias is retired.
- A builder execution can emit both `orderUpdates` and `userFills`. These
  browser-facing events are still delivered independently, but their internal
  targeted state repair is coalesced per `account|dex`: a 75ms burst window
  produces one fetch, and an event received during that fetch permits only one
  follow-up. The fetch is asynchronous and has a 3s deadline, so reconciliation
  cannot hold the signed-action response, either downstream stream, or chart
  history reads. This is an internal scheduling guarantee; payloads and event
  ordering on this API are unchanged.
- order snapshots come from `frontendOpenOrders` (both dexes), never plain
  `openOrders`, so `reduceOnly`/`orderType`/`triggerPx` are always present. A failed
  supported venue returns an incomplete-snapshot error; no partial list replaces
  the cache/runtime. HTTP fallback retains last-known orders with stale metadata,
  and failed initial stream reads are not marked fresh. Canonical aggregate orders,
  revision, and freshness structurally replace upstream fields without duplicate keys.
- initial and refresh account timestamps describe request start. Older initial
  hydration cannot supersede a newer execution refresh. Refresh workers consume
  dirtiness or retire their running state under the same mutex.
- a stream-health watchdog logs a WARNING if the user stream delivers no
  account state (`clearinghouseState`) for 5 minutes during an active
  session — Hyperliquid silently changed a stream payload once (webData3);
  the app must never degrade quietly to REST-only again
- queued TP/SL protection requests for resting orders persist to
  `pending_protection.json` (working directory, never includes private keys —
  the signing key is re-resolved from the key cache at attach time), so a
  backend restart does not silently drop protection

### TP/SL protection attach retry

TP and SL are placed as two independent legs, each tracked (and persisted)
separately (`internal/services/order_service_protection.go`, `protectionAttachUnit`):

- **A failed leg never suppresses the other.** TP is attempted first, then SL,
  regardless of whether TP succeeded — a TP rejection no longer prevents SL
  from being placed at all.
- **A failed leg is retried, not lost.** A background sweep
  (`internal/services/order_service_protection.go`, `StartProtectionRetrySweep`, every
  ~20s) scans for any leg still missing and retries it — forever; an
  unprotected live position is a standing financial risk, and the retry cost
  is one cheap signed HTTP call. A leg that already succeeded is never
  re-placed (guarded per-leg, not per-order). Fill-event replays (e.g. a
  reconnect snapshot resending a recent fill) are also a retry trigger, on top
  of the sweep.
- **Retries are idempotent at the exchange boundary.** Each persisted TP/SL leg
  owns a deterministic 128-bit client order id (`cloid`) derived from account,
  coin, trade id, and leg. That id is persisted before the first signed call and
  reused after errors or restart. The persistence file itself is replaced
  atomically (same-directory temporary file, fsync, rename), so a crash cannot
  leave a half-written JSON file or silently assign a new identity.
- **Immediate fills are durable too.** An order that fills synchronously in
  the same `/api/order` response persists its attach request to
  `pending_protection.json` *before* the exchange call is attempted, so a
  crash mid-attach is recovered by the sweep or the next restart instead of
  silently losing the request (previously this path was a bare detached
  goroutine with no durable record).
- **Immediate-fill stream replays are deduped by order identity.** The later
  `userFills` event uses a trade-id key, but a terminal synchronous fill is
  routed back to its persisted `immediate:<oid>` unit. It never creates a
  second TP/SL pair.
- **Repeated failure alerts are throttled, not silenced.** A `protectionError`
  for a persistently failing leg is published immediately on first failure,
  then again at 1m, 5m, 15m, and hourly thereafter — so a stuck leg is never
  silent for long, but doesn't spam.
- **No signing key available** (e.g. a disk-restored entry before `/api/set-key`
  is called again) fails fast with a distinct error rather than attempting a
  doomed signed call, and the leg stays pending for the next retry once a key
  is available.
- **Entry intent precedes dispatch.** Protected single and bulk entries persist
  their client ID and protection intent before the entry exchange call. Persistence
  failure blocks dispatch. Fills and terminal updates received before acknowledgement
  are buffered durably, then matched by exchange order ID. Pending intent survives
  lost acknowledgements/restart and reconciles through `orderStatus` by client ID;
  `unknownOid` never proves rejection or authorizes replay.
- **The user reader does not wait on protection exchange calls.** Fill ingestion
  persists work and enqueues it for two lifecycle-owned workers. At most two
  attachment attempts run concurrently, including the retry sweep. The queue holds
  256 references; overflow leaves durable units for the 20-second sweep. Pending
  entry buffers hold at most 512 fills/updates per entry, with REST recovery on
  overflow; recovery saves an inclusive timestamp cursor and processes up to eight
  pages per sweep. Unfinished recovery survives terminal expiry. At most 128
  unacknowledged protected entries are admitted per account.
- **Cancellation retains late-fill intent.** Confirmed cancellation and cancel-like
  stream updates keep the entry for the same 10-minute terminal grace as filled
  entries, even when no fill has yet been observed. Late partial fills remain
  eligible. Incomplete legs survive grace indefinitely for retry. Unfilled canceled
  entries expire quietly. Cancellation of a retired modify ID does not close its
  replacement's protection.

`POST /api/market-subscribe` request:

```json
{
  "clientId": "pez-abc123",
  "sessionId": "socket-specific-random-id",
  "generation": 1,
  "coin": "BTC",
  "interval": "1m",
  "tradeCoins": ["BTC", "ETH", "SOL"],
  "indicatorIntervals": ["4h"]
}
```

Modern clients open `/api/market-stream?clientId=...&sessionId=...` and send that
socket's `sessionId` with a positive monotonically increasing `generation`
(no greater than JavaScript's safe integer maximum). Both fields are required
together; invalid values return `400`. Generations reset for each new socket
session. The backend atomically rejects lower generations, a reused generation
with different intent, old/mismatched sessions, canceled requests and requests
for closed/disconnected sockets with `409`. Reposting the identical generation
and intent returns its accepted state, including any already-shed coins.
Legacy sockets/requests omitting both fields retain compatibility and lack the
ordering guarantee. Do not omit these fields when connecting a modern socket.

`indicatorIntervals` is optional and currently accepts only the chart
requirement's dedicated RVWAP source (`["4h"]`); invalid or excessive values
return `400`. The backend diffs aggregate client intent and only changes
upstream Hyperliquid subscriptions when needed. xyz/HIP-3 subscription symbols
retain their `xyz:` prefix.

The response includes `acceptedTradeCoins`, `droppedTradeCoins`, and a
`flowSnapshots` object. The first successful intent on a newly connected market
socket receives snapshots for the accepted set; later updates receive only
newly added coins. Reposting identical membership, including a rank-only
reordering, is a true no-op: it does not rewrite upstream references, reset Flow
windows, emit another applied-subscription log, or resend snapshots. Each flow snapshot carries
two backend-owned windows using the same exchange-time ordering and exact
eviction logic: `buyVol`/`sellVol` cover the latest 500 valid public prints,
while `whaleBuyVol`/`whaleSellVol` cover the latest 500 prints meeting
`whaleFlowThresholdUsd` (currently $100k). ALL uses `sampleCount`,
`sampleCapacity`, and oldest/newest exchange timestamps; WHALE uses the parallel
`whaleSampleCount`, `whaleSampleCapacity`, `whaleOldestTimeMs`, and
`whaleNewestTimeMs` fields. Threshold metadata plus numeric `revision` allow the browser to hydrate a
warm pair before its next trade message. The same additive `revision` field is
present in every trades message's top-level `_flow` annotation. It increases
monotonically when a coin is first subscribed (empty armed window), whenever a
new public-trade batch changes any coin's backend Flow sample, and when final
unsubscribe clears a non-empty sample. That clear is published as a newer
zero-valued revision. In-flight trades after the final unsubscribe do not
recreate the cache. Clients should reject a lower revision received within the same market
stream connection epoch. Existing consumers may ignore the field. The active
coin is retained within an admitted intent; background watchlist symbols may
be dropped when the server
reserves headroom below Hyperliquid's shared upstream subscription limit (the
server budget is 900 subscriptions). Admission counts globally shared refs
and references released by the same update. If even the active chart cannot
fit after dormant-feed reclamation, the request returns `429` without committing
new client intent; it never bypasses the budget. The browser does not raise a page warning
for this expected capacity control; use server logs or
`pez_market_subscription_shed_total` when diagnosing it. If the same budget sheds or rejects a
permanent candle-store feed, `pez_market_permanent_candle_feed_dropped_total` increments and the
store bypasses that series until a real candle WebSocket tick restores it; chart history therefore
falls back to a fresh candle snapshot rather than returning a stale tail.

All `/api/*` request bodies are limited to 1 MiB. `GET /api/news` accepts at
most 17 unique symbols, matching the Market Radar's maximum request size.

## Frontend Compatibility Contracts

App shell bridges still published:

- `PezStrategyHost` (PriceFeed + bot UI injection)
- `window.app`
- `window.transportMetrics`

Modern app code should prefer imports, selectors, and bridge modules over direct `window.*` reads. The unused `PezStrategyRuntime` / `PezStrategyExecution` client executor is gone.

## CSP / Split Origin

When `PEZ_WEB_API_BASE_URL` is set, backend CSP `connect-src` includes:

- same-origin
- configured API origin
- matching `wss://` or `ws://` scoped-stream origin

Optional X news feeds are server-configured with:

- `PEZ_X_NEWS_MIRROR_BASE`
- `PEZ_X_NEWS_ACCOUNTS`

The browser does not fetch raw `x.com` timelines directly.

Market News is one read-only chronological feed for discretionary context. The
browser provides no source modes, symbol filters, scanner rows, or execution
controls; it automatically follows the currently selected ticker and hides
items older than 72 hours. Before ingestion, every source passes through the
same deterministic impact filter: a ticker mention must also carry a concrete
catalyst (for example regulatory action, flows, security incidents, listings,
unlocks, earnings/guidance, macro policy, supply/inventory data, or a material
market move). SEO predictions, explainers, promotional content, and bare ticker
mentions are rejected. It never feeds signal scores, account risk, ticket sizing,
or execution. New items use the `news` channel on `/api/market-stream`;
`GET /api/news` remains the startup and reconciliation snapshot. Configure
optional free sources with:

- `PEZ_NEWS_EXTRA_RSS_FEEDS` — comma-separated HTTPS RSS/Atom feeds. Built-in
  CoinDesk, Decrypt, Cointelegraph, CryptoSlate, and Bloomberg Markets publisher
  feeds plus SEC, CFTC, Federal Reserve, EIA, and ECB official feeds are always
  registered. Direct publisher feeds provide low-latency crypto, equity, index,
  commodity, and FX coverage;
  Google News remains a breadth fallback.
- `PEZ_BSKY_NEWS_ACCOUNTS` — comma-separated Bluesky handles. The backend
  resolves their DIDs and consumes only those accounts from Jetstream.
- `PEZ_X_NEWS_MIRROR_BASE` / `PEZ_X_NEWS_ACCOUNTS` — legacy best-effort X RSS
  mirrors; each account feed is fetched once per cycle and then classified.

Direct feeds are conditionally fetched with accepted ETag/Last-Modified metadata.
Validators are committed only after the bounded body is read and parsed; failed
reads, oversized bodies and malformed XML preserve the previous validators.
Valid empty feeds can update validators, and 304 retains the accepted content.
Direct RSS/Atom supports UTF-8, ISO-8859-1/Latin-1 and ASCII declarations; unknown
encodings and invalid ASCII fail. The HTTP body limit remains two MiB.

A failing source backs off independently at 1, 2, 4… minutes up to 30 minutes.
HTTP 429/503 Retry-After accepts delta-seconds or HTTP dates, bounded at 24 hours;
the later of the publisher deadline and local backoff controls the next attempt.
Delta-seconds start at response receipt. Invalid or expired headers fall back to
local backoff. Success or `304 Not Modified` resets failure state; healthy feeds
continue independently. `GET /api/news-config` exposes the last attempt, success,
error and item count for each source. See [repair verification](NEWS_FEED_EDGE_CASE_REPAIR_2026-10-08.md).

Streamed/snapshot items add stable `id`, `coins`, `scope`, `sourceTier`,
`verification`, `ingestedAt`, `detectedPrices`, and corroboration metadata.
Social posts are labeled `unverified`; same-headline reports from another source
are clustered and surfaced as corroboration rather than duplicated.

## Copilot System One Endpoints

Backend service providing the native, deterministic System One decision engine for real-time orderbook microstructure, Steidlmayer Volume Profile (VAH/VAL/POC), Gates 1–7 defense filtering, and 1-click execution. Runs locally in <0.01ms without requiring external API tokens or paid cloud services. Served under `/api/jev/*` and protected by `RequireAPIToken` when `PEZ_API_TOKEN` is set.

### Key Resolution & Privacy Policy
The Copilot operates natively with zero API keys required by default (`copilot-native-1.0`). If a legacy external TypeSafe key is configured:
- Resolved on the server only via: `TYPESAFE_API_KEY` -> `PEZ_TYPESAFE_API_KEY` -> `data/typesafe_key.txt` -> `typesafe_key.txt`.
- Files matching `*typesafe*.txt`, `*typesafe*.json`, `*.key`, `*.secret` are ignored in `.gitignore`.
- Set to `none` or `native` to ensure pure offline local execution.

### Endpoints

#### `GET /api/jev/status`
Returns availability status and active model identifier without disclosing credentials.
- Response: `{"available": true, "model": "copilot-native-1.0"}`

#### `POST /api/jev/analyze`
Analyzes live Hyperliquid L2 orderbook, OFI (order flow imbalance), spread, 24h macro momentum, and ATR volatility to output actionable trade recommendations.
- Request: `{"coin": "BTC"}`
- Response:
  ```json
  {
    "coin": "BTC",
    "midPrice": 81296.5,
    "bestBid": 81296,
    "bestAsk": 81297,
    "spread": 1,
    "spreadBps": 0.12,
    "bookImbalance": -0.33,
    "weightedBookImbalance": -0.28,
    "touchImbalance": -0.42,
    "deepImbalance": -0.19,
    "microPrice": 81296.3,
    "microPriceDriftBps": -0.25,
    "bidDepthUsd": 495302.77,
    "askDepthUsd": 989216.88,
    "direction": "bearish",
    "directionConfidence": 0.96,
    "directionProbabilities": {"bearish": 0.97, "bullish": 0.02, "neutral": 0.01},
    "confidenceScore": 2.25,
    "toxicFlowRisk": 0.38,
    "suggestedAction": "enter_short",
    "suggestedLimitPrice": 81297,
    "timestamp": 1789946758193,
    "model": "jev-1.13.0",
    "visibilityLevel": "full",
    "sharedRetrieval": true,
    "change24h": -2.45,
    "dayVolume": 482910400,
    "fundingRate": 0.0100,
    "atrPct": 1.25,
    "macroTrend": "bearish"
  }
  ```

#### `GET /api/jev/signal?coin=BTC&timeframe=intraday` / `POST /api/jev/signal`
Generates real-time actionable trade recommendations synthesizing L2 orderbook depth, OFI, spread, macro trend confluence, dynamic ATR volatility brackets, and Steidlmayer Auction Market Theory Monthly (30-day) and Quarterly (90-day) volume profile levels. Enforces dual-threshold Schmitt trigger hysteresis, instant toxic flow tripwires, multi-depth spoof defense, counter-trend dump/rally suppression, and macro overhead resistance/support gating (Gate 7).
- Request: `{"coin": "SOL", "timeframe": "scalp"}` or query param `?coin=SOL&timeframe=intraday`
- Timeframe options: `"scalp"` (15m–45m), `"intraday"` (2h–8h), `"swing"` (1d–5d)
- Response:
  ```json
  {
    "coin": "SOL",
    "timeframe": "intraday",
    "estimatedDuration": "2h – 8h (Session Intraday)",
    "action": "BUY",
    "signalType": "trend",
    "marketEnvironment": "trend",
    "conviction": 0.85,
    "score": 4.25,
    "midPrice": 142.50,
    "entryPrice": 142.48,
    "takeProfitPrice": 146.04,
    "stopLossPrice": 140.71,
    "takeProfitPct": 2.50,
    "stopLossPct": 1.25,
    "riskRewardRatio": 2.0,
    "toxicRisk": 0.12,
    "spreadBps": 0.88,
    "bookImbalance": 0.32,
    "weightedBookImbalance": 0.28,
    "microPriceDriftBps": 1.4,
    "reason": "[INTRADAY] OFI positive (+0.32) with strong session bid support ($1871K depth).",
    "timestamp": 1789953175831,
    "model": "jev-1.13.0",
    "visibilityLevel": "long",
    "sharedRetrieval": true,
    "cacheReused": false,
    "atrPct": 1.04,
    "macroTrend": "bullish",
    "change24h": 3.12,
    "vah": 148.40,
    "val": 136.65,
    "poc": 142.20,
    "profileHorizon": "monthly",
    "monthlyVah": 148.40,
    "monthlyVal": 136.65,
    "monthlyPoc": 142.20,
    "quarterlyVah": 162.10,
    "quarterlyVal": 124.50,
    "quarterlyPoc": 140.80,
    "distFromTwapPct": 2.15,
    "distFrom365dPct": 2.15
  }
  ```
- Macro Profile & Strategy Classification Fields:
  - `signalType`: Structural signal classification (`"trend"`, `"counter_trend"`, or `"neutral"`). In a range environment at Range High (VAH), retail buying pressure triggers a counter-trend short (`"counter_trend"`, `action: "SELL"`) targeting POC mean reversion unless conviction is institutional ($\ge 82\%$).
  - `marketEnvironment`: Active regime classification (`"range"` or `"trend"`). Derived from 24h absolute price change ($\le 3.5\%$), rolling ATR volatility ($\le 1.8\%$), and proximity to the Steidlmayer Volume Profile Value Area ($[VAL, VAH]$).
  - `visibilityLevel`: Active context visibility tier (`short` for scalp, `long` for intraday, `full` for swing) dynamically formatting orderbook context depth.
  - `sharedRetrieval`: Boolean indicating whether underlying L2 depth, OFI, and volatility were pulled from the shared retrieval cache.
  - `cacheReused`: Boolean indicating in-flight subgoal deduplication hit.
  - `profileHorizon`: Active profile horizon (`"monthly"` for scalp/intraday, `"quarterly"` for swing).
  - `vah`: Value Area High of the active profile horizon (Steidlmayer 70% value area). Longs are intercepted at or above this level unless breaking out with $\ge 82\%$ conviction.
  - `val`: Value Area Low of the active profile horizon. Shorts are intercepted at or below this level unless breaking down with $\ge 82\%$ conviction.
  - `poc`: Point of Control of the active profile horizon (price level with highest traded volume). Mean-reversion target for counter-trend setups.
  - `monthlyVah` / `monthlyVal` / `monthlyPoc`: 30-day monthly auction boundaries for session/tactical reference.
  - `quarterlyVah` / `quarterlyVal` / `quarterlyPoc`: 90-day quarterly macro auction boundaries.
  - `distFromTwapPct`: Percentage price deviation from active horizon TWAP (30D or 90D). When $\ge +6.0\%$ with move consumption $\ge 85\%$, breakout longs are suppressed to `HOLD`.
  - `distFrom365dPct`: Backwards-compatible alias for `distFromTwapPct`.
- Neutral HOLD Clearing: When action is `HOLD`, `entryPrice`, `takeProfitPrice`, and `stopLossPrice` are cleared to 0 (rendered as `—` in the UI) to avoid displaying phantom long tickets at macro inflection zones.
- Performance & In-Memory Caching: Macro profile levels are cached in memory for 15 minutes per coin and ATR volatility is cached for 60 seconds per timeframe. Bounded 1.5s timeout prevents blocking on upstream rate limits. Signal generation responds in < 300ms from cache.

#### `POST /api/jev/classify-news`
Classifies headline market sentiment and catalyst status using Jev System One semantic understanding.
- Request: `{"headline": "Federal Reserve cuts interest rates by 50 basis points"}`
- Response:
  ```json
  {
    "headline": "Federal Reserve cuts interest rates by 50 basis points",
    "direction": "bullish",
    "sentiment": 0.95,
    "impact": 0.78,
    "isCatalyst": true,
    "confidence": 0.95,
    "model": "jev-1.13.0"
  }
  ```

#### `POST /api/jev/pre-trade-audit`
Advisory pre-flight assessment of proposed order size against recent order-book
liquidity, book-wipe percentage and adverse-selection heuristics. This endpoint
and preview annotation do not gate `/api/order`, `/api/bulk-orders`, TWAP or bots.
The reported `allow`/`ask`/`deny` is an assessment, not exchange authorization.
A missing, stale, crossed, unordered or nonfinite book returns an unavailable
error. The book timestamp must be within 15 seconds (up to 5 seconds future
clock tolerance), and any supplied coin must match. `depth50Bps` sums the first
ten levels within 50 bps of mid on the execution side. Invalid/missing typed
model answers use the measured-book heuristic fallback; they cannot establish
liquidity. These thresholds are heuristics, not calibrated fill guarantees.
- Request: `{"coin": "BTC", "isBuy": true, "sizeUsd": 2500}`
- Response:
  ```json
  {
    "coin": "BTC",
    "isBuy": true,
    "sizeUsd": 2500,
    "midPrice": 81296.5,
    "spreadBps": 0.12,
    "depth50Bps": 2534491.71,
    "bookWipePct": 0.098,
    "slippageRisk": "acceptable",
    "toxicRisk": 0.1,
    "approved": true,
    "permissionVerdict": "allow",
    "policyRule": "allow if slippage acceptable and book wipe <= 35%",
    "advice": "Order structure safe to execute.",
    "model": "jev-1.13.0"
  }
  ```
- Programmable Permissions Policies:
  - `permissionVerdict`: Policy verdict (`"allow"`, `"ask"`, `"deny"`).
  - `policyRule`: Human-readable policy condition; it is not a stable enum. Current conditions consider a $500k ceiling, >80% book wipe, >35% book wipe, slippage and toxic flow.

#### `POST /api/jev/evaluate-mispricing`
Evaluates synthetic equity or index asset dislocations to distinguish between mean-reverting basis noise (favorable arbitrage) vs informed off-hours repricing.
- Request: `{"coin": "xyz:SP500", "markPrice": 5520, "referenceClose": 5550, "deviationPct": -0.54}`
- Response:
  ```json
  {
    "coin": "xyz:SP500",
    "markPrice": 5520,
    "referenceClose": 5550,
    "deviationPct": -0.54,
    "verdict": "mean_reverting_noise",
    "confidence": 0.95,
    "recommended": "fade_arbitrage",
    "model": "jev-1.13.0"
  }
  ```

### Execution journal

The bounded append-only JSONL journal records events at instrumented service
call sites. It is an operational diagnostic, with no regulatory-compliance or
complete venue-fill-ledger claim. Current and one rotated file are bounded at
64 MiB each; the in-memory ring defaults to 1,000 records. Write failures are
logged. The handler reads that ring, including its preloaded disk tail.

`GET /api/journal/executions` accepts optional `coin`, `action` and `limit`
(default 100; values outside 1–500 reset to 100, bounded by available ring records). Action names are uppercase
service events such as `PLACE_ORDER`, `CANCEL_ORDER` and `CANCEL_BY_CLOID`.
It returns `{"entries": [...], "count": N}`; offset pagination is not implemented.
Records use the `JournalEntry` contract: `id`, `timestamp`, `action`, `coin`,
`side`, `sz`, `limitPx`, `orderType`, `reduceOnly`, `cloid`, `oid`, `latencyMs`,
`success`, `status`, optional `errorMessage`, and schema-2 provenance
`schemaVersion`, `sizeUnit`, `phase`, `preTradeMid`, `quotedSlippageBps`.
Placement status distinguishes `accepted`, `rejected` and `ambiguous`; an unknown
acknowledgment cannot be labelled accepted. Filled IOC orders are reconciled by
fill/account updates rather than fabricated as resting open orders.

`GET /api/journal/summary` returns the summary object directly, with
`totalEntries`, `totalOrders`, `totalCancels`, `totalVolumeUsd`, `successRatePct`,
`avgLatencyMs`, `avgSlippageBps`, `legacyAmbiguousEntries` and optional
`lastRecordedAt`. Schema-2 accepted submission notional is not measured executed
volume. Realized slippage averages require explicit fill-phase records; there
is no live fill-slippage collector here. See
[`JournalEntry` / `JournalSummary`](../internal/domain/models/journal.go) and
[the handlers](../internal/handlers/http/order_handler.go) for exact field types.


## Scanner candle and CVD provenance (September 28, 2026)

Successful `POST /api/chart-candles` array responses retain the existing body format and include these CORS-exposed headers on visible store hits, visible upstream passthrough, and background hydrate hits:

| Header | Meaning |
| --- | --- |
| `X-PEZ-Candle-Provenance` | JSON with `verifiedFromMs`, `verifiedThroughMs`, `fetchedAtMs`, `coverageStartMs`, `gapFromMs`, `revision`, and `serverTimeMs` |
| `X-PEZ-Candle-Verified-Through` | Compatibility scalar: end of the last successfully queried REST range, bounded by server time |
| `X-PEZ-Candle-Max-Age` | Scanner closed-history maximum age, currently 900000 ms |
| `X-PEZ-Candle-Live-Max-Age` | Forming-bar OHLCV maximum age, currently 120000 ms |

Proof and rows are copied consistently under the series lock. `coverageStartMs` describes retained requested-range coverage, including verified no-trade intervals; `verifiedFromMs` describes the last suffix/range verification. `gapFromMs > 0` means an unresolved gap. Revision identifies store mutations, not a globally unique snapshot or an immutable history artifact. Raw upstream responses without a resident store can have zero store revision/coverage start. WS updates and HTTP receipt time do not renew REST verification.

`urgency:"hydrate"` stays store-only/nonblocking: a miss returns `202 {status:"warming",reason:...}` with the existing stored proof (which does not renew verification), and schedules budgeted repair; a disabled store returns `204`. Scanner hydrate reads can return verified closed history within 15 minutes even when a live feed was shed. Visible charts retain the existing stricter live-tail rule. Scanner clients exclude a forming estimate after two minutes and reject verification from before the current 4h boundary. Unknown provenance stays unknown.

`POST /api/cvd-scan` reading objects add `finalized`, `verifiedThroughMs`, `sourceRevision`, `deltaMethod` (`directional-ohlcv` or `composite-ohlcv`), and `enrichmentCoverage` (fraction of fetched rows with composite delta). These oscillator methods estimate delta from candles, not signed taker trades. `finalized:false` can be replaced on the next read of the same bar; clients must not emit confirmed-bar alerts from it. See [scanner repair validation](SCANNER_REPAIR_VALIDATION_2026-09-28.md).

Near-expiry hydrate proof is renewed from fourteen minutes onward; client closed-history eligibility remains fifteen minutes. Proactive unchanged responses have a thirty-second client attempt cooldown. Known `verifiedFromMs` must include the prior bucket before finalizing a preceding partial. Scalar-only legacy headers remain supported; unknown verification is never inferred from receipt time.

Closed CVD cache reads exclude the forming 1h bucket and carry existing REST proof independently of live-tail age. Unverified closed bars remain provisional while a budgeted suffix repair runs; scans no longer repeatedly fetch a full 91-day range merely because a permanent feed was shed. Pending scanner hydrate retries now cap at one minute, preserving three browser slots and backend single-flight/budget pacing.

## Visual DOM display windows — October 10, 2026

The DOM header FLOW/WHALE meters now use the same 30 seconds of observed public
trades. BOOK compares raw bid/ask notional within a symmetric covered price band.
The ladder defaults to level depth on the left and persistent session traded
history on the right. Cumulative depth and 10/30/60-second recent volume are
optional views. Whale marker behavior is preserved. These are frontend display
observations, not new API fields. Existing
backend `_flow` latest-500 ALL and independent WHALE samples remain unchanged
for scanner/watchlist consumers. Startup, reconnects, feed gaps, bounded-cache
truncation and missing depth are shown explicitly. See
[the visual DOM implementation](DOM_VISUAL_IMPLEMENTATION_2026-10-10.md).

## Durable DOM profile — October 10, 2026

`POST /api/market-subscribe` additionally accepts `profileCoins:["BTC", ...]`.
Its active coin plus valid accepted requested members, at most 50, become the
backend's persistent trade-only collector intent. Missing `profileCoins` leaves
intent unchanged for legacy callers. Profile intent participates in same-socket
generation validation. The response includes an active-coin full `profile`
snapshot when available and a separate `profileError` when storage/admission
prevents collection; flow snapshot contracts remain unchanged.

`GET /api/dom-profile?coin=BTC` reads retained history without creating a feed.
Optional `profileId` and `revision` return metadata plus an empty `levels` array
when current ID/revision match (`full:false`, matching `baseRevision`), otherwise
all absolute exact-price records (`full:true`). Missing profiles return 404;
invalid coin 400; unavailable persistence 503; explicit capacity 507.

`POST /api/dom-profile/reset` takes `{coin, profileId}` and archives the entire
current session before committing a new empty generation. Its result is a full
snapshot. The expected ID prevents a stale reset (409); disk failure preserves
current history. This mutation uses the configured API-token protection and
browser audit interception policy.

`GET /api/dom-profile/reset-policy` returns `{mode, timezone:"UTC", revision,
effectiveAt}`. `POST` to that route takes `{mode, revision}` with mode `manual`,
`daily` or `weekly`. One durable setting applies to every market and browser.
The default is weekly on Monday at 00:00 UTC; daily uses 00:00 UTC. A change
preserves current history until the next boundary. Invalid modes return 400;
stale revisions return 409. Scheduled rollover archives the old profile and
publishes a new generation, including for quiet/paused markets. Snapshots also
include the shared `resetPolicy`. See [schedule verification](DOM_RESET_SCHEDULE_2026-10-25.md).

Profile fields: `coin`, `network:"mainnet"`, `profileId`, `generation`,
`revision`, `startedAt`, `coveredThrough`, `checkpointAt`, `status`, `pausedAt`,
`gaps:[{from,to,reason}]`, `levelCount`, `buyVol`, `sellVol`, `count`,
`latestTime`, `replayFloor` and optional `error`. Times are Unix milliseconds;
volumes are base units. `levels:[{price,buyVol,sellVol,count,lastTime}]` contains
canonical decimal prices and absolute records. Status is LIVE, GAPS, PAUSED,
WAITING, OFFLINE, CAPACITY or STORAGE ERROR.

Market trades may contain `_profile` with the same metadata, `full:false`,
`baseRevision` and changed absolute records. It is accumulated once before
fan-out. A scheduled rollover may instead carry `full:true` for the replacement
generation. Consumers require a current full snapshot, same generation/ID and
matching predecessor, reject stale revisions, and fetch a new full snapshot
on loss. Duplicate deliveries cannot add volume. Browser refresh does not
re-accumulate trades into history. Coverage metadata can change at the same
revision during quiet checkpoint/health refresh. A new profile generation clears
the corresponding DOM whale markers and rejects earlier-period prints. Rolling
flow windows retain their existing behavior. See [retention, fallback identities and gap limitations](DOM_PROFILE_IMPLEMENTATION_2026-10-10.md).

### Mixed bulk placement results (October 11)

The frontend retains `acceptedCount` together with rejected/unconfirmed sibling
errors. Scale placement keeps accepted order locks and shows the partial-failure
warning. A batch with any acceptance is never replayed automatically. See
[review repair verification](REVIEW_REPAIR_VERIFICATION_2026-10-11.md).

## October 12 wiring contracts

- `GET /api/color-palette-templates` returns `{version:1, revision, slots}`.
  `PUT` includes the last loaded revision and all four normalized slots; an
  atomic compare/save advances revision or returns `409` on conflict. Existing
  files without revision load as zero. The browser serializes its own edits and
  rebases only the selected slot onto the newest document after a conflict.
- `/api/order-preview` returns `advisory:true` and
  `liquidationSource:"estimate"`. It does not call Jev automatically; use the
  explicit `/api/jev/pre-trade-audit` operation for that analysis. Supplied
  `accountValue` and `availableEquity` distinguish real zero from omission.
  The preview does not establish exchange liquidation or a universal risk policy.
- `/api/bot/stop` returns `BotStatus`, with `stopping:true` and HTTP `202` while
  draining/cancellation/persistence cleanup remains pending. `200` with
  `running:false, stopping:false` confirms the owned session has cleared.
  Start stays disabled while stopping; failed stop/status reads retain prior UI
  state. `lastError` and outstanding order IDs remain available for reconciliation.

See [complete wiring audit and validation](FRONTEND_ORIGIN_WIRING_AUDIT_2026-10-12.md).
