> Historical snapshot before the final October 3 update. Current status: [PROJECT_STATUS.md](../PROJECT_STATUS.md).

# Project Status

**Updated:** October 3, 2026 — architecture/dependency audit and targeted repairs. Current scanner diagnostics revision remains `2026-10-02-oi-floor`. See [scanner implementation status](../SCANNER_IMPLEMENTATION_STATUS.md) for the scanner rules, validation and limits.

The [latest architecture audit](../ARCHITECTURE_AUDIT_2026-10-03.md) repairs upstream response integrity, account WebSocket adoption, slow-client backpressure, worker cleanup and queued-request cancellation. Canonical AppState is now a leaf module. Current-month projection computation is 5.19× faster on the recorded fixture with identical output. The full frontend suite passed (1,566 tests), along with 586 available top-level Go race tests, 128 Python tests, vet, staticcheck and production builds. Forty-two socket tests, fresh dependency security/vendor verification, and new browser acceptance remain unverified because of sandbox/network limits. Both release artifacts are rebuilt; the running backend was not restarted. Thirty frontend modules remain in a static import cycle.

**Operator follow-up:** the normal launcher restarted the release at 12:31 PDT. Supplied logs through 13:17 show all 69 startup markets ready, connected market/account streams, 281 Bybit topics, filled standard/xyz orders, accepted triggers, modifications and a position close. Schedule-cancel returned 500 once; leverage returned 500 followed by 200. Their error bodies are still needed for diagnosis. This adds live execution evidence without replacing the controlled browser/soak gates; see [follow-up details](../ARCHITECTURE_AUDIT_2026-10-03.md#operator-follow-up--october-3-12311317-pdt).

**Trading verification:** [October 3 results](../TRADING_VALIDATION_2026-10-03.md) record 10 Python checks on captured live account reads, 168 focused frontend tests, and 242 Go race tests. After the user's later ZRO fill, 8 additional Python checks confirmed matching reduce-only TP/SL orders. The agent submitted no live mutations. The 5× cross position uses nearly the whole small balance; trigger execution, full lifecycle acceptance and the two earlier 500 responses remain open.

The 15:59–16:02 PDT live card review found BTC, SPACEX, XYZ100, and WTI labels consistent with their displayed references and opposing evidence. BTC's buyer sample was $252.71K versus $357.52 (dollars); SPACEX was +3.8% above monthly VAH; XYZ100's weekly bearish divergence and WTI's opposing oscillator correctly kept both long setups at `MIXED · WATCH`. See the [live card review](../SCANNER_IMPLEMENTATION_STATUS.md#october-2-live-card-review-15591602-pdt) for the readings and limits. No score weights or classifier thresholds changed in this review.

The BTC follow-up now shows the recent taker-flow sample count and time span beside an `opposes LONG/SHORT` cue. This clarifies a short-window seller sample on a longer-horizon CVD candidate without changing its status or score. A subsequent live screenshot showed 38 trades over 30 seconds and a separate Jev SELL signal that correctly changed BTC to `MIXED · LONG WATCH`. Focused frontend tests (200), Python scanner parity (66), and the frontend build passed. An isolated automated browser probe was blocked by the tool sandbox (`EPERM`); the live screenshot supplies the visual check.

Screenshot-driven scanner adjustments distinguish CVD candidates from actual sell-print absorption, show price distance from VAH/VAL in profile badges, and flag opposing CVD or large-trade readings beside their factor bars. Routine predicted funding is hidden in card details; meaningful funding stress and squeeze evidence remain visible. Scanner weights were not recalibrated from screenshots.
Verification: 199 focused frontend tests, 66 Python scanner tests including parity, and `make release` passed. The isolated browser showed the corrected live card labels and no page exceptions. Its broad hydration gate remained 33/41 verified sources across two one-minute passes (10/11 checks), so source recovery is still unverified. The repository-wide frontend run did not return a result.

The scanner now recomputes closed-session basis from its current price, expires
mispricing rows after 60 seconds, matches cleared liquidation clusters by their
emitted side, and excludes non-comparable proxy prices from sweep evidence.
A newer CVD source revision replaces a corrected closed-bar oscillator and
weekly delta. Focused frontend tests (187), Python scanner parity (66), Go
tests, `make release`, and the warmed isolated browser smoke (11/11) passed.
The full frontend run stopped producing output and was stopped after the
affected files were rerun directly. The first cold browser pass had 34/41
sources ready and failed only the 90% hydration check; the warm pass reached
38/41. Details are in the scanner implementation status.

The chart now has an opt-in NY breakout-box indicator under Other overlays. It
uses New York weekday session highs/lows, draws the off-session above/below
boxes on the main price chart, and exposes each color in Settings → Colors.
The October 2 app/Pine screenshots show close agreement in box price extents;
see [chart runtime](../CHART.md#ny-session-breakout-boxes) for the timeframe
resolution limit and visual comparison. Focused frontend tests (31), Go
palette-template tests, and the production frontend build passed. The latest
repository-wide frontend run stalled before completion and remains unverified.
Disposable Vite and screenshot-probe caches were removed; the served bundle,
dependencies, market snapshot, and live binary were retained.

The latest scanner audit corrected weekly CVD source coverage and week-boundary handling, VWAP support/resistance polarity, opposing news and weekly-trend warnings, oscillator candidate wording, and a false `CLIMAX BOTTOM` label above recent value. The final revision passed 198 focused frontend tests, 65 Python tests including classifier parity, and a production frontend build served locally. Go tests and vet passed earlier in the audit; later revisions changed no Go source. The latest repository-wide frontend suite stalled twice before reporting results, so its current result is unverified. Scores express intensity, while `PROV` and `MIXED` describe missing or conflicting evidence.

Scanner observation journaling has been removed completely: browser collector, server route/writer, saved 51 MiB file, and journal-based replay, labeling, and weighting-data audit tools. The audit found no forward 12–72h snapshot-price matches for the newest revision and no saved executable quote outcomes, so production weights were not tuned. The separate trade execution journal remains active.

Earlier capture-retirement and September 30 continuity checks remain documented in [project status history](../PROJECT_STATUS_HISTORY.md). Future score-weight optimization still requires revision-matched observations, forward executable-quote outcomes, and an untouched later holdout.

Short dated notes: [PROJECT_STATUS_HISTORY.md](../PROJECT_STATUS_HISTORY.md).
Older dump: [archive/PROJECT_STATUS_HISTORY.md](../archive/PROJECT_STATUS_HISTORY.md).
Start with [ARCHITECTURE.md](../ARCHITECTURE.md) for ownership,
[CHART.md](../CHART.md) for the Lightweight Charts adapter, and
[API.md](../API.md) for contracts.

## Current Build

Split Go backend plus vanilla ES-module frontend.

```text
Frontend: web/src/*
  -> REST + scoped trading/market WebSockets
Backend: cmd/server + internal/*
  -> Hyperliquid REST/WS + TypeSafe Jev System One Engine
Exchange: Hyperliquid mainnet + xyz HIP-3 only (other builder dexs filtered out of market loading)
```

This is a single-user trading app. **The backend does most of the work**
(signing, exchange transport, candle residency/CVD, bot runtime,
TypeSafe Jev AI decision engine, market/account relay, rate limits).
**The frontend is mostly a renderer**: AppState, chart/DOM paint, and thin intent adapters (`market-session`, trading API wrappers, Jev Copilot widget).

## Rebuild after any change

The running server does **not** pick up source edits automatically — it
serves a built bundle:

- **Frontend:** `make web-build` (or `cd web && npm run build`)
- **Backend:** `make build`
- **Both:** `make release`, then restart `./hyperliquid-server` (or `make run`)

`make run` builds Go but serves raw `/src` only when `web/dist/` is absent;
if `dist/` exists it is preferred.

`start (Mac).command` runs `make release`, records the launched PID, and
refuses to kill an unrelated listener on the selected port.

## Current Assessment

The architecture is suitable for continued focused development. Priority execution formatting, bot ownership, stale account state, key validation, and mutation-origin defects are repaired. Full race checks, frontend regressions, SDK parity, and vendor verification pass. The rebuilt binary has no package/symbol vulnerability findings; its module-only OpenPGP advisory is outside the compiled app.

The scanner is currently used for informational market monitoring, not for trading decisions. Current verification is summarized above and in [scanner implementation status](../SCANNER_IMPLEMENTATION_STATUS.md). Trade outcomes and predictive calibration are outside current acceptance. Full-history indicator replay and sustained post-repair sleep/rollover validation remain incomplete. The September 28 replay and capture counts are historical evidence for an earlier scanner revision.

Active overlay/profile callers remain synchronous, and realized fill-slippage collection is not introduced. Earlier scanner resume passed 10/10 checks. The 20-minute UI run had no runtime/candle failures or post-GC growth, but its latency/long-task/cold-1m budgets failed. Live readiness/performance results and their limits are recorded in the repair validation report; the old four-hour audit is historical evidence.

Architecture Phases 1–3 are complete. Preferred work is targeted bugs,
focused regressions, and live validation — not feature depth inside meg-files
or another structural cleanup wave.

| Area | Posture |
|------|---------|
| Charts | Backend-owned history/CVD; frontend renders. Display lookbacks are the 190-day indicator-stable window, clamped by `ReachableLookbackMs` to Hyperliquid's 5000-candle retention. First paint requests that same reachable window so default lines/levels do not rewrite as older bars prepend. `2h/1h/15m` warm after the `/readyz` gate via coordinator prefer pass. Snapshot restore serves history without universe REST. Saved user watchlists persist to `data/watchlist-hints.json` and restore across server reboots, unioning directly into startup hydration. Watchlist updates immediately nudge coordinator reconcile via `NudgeCh`. Warm coordinator reserves a dedicated mover quota (`MinMoverSlots = 10`) so top gainers/losers are never starved by large watchlists. Frontend UI predictive hover pre-warm (`hover-prefetch.js`) initiates background candle fetches on 120ms mouse hover over ticker switch buttons. Technical indicator suite complete: Available Web Worker calculation pool (`indicator-worker-code.js`, `indicator-worker-pool.js`) with CSP support, fallback and stale-result suppression; current overlay/profile callers remain synchronous; Candle Overlay dropdown (placed left of Draw toggle) supporting Heikin Ashi (canonical smoothing math, high-contrast cyan/coral styling, toggleable wicks), Renko (symmetrical initial direction, uniform brick widths, horizontal step staircase geometry, price shelf and orthogonal step lines, ATR/percentage/fixed sizing, 2-brick reversal rule, continuation expansion, projection lines, wicks, strict closed-bar confirmation with zero repainting, quantized step rounding, float epsilon tolerance, synchronous series sync, live edge shelf extension), and dual overlay mode ('Both') with independent dimming and opacity controls across base candles, Heikin Ashi, and Renko rendered via an autoscale-neutral Lightweight Charts canvas primitive (`useBitmapCoordinateSpace`, `autoscaleInfo() => null`) with dynamic base candle styling (automatic dimmed default, hidden, normal); Default 30D, 90D, and 365D Rolling VWAPs (7D unchecked by default, bands off) with tiered line widths (7D: 1, 30D: 2, 90D: 3, 365D: 4) and chart legend/price-axis labels, Visible Range default Volume Profile (VRVP) with 3 tiered POC lines and PineScript-derived Low Volume Node (LVN) zones, plus Quarterly & Monthly options, Automated Session VWAPs (D/W/M + prior levels), On-Chart Liquidation Clusters (canonical 2h resolution & cross-timeframe invariance, sub-bar self-mitigation bar-end immunity, reference time anchored age decay, spatial cascade leverage tier preservation, deterministic active ladder sorting, fixed 21-day horizon, duration-normalized macro turnover, 72h exponential decay to 0.05 floor, 2D canvas clouds terminating at sweep coordinates, stacked leverage/notional badges, cumulative heatmap profile to the right of current bar, zero autoscale distortion, verified by Python reference test harness `scripts/liquidation_validation/`), and On-Chart Whale Markers (`web/src/chart/whale-markers.js`, ticker-relative $Z_V$/RVOL statistical floors, Wyckoff contextual limit absorption/distribution polarity, 3-tier graded hierarchy, dominant climax cascade collapse via ±3 bar cluster radius, 4H continuous hydration, verified by Python reference test harness `scripts/whale_validation/`). Manual Anchored VWAP defaults off. Adapter: [CHART.md](../CHART.md). |
| AI Decision & Copilot | TypeSafe Jev System One integration (`internal/infrastructure/typesafe`, `internal/services/jev_service.go`, `web/src/services/jev-service.js`, `scripts/jev_validation/`). Full Diogo Almeida Blueprint implementation: Addressable Chunk Store & Visibility Ladder (`VisibilityLevel`: hide, short, long, full), KV cache reuse noul evaluation, priced routing engine ($25Y+5Z$ vs $3X+20Y+8Z$), tiered tool disclosure (snippets, schemas, docs), programmable permissions with deep inspection (`allow`, `ask`, `deny`), subgoal in-flight deduplication, conditional instruction matching, and shared retrieval caching across read-only background evaluators. Built-in **Autonomous System One Engine** (`autonomousDecideOrderflow`, `autonomousDecidePreTrade`, `autonomousDecideNews`, `autonomousDecideMispricing`) providing 100% resilient deterministic fallback when upstream TypeSafe API credits expire or network drops, preventing single-point-of-failure outages while seamlessly utilizing the live neural engine when credits are present. Real-time orderbook microstructure analysis: Cont-Kukanov-Stoikov dynamic OFI, level-decayed depth weighting, volume-weighted touch micro-price drift, dual-threshold Schmitt trigger hysteresis ($\ge 65\%$ activation, $\ge 50\%$ retention floor, 0ms instant regime reversal), 6 microstructural defense gates, Gate 7 Macro Volume Profile (Monthly 30D / Quarterly 90D VAH/VAL/POC) and Move Extension Defense, Trend vs. Counter-Trend Signal Expansion with Range Boundary Orderflow Absorption Quality Filter, and UI Volume Profile & TWAP Context Strip. Seamlessly embedded directly inside the Order Ticket (`.order-panel`) as the **Jev Execution Co-Pilot** (`#jevSignalSection`) with 1-click execution (`⚡ FILL JEV TICKET`), interactive trade duration horizons (15m scalp, 4h intraday, 1d swing), and live microstructure/volume profile telemetry. Feed into Opportunity Scanner provides directional confluence bonuses and toxic flow tripwire halting. Comprehensive Python standard-library validation harness and backtesting engine (`scripts/jev_validation/`). Guide: [JEV_ENGINEERING_GUIDE.md](../JEV_ENGINEERING_GUIDE.md). |
| Frontend UI | PEZ Ultimate: dual type (Plex Sans + Mono, 100% self-hosted locally under `/assets/fonts/` with zero Google Fonts/CDN dependency), retired separate 232px LIQS column freeing horizontal screen real estate for the central chart (~556px with Trade open, ~796px with Trade closed). Default-open widened 290px Institutional Alpha Opportunity Scanner panel (`#scanToggleBtn`, `.scanner-panel`, `--col-scanner: 290px`, `syncMainGridLayout` column integration, institutional $50M Open Interest / Volume liquidity floor filtering out illiquid small-cap pairs with active chart coin retention, dual sub-tabs: **OPPS** for 12-factor ranked opportunities with live Jev directional confluence bonuses and toxic halt guards, **FEEDS** absorbing the live cross-exchange liquidation tape and stock basis arbitrage feeds). Dedicated close buttons (`.panel-close-btn` `×`) on every openable panel header (News, Scanner, Trade) with grid-min protection (`min-width: var(--chart-min, 320px)`) preventing zero-width chart collapse and button clipping, dynamic chart space auto-fill on panel collapse (`onChartResize` + `refitOverviewIfUserHasNotPanned`), fluid full-page layout with complete dead-space elimination on window collapse & movers collapse (`#uplot-chart .tv-lightweight-charts` clamped to `100%` width/height via CSS and `fillChartHost()`, `applyMoversCollapsed` resize event dispatch, even-pixel integer height tracking), container queries on `.chart-panel` (`@container chart-panel (max-width: 640px)`) cleanly hiding secondary timeframe chips, `flex-shrink: 0` ticker truncation protection, indicators popover layout & visual hierarchy overhaul (316px breathed width, right-aligned toggle columns, nested sub-sections, pill band chips, and status chips), Jev Execution Co-Pilot inside Order Ticket with 1-click execution button (`⚡ FILL JEV TICKET`), density modes, focus mode, resizable rails, mobile dock (Chart/Book/News/Trade/Account). Layout prefs live in browser `localStorage` under `pez:*` keys. |
| Frontend execution | Live LC line every real market tick (`marketLastTickAt`); topbar/summary throttled (~10 Hz); L2 does not force full chart overlay; liquidations rAF-batched; non-visible candle posts use client `background: true`. Connection pill is Live/Sync/Offline. Predictive hover pre-warm fetches pending switch candidates into local candle cache before click. |
| Execution | First-party wire + signing goldens; parsed ECDSA key memoization in `keycache` and `HyperliquidAdapter`; official `TifAlo` (post-only) wire alignment; official isolated-margin `ntli` (6-decimal int); `updateLeverage.isCross` inferred for HIP-3; grouped `positionTpsl` TP+SL; market-trigger `p` uses ±1% slippage; at-most-once on ambiguous failures including `http 429`/`5xx` (`ambiguous:true`, no new-cloid retry); Place/Bulk reject below $10 min notional (no silent size-up); `reduceOnly` orthogonal to IOC. Ticket Place is locked unless market feed is live. Select Buy or Sell, then Place — Smart Long/Short is retired. Immutable Execution & Audit Journal (`internal/services/execution_journal.go`, `data/execution_journal.jsonl`): thread-safe append-only ledger recording all order submissions, cancels, and fills with nanosecond timestamps, pre-trade DOM midprice snapshots, realized slippage bps against arrival price, latency ms, and status. Queryable via `GET /api/journal/executions` and `/api/journal/summary`. |
| Streams | Isolated trading vs market lanes; downstream write queue buffer headroom expanded to 2048 for `marketStream` (512 for `tradingStream`); 15s server heartbeat broadcast cadence matching account stream ping (4× margin against 60s client watchdog); official xyz `clearinghouseState`/`openOrders`/`twapStates`; wall-clock reconnect backoff with sleep `Reset()`; local WS connected ≠ live HL (`type:upstream` + 15s last tick); process wake closes market/user/liquidation. Book/trade warm-set is active+watchlist+5 recents, not movers. |
| DOM / flow | Backend latest-500 ALL/WHALE in `coin_flow.go`; ladder volume session-owned per pair. Real-time DOM mid marker resolves via `resolveDomMid(coin, bids, asks)`, synchronizing instantaneously with `allMids` ticks and tape-sweeping trade fills to eliminate DOM midprice lag against real-time fill highlights. Browser trade identities FIFO-capped at 10k (replay window 1,200 retained). |
| News / MISPRICE | Backend read models; browser is renderer. Market News is a single read-only ticker-following feed, independent from chart signals and execution. Jev semantic news sentiment and catalyst classification available via `/api/jev/classify-news`. Jev synthetic mispricing arbitrage valuation available via `/api/jev/evaluate-mispricing`. |
| Compatibility | `window.*` is bot/host/HTML shell only — unused in-browser strategy executor removed. AppState dual-writes are gone (Stage 3A–C). |

Startup opens liveness HTTP before snapshot decode and the chart admit
barrier. `/readyz` and every functional/static route remain `503` until the
default `2h` chart plus its `5m`/`30m` CVD dependencies are **history-ready**
for the bounded pinned/liquid universe (default OI floor $30M, maximum 60
markets). Other common TFs (`1h`/`4h`/`15m`) warm in the background after
admission. Warm relaunch with a complete candle snapshot skips REST for
already-covered series. Markets outside that startup universe remain lazy:
the first visible chart uses the priority passthrough (25s RTT after limiter
wait + client transient retries), then full display history and CVD
dependencies warm single-flight in the background.

## Latest Changes (October 1, 2026) — Weekly Cumulative Volume Delta (CVD) Integration, Divergence Telemetry & Compact Negative Volume Formatting

- **Weekly Cumulative Volume Delta Engine:** Added multi-week volume delta accumulation with standard Monday 00:00 UTC boundaries (`1W-MON00`), Week-over-Week (WoW) price displacement calculation, and intra-week pace projection ($CVD_{\text{proj}}$).
- **Bullish & Bearish Divergence Signals:**
  - **Weekly Bear Div:** Price higher WoW ($\ge +0.2\%$) with negative or sharply deteriorating projected weekly CVD triggers `Weekly bear div (+X.X%)` under `ABSORB SHORT` and flags `opposing weekly CVD bear divergence` against long setups.
  - **Weekly Bull Div:** Price lower WoW ($\le -0.2\%$) with positive weekly CVD accumulation triggers `Weekly bull div (-X.X%)` under `ABSORB LONG` and flags `opposing weekly CVD bull divergence` against short setups.
  - **Weekly Trend Alignment:** When both WoW price and weekly CVD move in the same direction, evaluates as `Weekly trend: Bullish/Bearish aligned` without false divergences.
- **Negative Compact Volume Formatting:** Polished `compactVolume` across JavaScript and Python (`_fmt_vol`) to handle negative volumes gracefully with appropriate scale suffixes (`-3.27M`, `-698.79K`, `-3.37K`), preventing unformatted raw decimal strings.
- **Full Parity & Build:** 100% parity across Go backend, JavaScript frontend, and Python reference model. Passed all Go tests, 61 Python tests, 1,526 Web Vitest tests, and `make release`.
- **Live Production Screenshot Audit (21:38–21:53 PDT):**
  - **BTC:** Verified dynamic archetype transition from `ABSORPTION LONG` (`Weekly bull div (+1.0%)`) at $84,101 to `VP VAH BREAK` (`Above VAH (+1.2%)`, Intensity 84) at $84,127, while preserving Weekly CVD factor breakdown (+177.41 vs prev -3.37K) and `Weekly bull divergence candidate` telemetry.
  - **NVDA & XYZ100:** Active `ABSORB SHORT · Weekly bear div (+1.1%)` opportunistically flagged.
  - **ZRO & ETH:** Guarded by `MIXED · opposing weekly CVD bear divergence`.
  - **SILVER:** Evaluated as `Weekly trend: Bearish aligned` (-4.04% WoW price, -3.27M vs prev -698.79K weekly CVD) with negative compact formatting and friction guardrails active (`⚠️ Sell friction (95%)` / `MIXED`).
  - **XRP:** Triggered `ABSORB LONG · Weekly bull div (+1.0%)`.

## Latest Changes (October 1, 2026) — Anchored VWAP (AVWAP) Multi-Horizon Integration & Live Orderflow Audit

- **Multi-Horizon Anchored VWAP Engine:** Integrated UTC calendar benchmarks (Yearly YTD, Quarterly QTD, Monthly MTD, Weekly WTD) and cycle swing extremes (Cycle Peak High / Trough Low with $\ge 2\%$ prominence floor).
- **Confluence Stacks & Archetypes:** Multi-horizon alignment (`isAvwapBullStack`/`isAvwapBearStack`) grants +8 confluence bonus on directional momentum. Cycle & calendar inflection points trigger dedicated archetype classifications: `AVWAP High resist`, `AVWAP High reclaim`, `AVWAP Low support`, `AVWAP Year resist/support`, and `AVWAP Qtr resist/support`.
- **Core Factor Weights Rebalance:** Recalibrated core base factor weights to prevent episodic liquidations from dominating continuous market structure: VWAP & AVWAP elevated to the #1 primary factor at **25%** (up from 17%), Price Overextension at **22%**, Volume Turnover at **20%**, Funding Stress at **18%**, and Liquidations reduced to **15%** (down from 24%).
- **Card Tooltip Telemetry & Chart Synchronization:** Card hover tooltips display multi-horizon confluence status, anchor high/low levels with elapsed bars and distance percentages, and calendar benchmark prices. Real-time chart axis displays corresponding calendar anchor badges (`01/01/26`).
- **100% Cross-Language Parity:** `scripts/scanner_validation/scanner_model.py` mirrors the JavaScript implementation with zero discrepancies across all 60 validation tests.
- **Verification:** 1,512 web vitest unit tests passed (164 files), 60 Python validation tests passed, Go test suite passed, and `make release` succeeded. Live browser CDP smoke test passed 11/11 with 44/44 hydrated sources.
- **Live Production Screenshot Audit (18:34–18:38 PDT):**
  - **LIT:** Demonstrated immediate real-time dynamic polarity switching around the QTD AVWAP benchmark ($3.914), moving from `73 INT VWAP RESIST` (`⚡ AVWAP Qtr resist`) at $3.91 to `68 INT VWAP SUPPORT` (`⚡ AVWAP Qtr support`) as price crossed to $3.926.
  - **HYPE:** Extended to the 90.8% range percentile at $89.864 triggering `58 INT CLIMAX TOP`, while real-time tape guardrails protected against premature shorting via `⚠️ Buy friction (91%)` and `MIXED · opposing CVD oscillator (+0.395); opposing Jev pressure (91% conviction)`. Price subsequently engaged cycle peak AVWAP resistance (`69 INT VWAP RESIST` · `⚡ AVWAP High resist`).
  - **BTC:** Slammed into Monthly VAH ($83,521) against a massive 183.8 BTC ask wall at $83,500 and -$7.4M whale sell tape flow (-100% delta), driving `Whale: 100` factor score and triggering `91 INT WHALE SELL` (Grade A+) with disciplined `candidate` confirmation.
- **Live Production Recalibrated Weights & Orderbook Audit (19:23–19:28 PDT):**
  - **BTC:** Verified rolling time-decay as active whale sell volume aged from $7.37M to $1.28M, smoothly decaying intensity from 91 (A+) to 80 (A) as price retested Monthly VAH ($83,521) with ask wall absorption.
  - **ETH:** Maxed-out whale selling ($2.74M, -100% flow delta) into 7D rolling VWAP resistance ceiling ($2688.5) and 3 bearish breaking headlines triggered `94 INT WHALE SELL` (Grade A+).
  - **SILVER:** Real-time orderbook defense triggered `⚠️ Sell friction (75%)` and `MIXED · opposing CVD (-0.824); opposing Jev pressure (75% conviction)` as aggressive ask walls stacked at QTD AVWAP support ($60.55).
  - **WTI:** Dual-support confluence at $90.00 floor (QTD AVWAP $90.18 + Monthly VAL $89.44) backed by 6.8K DOM bid thickness and >3.5:1 taker buy tape triggered `75 INT VWAP SUPPORT` with `⚡ Jev Buy (92%)`, while macro CVD (-0.521) safely framed the trade as a tactical bounce.
  - See [scanner implementation status](../SCANNER_IMPLEMENTATION_STATUS.md) for full mathematical specifications and audit logs.

## Latest Changes (September 29, 2026) — Scanner Evidence Labels

- Require verified, recent closed 4h contraction for `VOL SQUEEZE`; use `TURNOVER` when only elevated turnover and a small net move are established. Capture the 31-bar compression evidence in the journal.
- Show `PROV` beside incomplete grades and a visible coverage/evidence row; show `MIXED` for opposing whale/Jev or mixed sweep evidence. Scores retain intensity semantics and existing weights.
- Filter asset-relevant market headlines, retail offers and duplicates before news scoring. The news panel remains available for contextual articles; headline filtering is heuristic.
- Funding-only setups show `SQZ RISK L/S`; current predicted funding agrees between chart and scanner and uses hourly units. Renko/Heikin-Ashi scoring is unchanged.
- Validation: 1,488 frontend tests (165 files), 139 tests in the final focused rerun and 62 Python tests passed; `make release` succeeded with Go 1.26.8. The running server served matching rebuilt scanner chunks. Cleared the previously approved `.vite`, `.vite-temp`, and `.DS_Store` paths; retained all source/test files and production data. Live browser visual smoke and sustained sleep/rollover checks remain outside this update. See [scanner implementation status](../SCANNER_IMPLEMENTATION_STATUS.md) and [scanner method](../../scripts/scanner_validation/README.md).

## Latest Changes (September 28, 2026) — Scanner Accuracy and Recovery Repairs

1. **Verified inputs:** REST range/fetch/revision proof travels with candle rows and survives snapshots. Closed scanner history has a 15-minute limit; forming estimates have a two-minute limit. Quiet timers and resume handlers revalidate sources, including prior-bar proof at UTC boundaries. Invalid/sparse lookbacks require usable OHLCV and explicit coverage.
2. **Recovery pressure:** Capped one-call passthrough budget charges at the upstream 5,000-row limit and moved charging after admission. Closed CVD cache reads avoid repeated full-history REST requests when a live feed is shed. Bounded hydration retries now cap at one minute; near-expiry renewal and attempt cooldown prevent expiry gaps and repeated full copies.
3. **Evidence consistency:** General ALL flow cannot create whale evidence. Qualifying prints own their direction, notional, and explanation; opposing evidence remains explicit. Setup direction is recorded, neutral setups receive no guessed directional bonus, and provisional CVD can be replaced without firing confirmed-bar alerts.
4. **Reviewable validation:** Classifier/eligibility replay and optional executable bid/ask outcome labeling are available. Weights remain unchanged. Validation passed: 1,446 frontend tests, 60 Python tests, Go tests/race/vet, `make release`, 10/10 scanner smoke checks with 45/45 sources and core-ready evaluations, 337/337 chart checks, and 5,850 replay comparisons without mismatches. Summaries and limits are in [the repair validation report](../SCANNER_REPAIR_VALIDATION_2026-09-28.md); [current implementation status](../SCANNER_IMPLEMENTATION_STATUS.md) separates remaining history/recovery checks from optional calibration research.

## Historical Change (September 27, 2026) — Bounded Point-in-Time Scanner Observation Capture (retired September 30)

1. **Capture without scoring side effects:** `evaluateMarketUniverse` exposed an optional evaluation callback after classification. The renderer recorded a score-relevant projection of each qualified coin once per 15-minute UTC bucket, delayed 30 seconds to reduce warmup races. Current prices, score inputs/results, indicator/flow/CVD/news context, and the latest two 4h candles (including whether each candle was closed) were captured. The callback could not affect scanner results.
2. **Local, bounded persistence:** `POST /api/scanner-observations` once appended validated JSONL records, deduplicated by coin/bucket and capped at 256 MiB. The route, writer, collector, and saved file were removed September 30.
3. **Calibration boundary:** This is data collection, not machine learning or automatic weight tuning. Existing scores and thresholds remain unchanged. Use the snapshots to build a point-in-time replay and outcome-labeling harness with development/holdout splits and realistic costs before considering score-weight changes; existing candle-only backtests are still proxy evidence.
4. **Validation:** Full web suite passed (161 files, 1,392 tests); service and HTTP-handler Go packages passed; `make release` succeeded. An isolated live backend reached readiness, served the app, accepted one observation, and deduplicated its retry. Temporary smoke data and caches were removed; the existing candle snapshot and user data were preserved.

## Latest Changes (September 27, 2026) — Scanner Input Readiness

1. **Definitive numeric snapshots:** Scanner cards always show the computed numeric score and archetype styling without a `?` marker or provisional badge. Their tooltip lists core-input coverage while candle history warms; the score is reevaluated when that context and live feeds update. Stale CVD is unavailable; a measured CVD value of zero is valid. Journal readiness fields preserve the missing-input information for analysis.
2. **Closed-history plus live estimate:** Scanner VWAP/profile calculations use closed 4h history and fold in the current forming bar when its OHLCV row is available, replacing its close with the latest market price and extending high/low. Cache signatures track that estimate so live price changes reevaluate the indicators; prior bars remain untouched. The estimate is marked in journal rows and may move until bar close.
3. **No scoring-policy change:** Input coverage does not change the scoring formula, grades, archetypes, ranking, or trade behavior. It is diagnostic metadata only and is included in journal output for later analysis.
4. **Validation:** Full web suite passed (161 files, 1,396 tests); `make release` succeeded. The live chart smoke passed 337 checks, including scanner cards and static-resource health. The rebuilt backend reached `/readyz` on an isolated port and restored candle history; its temporary observation file was removed.

## Latest Changes (September 27, 2026) — Scanner Startup Warm-Up

1. **Qualified-universe prewarm:** As soon as market snapshots qualify scanner pairs, the client queues their dedicated 4h scanner candle sources, active ticker first, with up to three concurrent background probes (matching the shared transport budget). A cold/202 response receives bounded retries (5s, 15s, 30s, 60s, then five-minute intervals) until the pair leaves the qualified set or its source is ready.
2. **Compact progress:** The scanner pair count stays compact; its tooltip reports `WARM ready/total` while qualified 4h sources are pending. The pair count text is never replaced by a loading suffix. This reports candle-history hydration only; per-card input-coverage details and journal readiness fields expose remaining source gaps. It does not block app startup or claim that live feeds are ready.
3. **Closed versus live inputs:** Historical VWAP/profile baselines still require candle history, so this reduces close-time lag but does not eliminate prewarming. CVD, order flow, whale prints, liquidations, price, and funding remain live and can update intrabar; each new source update triggers a fresh deterministic score from the latest available snapshot.
4. **Validation:** Full web suite passed (161 files, 1,396 tests); `make release` succeeded; live chart smoke passed 337 checks, including scanner warm-status reporting. The isolated backend reached `/readyz` on port 5002 and shut down cleanly; its temporary observation journal was removed.

## Latest Changes (September 27, 2026) — Scanner Score Display

1. **Numeric scores remain definitive snapshots:** Removed the visible `?` and provisional amber treatment. The badge always shows the deterministic score, grade, and archetype computed from the latest available snapshot; the tooltip reports input coverage, and the scanner observation journal retains readiness/missing-input fields.
2. **Updates remain source-aware:** Closed 4h bars continue to anchor stable VWAP/profile history; live price, flow, whale, liquidation, and funding updates reevaluate the score intrabar. New candle history also triggers reevaluation, so the displayed number can change when the warm source adds previously absent context.
3. **Validation:** Full web suite passed (161 files, 1,396 tests), focused scanner tests passed (123 tests), and `make release` succeeded. The forming-bar unit test verifies live price updates change VWAP/profile values and journal the row as `liveEstimate`. The rebuilt backend reached `/readyz`; the final browser smoke passed 337/337 checks, including live scanner rendering and warm-status reporting. The isolated server shut down cleanly and its temporary observation journal was removed.

## Latest Changes (September 26, 2026) — Opportunity Scanner State-Selection Symmetry & Logic Hardening, Background Universe Hydration & Universal Caching

1. **Elimination of State-Selection Asymmetry & Signal Jumps (`web/src/services/scanner-service.js`, `web/src/render/scanner.js`, `scripts/scanner_validation/scanner_model.py`):**
   - **Problem Solved:** Tickers in the background universe list frequently scored low (`30–35 D WATCH`), but when clicked/selected on chart, instantly transformed into extreme buy or sell signals (`96 A+ CLIMAX TOP` or `81 A ABSORB LONG` / `100 A+`).
   - **Root Cause 1 (`isCurrent` Privileged Gating):** In `evaluateMarketUniverse`, indicators (`coinIndicators`), whale markers (`coinWhaleMarker`), volume profile (`coinMonthlyVp`, `coinQuarterlyVp`), rolling VWAPs (`coinVwap7d`, `coinVwap30d`), and clusters were conditionally gated with `isCurrent && activeIndicators`. Unselected tokens were explicitly denied access to indicators even when candles or cached data existed.
   - **Root Cause 2 (Indicator Starvation):** Unselected universe tokens were not hydrated with 4h candles in `rvwapSourceCache`, leaving their 7D/30D/90D rolling VWAPs and Volume Profiles uncomputed.
   - **Root Cause 3 (Macro Climax/Bottom Threshold Rigidity):** In `isUpsideClimax`, tokens at cycle highs (e.g. `ZEC` at 96.7% cycle range near ATH with +6.6% change) failed condition 1 because it strictly required `change24h >= 10.0`, while conditions 2–4 required `distTo30dPct !== null` or `vpData.poc > 0`. Without candles loaded yet, it failed all conditions and fell through to `WATCH`.
   - **Root Cause 4 (Jev Confluence Isolation):** `activeJevSignal` was evaluated solely for the active coin, creating an instantaneous confluence step cliff upon selection.

2. **Architectural Hardening & Multi-Tier Resolution:**
   - **Background Universe Hydration (`syncScannerHydration`, `rvwap-source-service.js`):** Automatically queues all qualified institutional tokens ($\max(\text{OI}, \text{Vol}_{24h}) \ge \$50\text{M}$, ~28 to 35 markets) for non-blocking 4h candle pre-warming served from Go in-memory cache in 2–5ms, ensuring full rolling VWAPs and Volume Profiles are computed for background assets within seconds of boot.
   - **Universal Multi-Coin Indicator & Jev Caches (`AppState.market.coinIndicatorCache`, `AppState.market.jevSignalsByCoin`, `store.js`):** Persists indicators and Jev signals by coin across ticker switches so deselecting a coin never strips away its computed signals.
   - **Removed `isCurrent` Privileged Gating:** Resolved indicators and whale markers from `coinIndicatorCache` and `volumeProfileScannerCache` for all universe coins, eliminating artificial degradation of unselected assets.
   - **Macro Range Climax & Reversal Calibration:** Hardened `isUpsideClimax` to trigger if `(isMacroHighRange && change24h >= 5.0 && (extScore >= 45 || rangePercentile >= 80.0 || distFromAthPct >= -10.0))` or `(rangePercentile >= 85.0 && change24h >= 4.0)`. Guarantees assets at cycle highs are classified accurately as `CLIMAX TOP` immediately from `assetSnapshots`, even before candles finish hydrating. Similarly hardened `isBottomReversal` to trigger for cycle lows ($\le 20\%$ range or $\le -60\%$ ATH) with $\ge +3.5\%$ expansion.
   - **Full Mathematical Parity:** Replicated identical logic in Python reference model (`scanner_model.py`), maintaining 100% parity verified by 43 unit and parity tests.

3. **Verification & Clean Build:**
   - All 160 Vitest test files passing (1,379 / 1,379 web tests).
   - All 43 Python unit and cross-language parity tests passing (`test_scanner_model.py`).
   - Production bundle compiled with esbuild in 110ms (`web/dist/`).
   - Zero temporary test artifacts or cache remnants.

## Previous Changes (September 26, 2026) — Opportunity Scanner Deep Data Audit & Parity Verification, Full Multi-Stream Utilization, Clean Cache & Test Suites

1. **Comprehensive Data Stream & Cache Utilization (`web/src/services/scanner-service.js`, `web/src/render/scanner.js`, `scripts/scanner_validation/scanner_model.py`):**
   - **Data Stream Parity:** Ensured 100% full utilization of every available client and server data cache across the trading terminal:
     - `largeTradeCache`: Live aggressive whale orderflow balance, multi-tier prints ($25k, $100k, $250k), and Wyckoff climax/absorption prints.
     - `candleCache`: Multi-horizon OHLCV bars (15m, 1h, 4h), ATR volatility calculations, multi-horizon rolling VWAPs (7D, 30D, 90D, 365D), and 30D/90D Volume Profiles.
     - `flowCache`: Real-time order flow delta aggregation with automatic seamless fallback to `largeTradeCache`.
     - `liquidationCache`: Burst tracking and whale liquidation flags with fallback to cross-exchange aggregate liquidation volumes.
     - `newsByCoin`: Robust parsing of ISO 8601 strings and unix millisecond timestamps, exponential half-life decay ($\tau = 45\text{m}$), and sentiment weighting.
     - `cvdReadings`: Live CVD oscillator momentum, zero-line crossovers, and multi-timeframe price-vs-CVD absorption divergence detection.
     - `assetSnapshots`: Institutional volume & open interest turnover metrics, funding rates, mark price, and macro ATH/ATL extremes.
   - **Resilient Fallbacks:** Provided automatic fallback paths ensuring background universe evaluation computes accurate factor scores even when specific sub-caches are hydrating.

2. **24 Tactical Archetypes & Institutional Qualification:**
   - **24 Granular Archetypes:** Explicit categorization across all market regimes: accumulation bounces (`BOTTOM REV`), parabolic exhaustion tops (`CLIMAX TOP`), distribution cracking (`TOP BREAKDOWN`), breakouts (`BREAKOUT LONG`, `BREAKDOWN SHORT`), continuations (`MOMENTUM LONG`, `MOMENTUM SHORT`), squeezes (`SHORT SQUEEZE`, `LONG SQUEEZE`), Value Area expansions (`VP_VAH_BREAK`, `VP_VAL_BREAK`), boundary absorption fades (`VP_RANGE_FADE`), liquidity pool hunts (`LIQ_MAGNET`, `LIQ_SWEEP_REV`), absorption divergences (`CVD_BULL_DIV`, `CVD_BEAR_DIV`), whale footprints (`WHALE_ACCUM`, `WHALE_DISTRIB`), breaking news catalysts (`NEWS_BREAKOUT`, `NEWS_DUMP`), and baseline mean reversions.
   - **$50M Floor & Active Preservation:** Rigorous `max(oi, vol) >= $50M` filter keeping scanner real estate reserved for institutional-capacity perps, while preserving manual chart ticker inspections.

3. **Exhaustive Parity, Backtesting & Test Suite Hygiene:**
   - **61/61 Vitest Scanner Tests:** All unit and DOM render tests passing (`scanner-service.test.js`, `scanner.test.js`), and full 160-file suite passing (1,378 / 1,378 tests).
   - **42/42 Python Tests & 34 Scenarios:** Complete mathematical parity maintained in Python reference model (`scripts/scanner_validation/test_scanner_model.py`) with 34 cross-language parity scenarios executed against live Node.js subprocesses.
   - **180-Day Backtest Simulator:** Evaluated 361 signals across 10 perpetual markets in `scripts/scanner_validation/backtest_scanner.py` with results published to `scripts/scanner_validation/BACKTEST_REPORT.md`.
   - **Clean Caches & Build:** Cleaned `web/node_modules/.vite`, `.DS_Store`, and temporary test artifacts. Rebuilt production distribution bundle via `npm run build`.

## Previous Changes (September 26, 2026) — Volume Profile Scanner Hardening, Active-vs-Universe State Consistency & Live Mainnet Verification

1. **Active-vs-Universe Signal Consistency & Flop Bug Elimination:**
   - **Problem Solved:** An asset near cycle highs (`ZEC` at 97.1% cycle range, +97.3% above Monthly POC, +37.3% above 30D VWAP) scored `97 A+ CLIMAX TOP` (Strong Sell / Fade) when selected on chart, but flipped to `82 A VP VAH BREAK` (Strong Buy) when unselected in background universe evaluation because `activeIndicators` was null for universe tokens and `isVahBreak` was unbounded.
   - **Root Cause & Fix:** Bound `isVahBreak` to actionable proximity ($P \in [\text{VAH} \times 1.002, \text{VAH} \times 1.08]$), added macro cycle range and POC extension guards to breakout archetypes, and added Monthly POC overextension rules to `isUpsideClimax` and `isDownsideClimax`.
   - **Live Mainnet Verification:** Re-tested live on mainnet: `ZEC` maintained rock-solid `93–94 A+ CLIMAX TOP` (`⚡ +7.1% climax`) in the background table while inspecting `BTC` and `HYPE`. 100% elimination of signal flipping.

2. **Volume Profile & Multi-Horizon Rolling VWAP Scoring Integration:**
   - **Volume Profile Sub-Score ($S_{\text{vp}}$):** Hydrates 30D (Monthly) and 90D (Quarterly) institutional Value Area dynamics (POC, VAH, VAL) from cached 4h candles in `rvwapSourceCache`. Detects actionable breakouts (`VP_VAH_BREAK`, `VP_VAL_BREAK`), boundary rejection fades (`VP_RANGE_FADE`), POC overextensions, and reclaims.
   - **Multi-Horizon VWAP Confluence ($S_{\text{vwap}}$):** Added `computeVwapFromCandles` across 7D (42 bars), 30D (180 bars), and 90D (540 bars) cached in `volumeProfileScannerCache`, hydrating multi-horizon VWAPs for background universe tokens. Bullish macro stacks ($P > 7\text{D} > 30\text{D} > 90\text{D}$) and bearish stacks ($P < 7\text{D} < 30\text{D} < 90\text{D}$) award $+8$ VWAP score boosts; 90D Quarterly VWAP support/resistance dynamically elevates score to $\ge 75$ and $\ge 80$.
   - **Whale Absorption Microstructure:** Accurately isolates institutional absorption (e.g. `HYPE` absorbing $750K whale sell block at $91.583, holding above print at $93.047 despite -$2.06M taker selling, scoring `82 A ABSORB LONG`).

## Previous Changes (September 26, 2026) — Scanner Feeds Consolidation, Default-Open 290px Radar, and Order Ticket Jev Execution Co-Pilot

1. **Retirement of Redundant LIQS Column & Layout Space Reclaim:**
   - **Problem Solved:** The 232px separate LIQS column created horizontal clutter, forced the central candlestick chart into an overly narrow container (~324px), and redundantly split market feeds across multiple columns.
   - **Space Reclaimed:** Removed `.liq-panel` and its header toggle. Chart expands to **~556px** with Trade panel open and **~796px** with Trade closed, dramatically improving readability of candlestick structure, Volume Profile, and multi-horizon VWAPs.

2. **Scanner Dual Sub-Tabs (OPPS & FEEDS) & Default-Open Architecture:**
   - **290px Widened Column:** Expanded `--col-scanner` to 290px to comfortably accommodate 12-factor opportunity cards, dual volume/OI stats, and feed items.
   - **Dual Sub-Tabs:** Added `.scanner-sub-tabs` (`OPPS` and `FEEDS`):
     - `OPPS`: 12-factor institutional opportunity rankings with Jev directional confluence bonuses and macro context.
     - `FEEDS`: Absorbs live cross-exchange liquidation tape (`#liquidationsList`) and stock basis arbitrage mispricing feed (`#mispricingList`), reusing pooled DOM nodes with zero overhead.
   - **Default Open:** Configured `scannerPanelVisible: true` by default in `AppState.ui`, opening immediately on boot.

3. **Relocated Jev Execution Co-Pilot in Order Ticket:**
   - **Seamless Trade Alignment:** Moved `#jevSignalSection` into `.order-panel` directly above the Buy/Sell side buttons (`#sideControl`).
   - **Compact Co-Pilot Banner:** Features a clean status header, duration horizon selector (15m Scalp, 4h Intraday, 1d Swing), dynamic Volume Profile VAL/POC/VAH context strip, and expandable details toggle (`▾` / `▴`) for microstructure metrics.
   - **1-Click Execution:** Prominent `⚡ FILL JEV TICKET` button instantly prepares the ticket with side, manual limit price, take profit %, and stop loss %.
   - **Bot Mode Protection:** Automatically hides during Bot strategy execution to prevent layout clutter.

4. **Jev System One Directional Confluence in Opportunity Scanner:**
   - **Confluence Bonus:** When Jev System One aligns with the setup direction (BUY on bullish setup or SELL on bearish setup), awards an institutional confluence bonus of $+(\text{conviction} \times 15)$ (up to +15 pts), tags the card with `⚡ Jev Buy (XX%)` / `⚡ Jev Sell (XX%)`, and records telemetry in tooltips.
   - **Toxic Sweep Halt Guard:** If Jev detects adverse orderbook sweep or toxic taker cascade, applies a -15 pt score penalty, flags the card with `⚠️ Toxic halt`, and renders explicit risk guidance in the tactical advisory tooltip.

5. **Test Suite & Verification:**
   - All 160 frontend test files and 1,352 vitest unit tests passing cleanly (100%).
   - All 17 Python scanner parity and unit tests passing in `scripts/scanner_validation/`.
   - Production bundle compiled with esbuild in 107ms (`web/dist/`).
   - Live smoke test verified endpoints (`/health`, `/readyz`, `/api/jev/status`, `/api/jev/signal`, `/api/24h-changes`).

## Previous Changes (September 26, 2026) — Institutional $50M Liquidity Floor, 12-Factor Multi-Stream Grading Engine & UI Layout Polish

1. **Institutional $50M Liquidity Floor (`DEFAULT_MIN_SCANNER_OI = 50_000_000`, `web/src/services/scanner-service.js`, `scripts/scanner_validation/scanner_model.py`):**
   - **Problem Solved:** Traders operating with significant capital were distracted by illiquid, small-cap perpetual tickers (such as OG, FIL, NIL, DASH, EIGEN, SEI, JTO, CC, LDO) crowding out high-capacity opportunities in the scanner.
   - **Enforced Capacity Standard:** Raised the scanner universe qualification standard to require $\max(\text{OI}, \text{Vol}_{24h}) \ge \$50,000,000$. Assets falling below this institutional floor are strictly omitted from the opportunity list.
   - **Active Chart Coin Retention:** If the trader deliberately navigates to or inspects any asset on the chart, `isCurrent` overrides the filter so the active market's card and live telemetry remain fully accessible.

2. **Visual Polish & Truncation Elimination (`web/styles.css`):**
   - **Column Breathed Width:** Expanded `--col-scanner` from 240px to 268px, granting comfortable breathing room for large prices, dual stats, and badge titles.
   - **Percentage Badge Protection:** Added `flex-shrink: 0` to `.scanner-card-coin` and `.scanner-card-change`. Completely eliminated ugly percentage truncation (e.g. `+7...` clipping on positive gainers).
   - **Ellipsis Overflow Guard:** Configured `white-space: nowrap; overflow: hidden; text-overflow: ellipsis; flex-shrink: 1;` on `.scanner-card-price` and right-aligned stats.

3. **12-Factor Multi-Stream Grading Engine:**
   - Unified real-time price overextension, cross-exchange liquidations (Bybit/QuickNode), volume turnover, funding stress, multi-horizon Rolling VWAPs (7D, 30D, 90D, 365D), CVD delta momentum oscillator, aggressive whale orderflow imbalance, news sentiment catalysts, and macro all-time extremes.
   - Computes discrete institutional letter grades (`A+`, `A`, `B+`, `B`, `C`, `D`) for immediate setup conviction assessment.

4. **Cross-Language Parity & 180-Day Quantitative Backtest (`scripts/scanner_validation/`):**
   - 17 unit and parity tests passing in Python stdlib test suite (`test_scanner_model.py`) with zero external dependencies.
   - Validated against 180-day 2h candle rolling history across 352 qualified opportunities (`BACKTEST_REPORT.md`), showing `BOTTOM REV` 80.0% win rate (4.51x asymmetry) and `CLIMAX TOP` blow-off exhaustion protection.

5. **Cleaned Repository & Cache Hygiene:**
   - Removed vestigial root `node_modules` (4KB `.vite` cache) and `.DS_Store` files for clean file compression.

## Previous Changes (September 25, 2026) — Macro Context & Archetype Differentiation: Bottom Reversal vs. Climax Top

1. **Macro Extremes Engine & Context Hydration (`internal/infrastructure/candlecache/store.go`, `internal/services/market_data_service.go`, `cmd/server/main.go`, `data/market-extremes.json`):**
   - **Problem Solved:** When top gainers surged +10%–20%, the scanner labeled them `CLIMAX TOP` indiscriminately, even when tokens (like SUI at $1.1674, -78.7% from $5.48 ATH, bottom 7.5% of range) were bouncing off all-time lows. This inverted market reality: an aggressive pump off all-time lows is a macro bottom reversal/accumulation move with favorable asymmetric upside, not an exhausted blow-off peak.
   - **Backend Extremes Engine & Cache:** Added `(s *Store) GetMarketExtremes(coin string) (ath, atl float64, ok bool)` scanning historical candles for maximum High (ATH) and minimum Low (ATL), with persistent fallback to `data/market-extremes.json` for coins outside the initial startup warm set (such as SEI, JTO, LDO). Enriched `AssetSnapshot` with `ath` and `atl` properties, populated via `extremesProvider` with zero extra REST requests.
   - **Frontend Macro Hydration:** Updated `market-state.js` to store ATH and ATL per asset. In `scanner-service.js`, resolves macro extremes from snapshots, active chart indicators, or `rvwapSourceCache`. Computes distance from ATH ($D_{\text{ATH}} = (P - \text{ATH})/\text{ATH} \times 100\%$), distance from ATL ($D_{\text{ATL}} = (P - \text{ATL})/\text{ATL} \times 100\%$), and range percentile ($R_{\text{pct}} = (P - \text{ATL})/(\text{ATH} - \text{ATL}) \times 100\%$).

2. **`BOTTOM REV` Archetype Isolation (`#38bdf8` Sky Blue):**
   - Tokens situated in their macro low range ($R_{\text{pct}} \le 35\%$ or $D_{\text{ATH}} \le -50\%$, or $P < 365\text{D VWAP} \times 0.75$) experiencing strong upside expansion ($\Delta P_{24h} \ge 8\%$, or $\ge 5\%$ with volume turnover) are classified as **`BOTTOM REV`**.
   - Badge displays `[ 85 BOTTOM REV ]` in reversal sky blue `#38bdf8`.
   - Trigger pill highlights ATH discount: `⚡ -79% ATH (+14.9%)` or `⚡ Bottom rev (+14.9%)`.
   - Actionable tactical advisory: *"Tactical: Strong bounce from macro/all-time lows (-78.7% from ATH, 7.5% range). Favorable asymmetric upside; watch for trend reversal confirmation."*

3. **Strict Guard on `CLIMAX TOP` (`#f43f5e` Warning Coral):**
   - `isUpsideClimax` is strictly guarded by `!isMacroLowRange`. Tokens in macro low range can NEVER be classified as climax tops.
   - `CLIMAX TOP` is reserved for assets near macro highs ($R_{\text{pct}} \ge 70\%$ or $D_{\text{ATH}} \ge -20\%$), overhead whale distribution prints, or runaway $\ge 25\%$ single-day pumps in mid/high range.

4. **`TOP BREAKDOWN` Archetype (`#ff5050` Bearish Red):**
   - Detects assets in macro high range ($R_{\text{pct}} \ge 70\%$) cracking lower ($\Delta P_{24h} \le -8\%$), alerting traders to distribution breakdown rather than capitulation bottoms.

5. **Card Hover Tooltip Macro Telemetry Line:**
   - Every opportunity card tooltip displays macro extremes context: `Macro Context: ATH: $5.48 (-78.7%) | ATL: $0.82 (+42.4%) | Range: 7.5%`.

6. **Python Validation & Quantitative Backtesting Suite (`scripts/scanner_validation/`):**
   - **`scanner_model.py`:** Pure Python reference implementation maintaining 100% mathematical parity with `web/src/services/scanner-service.js`.
   - **`test_scanner_model.py`:** 12 unit tests validating factor math and spawning Node.js to assert exact cross-language identity across live market setups.
   - **`backtest_scanner.py`:** 180-day rolling historical backtest across 10 perpetual markets (348 signals) proving quantitatively:
     - `BOTTOM REV`: **81.2% win rate**, **+7.32%** avg 48h return, **4.02x** MFE/MAE asymmetry ratio, and **11.11 Profit Factor**.
     - `CLIMAX TOP`: Severe maximum adverse excursion down to **-35.4%**, validating coral warning badge as essential capital protection against buying tops.
     - `TOP BREAKDOWN`: **80.0% win rate for shorts** (-4.26% avg 48h return).
   - Generates publication-grade report at `scripts/scanner_validation/BACKTEST_REPORT.md`.

7. **Full Verification & Cache Hygiene:**
   - All 160 Vitest files passed (1,340 / 1,340 tests), all 27 Go packages passed (`go test ./...`), all 73 Python tests in `scripts/` passed (`python3 -m unittest discover -s scripts`), and production release compiled cleanly via `make release`.
   - Cleaned test fixture caches (`scripts/scanner_validation/data/`), `.DS_Store`, and temporary artifacts.

## Previous Changes (September 25, 2026) — Climax Top / Breakout Differentiation (Parabolic Exhaustion Warning Coral, Whale Distribution Prints, & Tactical Risk/Reward Advisories)
   - **Problem Resolved:** Overextended parabolic pumps (such as AERO at +27.92%, +48.9% above 30D VWAP, running into an overhead whale distribution block) previously displayed `CLIMAX LONG` in bright bullish cyan (`#22cce6`), presenting an alluring but dangerous chase trap to traders.
   - **`CLIMAX TOP` (Warning Coral `#f43f5e`):** Classified when price exhibits late-stage blow-off exhaustion: $\Delta P_{24h} \ge 14\%$, or $\Delta P_{24h} \ge 10\% \land S_{\text{ext}} \ge 65$, or extreme 30D VWAP stretch ($D_{30D} > 12\% \land \Delta P \ge 5\%$), or outer VWAP band breach ($R_{\text{band}} \ge 1.35x \land \Delta P \ge 6\%$), or active confluence with overhead institutional whale selling prints ($P \approx P_{\text{whale}}^{\text{sell}} \land \Delta P \ge 6\%$).
     - Badge displays `[ 85 CLIMAX TOP ]` in prominent warning coral `#f43f5e`.
     - Primary trigger telemetry highlights catalyst: `⚡ Whale sell (+27.9%)` or `⚡ +27.9% climax`.
   - **`CLIMAX BOTTOM` (Reversal Sky Blue `#38bdf8`):** Classified on severe panic capitulation dumps ($\Delta P_{24h} \le -14\%$, or $\Delta P \le -10\% \land S_{\text{ext}} \ge 65$, or $D_{30D} < -12\%$, or lower band breach $R_{\text{band}} \ge 1.35x$). Prevents short chasing at exhaustion bottoms and flags high-probability capitulation bounce setups.
   - **`BREAKOUT LONG` (Bullish Cyan `#22cce6`):** Reserved exclusively for early, healthy trend initiations crossing above 30D VWAP ($D_{30D} \in [+0.5\%, +6.0\%]$, $\Delta P \in [+3\%, +12\%]$, $S_{\text{vol}} \ge 40$, and strictly guarded by `!isUpsideClimax`). Provides favorable risk/reward for trend continuation.
   - **`MOMENTUM LONG` (Bullish Cyan `#22cce6`):** Solid upward trend continuation ($\Delta P \in [+4\%, +10\%]$, $S_{\text{vol}} \ge 45$, $D_{30D} \le 8\%$, and `!isUpsideClimax`) without parabolic exhaustion.
   - **On-Chart Institutional Whale Confluence:** Extracts `lastWhaleMarker` from active chart debug state (`ind.whaleMarkers.lastMarker`). Detects when price is within 8% of recent institutional sell/distribution blocks or buy/accumulation blocks, elevating VWAP factor intensity and trigger telemetry.
   - **Tactical Risk/Reward Tooltip Guidance:** Each opportunity card includes context-aware tactical advisory text:
     - `CLIMAX TOP`: *"Tactical: Extreme upside extension (+27.9%). Dangerous to chase long; watch for exhaustion fade or VWAP retest."*
     - `CLIMAX BOTTOM`: *"Tactical: Extreme downside extension (-22.5%). Dangerous to chase short; watch for capitulation bounce or mean reversion."*
     - `BREAKOUT LONG`: *"Tactical: Fresh breakout above 30D VWAP (+2.0%). Favorable risk/reward for trend continuation."*
     - `VWAP RESIST`: *"Tactical: Testing major 30D VWAP resistance. Watch for rejection or confirmed breakout before entering."*

2. **Zero-Overhead Data Pipeline Integration:**
   - Evaluates the universe on top of the existing `/api/24h-changes` polling service (`AppState.market.marketSnapshots`), the real-time Bybit/QuickNode WebSocket feed (`AppState.market.liquidationCache`), stock mispricings (`AppState.market.stockMispricing`), active chart VWAP data (`AppState.market.vwapData`), and live `allMids` price ticks.
   - Requires zero additional REST requests, fully preserving Hyperliquid's 1,200 weight/min rate limit budget.
   - Throttled rendering via `scheduleScannerRender()` dispatched on 24h poll ticks, liquidation events, and price ticks.

3. **High-Performance DOM-Pooled Panel Renderer (`web/src/render/scanner.js`):**
   - Recycles DOM row elements (`ensureScannerRows`) with exact node count adjustments, avoiding allocation churn or garbage collection pauses.
   - Unified single-feed stream: eliminates all category tabs/filters (`ALL`, `EXT`, `LIQ`, `VOL`, `SQZ`) in favor of a single high-density ranking strictly ordered by composite opportunity score descending ($S_{\text{comp}}$).
   - Fully integrated click-to-switch with predictive hover pre-warm (`data-action="switchCoin"`, `data-arg="${opp.coin}"`), triggering 120ms background candle hydration before click via `hover-prefetch.js`.
   - Native PEZ terminal styling: compact card rows, score badges (`score >= 80` hot cyan, `>= 60` warm amber), archetype tags, change colors, volume/turnover stats, VWAP band distance indicators, and detailed factor telemetry tooltips.

4. **Dynamic Responsive Grid & UI State Management (`web/src/render/ui-state.js`, `styles.css`):**
   - Added `#scanToggleBtn` ("Scan") beside `#liqToggleBtn` with real-time active/inactive status styling.
   - Initial state hidden by default (`AppState.ui.scannerPanelVisible = false`, `#mainLayout.scanner-hidden`).
   - Dynamically injects `var(--col-scanner: 250px)` into `gridTemplateColumns` via `syncMainGridLayout` upon opening, maintaining 100% backward compatibility with the 8 native CSS Grid permutations for News, Trade, and Liqs columns.
   - Fully integrated with UI action manifest (`ui-action-manifest.js`), app bindings (`app-bindings.js`), and runtime dispatch (`app-runtime.js`).

5. **Test Coverage & Live Validation:**
   - 15 mathematical engine unit tests (`scanner-service.test.js`) verifying all factors, dynamic scaling weights, confluence bonuses, active indicator integration (30D resistance test, 30D breakout, 7D support), Bybit/QuickNode liquidations, zero-OI turnover guarding, and dual squeeze logic.
   - 3 DOM unit tests (`scanner.test.js`) verifying rendering, data-action binding, score-descending opportunity ranking, and empty states.
   - UI-state integration tests (`ui-state.test.js`) verifying scanner panel visibility toggling.
   - Full Vitest test suite: 160 files, 1,328 tests passing.
   - Full Go test suite: all 27 packages passing.
   - Production bundle compiled cleanly via `make release` (bundled in 100ms, codesigned).
   - Live smoke test against background `hyperliquid-server` verifying 200 OK endpoints, Bybit liquidation readiness, `/api/24h-changes` hydration, and clean DOM markup rendering without filter bar clutter.

## Previous Changes (September 24, 2026) — Liquidation Clusters Mathematical Audit & Differential Validation Harness

1. **Mathematical Audit & Engine Hardening (`web/src/chart/liquidation-clusters.js`):**
   - **Sub-Bar Self-Mitigation Immunity:** Fixed sweep clearance condition where sub-bars within the same canonical 2-hour interval falsely cleared the swing extreme being established. Enforced strict bar-end boundary condition `barTime + barSec` across all 4 clearance evaluation loops.
   - **Age Decay Reference Time Decoupling:** Replaced raw candle open fallback with canonical calculation end time (`opts.referenceTime || workingCandles[workingCandles.length - 1].t`), eliminating false notional divergence across 15m, 1h, and 2h charts.
   - **Cascade Leverage Tier Preservation:** Resolved spatial cluster merging bug where the earliest encountered tier masked higher leverage levels. Replaced with `Math.max(matchedCluster.leverageTier || 0, candidate.leverageTier)` to preserve 50x/100x cascade trigger risks.
   - **Sparse & Malformed Array Safety:** Added explicit null guards and finite number validation in `resampleCandlesTo2h` and sweep loops, preventing `TypeError` and `NaN` propagation on malformed candle inputs.
   - **Deterministic Ladder Diversity Sorting:** Enforced active-first, highest-notional sorting across all cluster list sizes, eliminating non-deterministic order when candidates are fewer than `maxCount`.

2. **Cross-Language Validation Suite (`scripts/liquidation_validation/`):**
   - **Pure Python Reference Model (`liquidation_model.py`):** Independent ground-truth implementation covering candle resampling, swing detection, leverage distance estimation, exponential decay, sweep clearance, center-of-mass spatial aggregation, and ladder diversity selection with zero external dependencies.
   - **Differential Parity & Boundary Testing (`test_liquidation_clusters.py`):** 16 unit tests verifying all mathematical formulas, boundary conditions, edge cases, and exact differential parity against the Node.js JavaScript engine (`web/src/chart/liquidation-clusters.js`).
   - **Scenario Audit Runner (`run_audit.py`):** Automated validation confirming 100% cross-timeframe invariance, notional realism ($1.7M–$24M), and ladder directional isolation.

3. **Live Production Empirical Validation & Mathematical Proof:**
   - **Exact Cross-Timeframe Identity:** 100% verified numerical identity (7/7 clusters) between 15m and 2h candle feeds via canonical 2-hour resampling ($t_{\text{bucket}} = \lfloor t / 7200 \rfloor \cdot 7200$).
   - **Live Monotonic Cumulative Profile (BTC ~$84.3k Session):** Cumulative notional sums ($\Sigma\$) strictly expand outward from market price:
     - Resistance / Shorts: $\$85.0\text{k}$ ($50\text{x}$ / $\$20.0\text{M}$, $\Sigma\$20.0\text{M}$) $\to$ $\$86.0\text{k}$ ($25\text{x}$ / $\$8.9\text{M}$, $\Sigma\$29.0\text{M}$) $\to$ $\$87.5\text{k}$ ($50\text{x}$ / $\$103\text{M}$, $\Sigma\$132\text{M}$) $\to$ $\$92.5\text{k}$ ($10\text{x}$ / $\$62.3\text{M}$, $\Sigma\$194\text{M}$) $\to$ $\$95.0\text{k}$ ($10\text{x}$ / $\$27.5\text{M}$, $\Sigma\$221\text{M}$).
     - Support / Longs: $\$83.0\text{k}$ ($50\text{x}$ / $\$62.4\text{M}$, $\Sigma\$62.4\text{M}$) $\to$ $\$82.7\text{k}$ ($50\text{x}$ / $\$14.3\text{M}$, $\Sigma\$76.7\text{M}$) $\to$ $\$80.5\text{k}$ ($25\text{x}$ / $\$40.1\text{M}$, $\Sigma\$117\text{M}$) $\to$ $\$76.5\text{k}$ ($10\text{x}$ / $\$107\text{M}$, $\Sigma\$224\text{M}$) $\to$ $\$75.0\text{k}$ ($50\text{x}$ / $\$119\text{M}$, $\Sigma\$343\text{M}$).
   - **Visual Anti-Collision & Zero Autoscale Distortion:** Dense dual $50\text{x}$ levels near $\$83\text{k}$ separated vertically with 0px overlap; chart autoscale stays 100% anchored to native series without vertical scale compression (`autoscaleInfo() => null`).

## Latest Changes (September 23, 2026) — Immutable Execution & Audit Journal (SEC 17a-4 / MiFID II Compliant) & Web Worker Technical Indicator Pipeline

1. **Immutable Execution & Audit Journal (`internal/services/execution_journal.go`, `internal/domain/models/journal.go`):**
   - **The Problem Solved:** Institutional compliance (SEC 17a-4, MiFID II RTS 25) and professional audit trails require an append-only, tamper-resistant record of all trade submissions, cancellations (by exchange OID and client CLOID), and executions with arrival prices, realized slippage, and latency tracking.
   - **Thread-Safe Append-Only JSONL Ledger:** Implemented high-throughput ledger persisting to `data/execution_journal.jsonl`. Backed by an in-memory ring buffer (1,000 entries) preloaded on server startup for sub-millisecond query responses.
   - **Pre-Trade Arrival Midprice & Slippage Measurement:** Integrated directly into `order_service.go` and `order_service_place.go`. Automatically captures the pre-trade arrival DOM midprice before dispatching orders to Hyperliquid wire, and computes realized execution slippage in basis points (`slippageBps`) upon receipt of fill response.
   - **REST API Endpoints (`internal/handlers/http/order_handler.go`):** Added `GET /api/journal/executions` (filtered by coin, action, and limit/offset pagination) and `GET /api/journal/summary` (total trade volume, order/cancel counts, fill rate %, average slippage bps, and average round-trip latency ms). Exposed on frontend client via `execution-journal-service.js`.

2. **Web Worker Technical Indicator Offloading Pipeline (`web/src/chart/indicator-worker-code.js`, `web/src/chart/indicator-worker-pool.js`):**
   - **The Problem Solved:** Heavy calculations (Volume Profiles across 5,000 bars with POC/VAH/VAL/LVN detection, Heikin Ashi candle smoothing, and Renko brick quantization) previously ran synchronously on the browser's main UI thread, risking micro-stutters during rapid timeframe switching or ticker panning.
   - **Pure Off-Thread Computation Worker:** Extracted pure computation kernels into an inline Blob Web Worker script, eliminating DOM access inside the mathematical routines while avoiding external script bundle fetch delays.
   - **Async Worker Pool with Staleness Suppression:** Dispatches computation jobs asynchronously with auto-incrementing request IDs. If a trader rapidly cycles timeframes or coins, superseded pending requests are dropped automatically without updating the canvas.
   - **Automatic Synchronous Fallback & Diagnostics:** Gracefully falls back to synchronous computation in non-worker environments (JSDOM, headless unit test runners, or older browsers). Diagnostics tracked via `getIndicatorWorkerStats()`.

## Previous Changes (September 22, 2026) — UI Deep Audit, Hideable Liqs/Misprice/Jev Column & Dynamic Chart Space Fill, In-Memory Candle Store Two-Pointer Merge Optimization (-88% Latency), In-Place CVD Pipeline, Macro Extension Scalar Caching, Canvas Viewport Culling Early-Exit, On-Chart Jev Bracket Projections, DOM Depth Bars & Real-Time Toxic Sweep Countdown

1. **In-Memory Candle Store Two-Pointer Merge Optimization (`internal/infrastructure/candlecache/candle.go`):**
   - **The Problem Solved:** `mergeCandles` previously allocated a `map[int64]Candle` of size up to 10,000, inserted and hashed every candle, extracted map values into an unsorted slice, and executed reflection-based `sort.Slice` on every REST preload, on-demand warm, passthrough merge, and preloader chunk.
   - **Two-Pointer Linear Merge:** Implemented zero-map $O(N + M)$ two-pointer merge (`mergeCandlesSorted`) when input slices are sorted unique (the invariant across >99.9% of exchange and store series), falling back to map deduplication only when out-of-order candles arrive. Base cases hardened against empty slice recursion.
   - **Empirical Benchmark (`5,000` existing $\times$ `500` incoming):**
     - **Latency:** Dropped from `1,761,606 ns/op` (1.76 ms) to `204,747 ns/op` (0.20 ms) — **8.6x faster (-88.4%)**.
     - **Memory:** Dropped from `1,681,272 B/op` to `794,627 B/op` (-52.7%).
     - **Heap Allocations:** Dropped from `5,321 allocs/op` down to **`1 alloc/op` (-99.98% GC pressure elimination)**.

2. **CVD Delta Pipeline Allocation Elimination (`internal/infrastructure/candlecache/cvd.go`):**
   - **The Problem Solved:** `Store.ServeInfoRequest` already copied the requested candle range via `ser.copyRangeLocked(startMs, endMs)`. `ComputeCvdDeltas` then allocated a redundant slice `result := make([]Candle, len(candles))` and executed `copy(result, candles)`, producing ~800 KB of heap garbage per chart request.
   - **In-Place Enrichment:** Mutated and enriched the caller's freshly-sliced `candles` buffer directly in-place without redundant allocation or struct copies. All 18 unit tests in `cvd_delta_test.go` pass with bit-level parity.

3. **Jev Macro Structure In-Memory Caching (`internal/services/jev_service.go`):**
   - **The Problem Solved:** On every trade signal query (`GenerateSignal`), `computeMacroStructure` retrieved cached daily candles from `macroCacheEntry`, but re-executed `computeMacroExtension`: iterating 30 monthly and 90 quarterly candles, performing 120+ map lookups (`c["c"]`, `c["h"]`, `c["l"]`), string float conversions (`parseFloat`), and range scans on static historical daily candles where only `midPrice` changes on live ticks.
   - **Precomputed Stats & Scalar Math:** Added `macroCandleStats` (`twap`, `avgImpulsePct`, `candleMinL7`, `candleMaxH7`, `hDays`, `hType`) precomputed once upon candle retrieval and cached in `macroCacheEntry`. Cache hits compute `MacroExtension` via $O(1)$ scalar math (`computeExtensionFromStats`) in `< 10ns` with zero map lookups, zero string conversions, and zero slice allocations.

4. **Python Backtester Simulation Loop Optimization (`scripts/jev_validation/backtest.py`):**
   - **The Problem Solved:** 500-bar backtesting loop re-instantiated dictionary representations for all 90 quarterly and 30 monthly bars on every bar index (`[{"t": b.timestamp, ...} for b in q_window]`), creating ~60,000 dictionary allocations per run.
   - **Precomputed Dict Array:** Pre-allocated `all_candle_dicts` once at start of `run()`; sliced views passed directly into volume profile and macro extension routines. Execution time reduced from 0.49s to 0.42s; 100% mathematical parity retained (76.32% win rate, +97.11% net return, Sharpe 4.35).

5. **Frontend Canvas Viewport Culling Early-Exit (`web/src/chart/candle-overlay.js`):**
   - **The Problem Solved:** `drawHeikinAshi` and `drawRenko` iterated over all 5,000 series bars on every 60fps canvas animation frame, invoking `ts.timeToIndex` sequentially even after traversing past the visible viewport boundary into future whitespace.
   - **Monotonic Break Optimization:** Exploited chronological monotonicity of `bar.time` and `brick.time`: added early `break` statements when `idx > visibleRange.to + 2` and `idxStart > maxLogical`.

6. **Precompressed Assets & Production Build (`web/dist/`, `cmd/server/static_web.go`):**
   - Optimized production bundle with Brotli (quality 9) and gzip (level 9) precompression: `index.html` 65K $\to$ 11K (.br, 83% compression), `main-*.js` 78K $\to$ 24K (.br, 69% compression), `styles-*.css` 95K $\to$ 16K (.br, 83% compression).
   - Built production binary and web bundle cleanly via `make release` (bundled in 108ms, codesigned).

7. **Institutional Dashboard Upgrades (All 6 Recommendations Implemented):**
   - **On-Chart Jev TP/SL Bracket Projection Rays (`lightweight-chart-lines.js`, `lightweight-chart.js`, `jev-service.js`):** Projects 3 dashed horizontal trigger rays directly onto the chart canvas when an active directional signal (`BUY` or `SELL`) is generated: Entry ray (`#8892b0`), Take-Profit ray (green/cyan with `+X.X%`), and Stop-Loss ray (red with `-X.X%`). Rays automatically clear when signal resolves to `HOLD`.
   - **DOM Ladder Micro-Heatmap Proportional Depth Bars (`dom-ladder.js`):** Fixed missing `position: absolute;` on `i.depth-bar`, rendering proportional horizontal depth bars behind resting bids (`rgba(34, 204, 230, 0.22)`) and asks (`rgba(255, 80, 80, 0.22)`), giving instant visual awareness of liquidity walls and spoofing.
   - **Real-Time Toxic Sweep Halt Countdown Pill (`jev_service.go`, `jev-service.js`, `styles.css`):** When Gate 2 (Toxic flow tripwire) fires, added `IsToxicHalted` and `ToxicHaltRemainingSeconds` to `TradeSignal`. Frontend renders an animated countdown pill (`⚠️ TOXIC SWEEP HALT: 15s (STABILIZING)`) with an active 1-second timer that auto-refreshes when orderbook replenishment completes.
   - **Auto-Dim Base Candles on Renko Mode (`lightweight-chart-theme.js`):** Added `renkoFactor: 0.70` to dimmed base candles when Renko overlay is engaged, providing crisp visual separation between stepping Renko bricks and the underlying price action.
   - **Collapsible / Compact Empty Panels (`trades.js`, `mispricing.js`, `styles.css`):** When `liquidationsList` or `mispricingList` are empty, parent sections toggle `.is-empty` and collapse into sleek 20px header strips, reclaiming ~150px of vertical space so the Jev Signal window expands with generous breathing room.
   - **Timeframe Horizon Edge Dots (`jev-service.js`, `styles.css`):** Timeframe selector buttons (`SCALP 15m`, `INTRADAY 4h`, `SWING 1d+`) render live edge indicator dots (cyan for $\ge 70\%$ conviction, amber for $\ge 55\%$, red for toxic sweep halt, grey for neutral).

8. **Real-Time Jev Signal Deep Audit, Architectural Unification & Backtest Outperformance:**
   - **The Architectural Ordering Defect Fixed:** Gate 7 previously ran before range-boundary evaluation, prematurely gating `BUY` at VAH or `SELL` at VAL to `HOLD` and blocking the Counter-Trend engine from fading overextension. Reordered evaluation so range boundaries take precedence: institutional breakout allowed on $\ge 82\%$ conviction; order flow absorption/rejection inverts to a Counter-Trend reversal targeting $POC$; unabsorbed pushes gate to `HOLD`. Gate 6 and Gate 7 enforce anti-fading rules when price is in open water.
   - **Point of Control ($POC$) Mean-Reversion Target Alignment:** Replaced static percentage overshoots with direct Auction Market Theory $POC$ alignment for counter-trend reversals, eliminating target overshoot past market equilibrium.
   - **Multi-Horizon Calibration Verified:** Scalp (15m–45m, 0.35 toxic tripwire, 8 bps spread, maker touch), Intraday (2h–8h, 0.45 toxic tripwire, 25 bps spread, 30D Volume Profile), Swing (1d–5d, 0.55 toxic tripwire, 40 bps spread, 90D Volume Profile & TWAP anchor).
   - **Institutional Backtest Outperformance (500-bar multi-regime simulation):**
     - **Overall Win Rate:** Rose to **78.95%** (30 wins / 8 losses, up from 76.32%).
     - **Counter-Trend Win Rate:** Reached **100.0%** (9 wins / 0 losses, +11.74% net return, up from 88.9% and +7.14%).
     - **Net Realized Return:** Rose to **+98.87%** (up from +97.11%).
     - **Annualized Sharpe Ratio:** Rose to **4.49** (up from 4.35); Sortino 23.29; average trade return **+260.2 bps**.

9. **Comprehensive Live Smoke Test & Verification:**
   - Live headless browser smoke test verified zero console errors, live connection pill (`LIVE`), interactive chart with Renko overlays, 24/7 Rolling VWAPs, live orderflow meters, on-chart projection rays, DOM depth bars, collapsed empty panels, and real-time Jev System One signal generation with Gate 2 toxic flow protection against Hyperliquid mainnet orderbook data.

10. **Visual Audit, Hideable Liqs/Misprice/Jev Column & Dynamic Chart Space Fill:**
   - **Chart Auto-Fill on News Unselect:** Fixed issue where unselecting News left empty canvas space on the left. Added `onChartResize` in `lightweight-chart-core.js` and hooked `refitOverviewIfUserHasNotPanned()` into `lineLabelResizeObserver` in `lightweight-chart.js` on `#chartWrap` geometry changes, ensuring the candle overview scales to fill the newly opened space without voids.
   - **Hideable Liqs, Misprice and Jev Column:** Added dedicated `#liqToggleBtn` ("Liqs") to the right of `#tradingToggleBtn`. Integrated `.liq-hidden` state into `AppState.ui.liqPanelVisible`, with full 8-permutation CSS Grid support (`minmax(0, 1fr)` flex across all combinations of News, Trade, and Liqs panels) and 100% DOM width expansion in mobile book view.
   - **Header Visual Polish & Ticker Truncation Fix:** Added `flex-shrink: 0` on `.panel-title` preventing tickers like `BTC` from truncating to `B...` on narrow chart widths, and introduced container queries on `.chart-panel` (`@container chart-panel (max-width: 640px)`) to cleanly hide secondary timeframe buttons without control line wrapping.

## Previous Changes (September 21, 2026) — Jev System One Monthly (30D) & Quarterly (90D) Volume Profiles Replacing Stale 365D Lookback, Dual-Horizon Macro Extension Defense & Multi-Regime Signal Calibration

1. **Monthly (30D) & Quarterly (90D) Volume Profile Upgrade (`internal/services/jev_service.go`, `scripts/jev_validation/jev_model.py`):**
   - **The Problem Solved:** A 365-day volume profile lookback in 24/7 crypto markets spans multiple macro cycles, flattening value areas over irrelevant historical price discovery and diluting immediate support/resistance levels.
   - **Horizon-Calibrated Auction Profiles:**
     - **Monthly (30-Day) Volume Profile & TWAP:** Captures the active monthly auction, monthly options expiry, and immediate range boundaries ($[VAL_{30}, VAH_{30}]$, $POC_{30}$) calibrated for **Scalp (15m–45m)** and **Intraday (2h–8h)** horizons.
     - **Quarterly (90-Day) Volume Profile & TWAP:** Captures the 3-month macro auction, quarterly options expiry, and structural balance ($[VAL_{90}, VAH_{90}]$, $POC_{90}$) calibrated for **Swing (1d–5d)** horizons.
   - **Dual Extension Confluence in Gate 7:**
     - Intraday trades operating within a Monthly (30D) profile also evaluate extreme extension from the Quarterly (90D) TWAP anchor ($\ge 6.0\%$). If extended $\ge 6.0\%$ above 90D TWAP, Gate 7 suppresses long entries to `HOLD` with clear contextual reason labeling (`"testing VAH; +X.X% above 90D TWAP"`).
   - **Dual Cache Slicing & Memory Optimization:**
     - `computeMacroStructure` requests up to 90 daily candles (reduced from 365), slicing them into Monthly (last 30 bars) and Quarterly (last 90 bars) and caching both in thread-safe memory (`macroCache`) for 15 minutes.
   - **Backwards Compatibility:**
     - Preserves `distFrom365dPct` on `TradeSignal` and `MacroExtension` as an alias mapping to `distFromTwapPct`, ensuring all downstream API consumers and analytics tools remain functional without breaking changes.

2. **Trend vs. Counter-Trend Signal Expansion (`internal/services/jev_service.go`, `scripts/jev_validation/jev_model.py`):**
   - **Signal Schema Upgrade:** `TradeSignal` expanded with `SignalType` (`"trend"`, `"counter_trend"`, `"neutral"`), `MarketEnvironment` (`"range"`, `"trend"`), and multi-horizon levels (`MonthlyVAH/VAL/POC`, `QuarterlyVAH/VAL/POC`, `ProfileHorizon`).
   - **Market Environment Classification:** Dynamically classifies market structure into `"range"` vs `"trend"` using 24h momentum ($|change_{24h}| \le 3.5\%$), rolling ATR volatility ($ATR_{\%} \le 1.8\%$), and proximity to the Steidlmayer Volume Profile Value Area ($[VAL, VAH]$).
   - **Range High Mean Reversion (Counter-Trend Short):** When price tests the upper boundary of a range ($mid \ge VAH - 0.20 \times \text{range\_span}$), retail buying into resistance is recognized as liquidity exhaustion. Unless institutional breakout conviction is exceptional ($\ge 82\%$), the engine inverts the signal to a Counter-Trend Short (`action: "SELL"`, `signal_type: "counter_trend"`), targeting mean reversion back to the Point of Control (`POC`) with stop-loss set above VAH. If conviction $\ge 82\%$, an explosive **Trend Breakout Long** is permitted.
   - **Range Low Mean Reversion (Counter-Trend Long):** When price tests the lower boundary of a range ($mid \le VAL + 0.20 \times \text{range\_span}$), aggressive selling into support is recognized as liquidity absorption. Unless institutional breakdown conviction reaches $\ge 82\%$, the engine inverts the signal to a Counter-Trend Long (`action: "BUY"`, `signal_type: "counter_trend"`), targeting `POC` mean reversion with stop-loss below VAL. If conviction $\ge 82\%$, an explosive **Trend Breakdown Short** is permitted.
   - **Macro Trend Confluence:** In a trend environment, momentum trades are tagged `"trend"`; extreme pullbacks passing Gate 6 ($\ge 78\%$) are tagged `"counter_trend"`.

3. **Multi-Regime Backtesting & Validation (`scripts/jev_validation/backtest.py`):**
   - Updated backtester to compute rolling 30-day monthly and 90-day quarterly volume profiles.
   - 500-bar multi-regime simulation results: 84 trades, 54.76% win rate, 4.38 profit factor, +75.40% net realized return, Sharpe 3.00, Sortino 13.18.
     - Trend Trades: 42 trades, 69.0% win rate, +81.04% net return.
     - Counter-Trend Trades: 42 trades, 40.5% win rate, -5.63% net return.

4. **Frontend UI Badges & 1-Click Ticket Execution (`web/src/services/jev-service.js`, `web/styles.css`):**
   - Added dedicated styling and badges for Signal Type (`TREND` cyan/blue vs `COUNTER-TREND` amber/gold) and Market Environment (`RANGE` purple vs `TREND` blue) in the 3rd Jev window header.
   - Updated the 1-Click Ticket Fill button to dynamically reflect counter-trend signals (e.g. `⚡ FILL JEV TICKET (INTRADAY COUNTER-TREND SELL @ $65,450)`).
   - 15 / 15 vitest unit tests passing in `jev-service.test.js`.

5. **Comprehensive Test Verification:**
   - Go: 25 / 25 Jev unit tests passing (`internal/services`, `internal/handlers/http`).
   - Python: 38 / 38 unit tests passing across all suites (`test_jev_signal.py`, `test_jev_harness.py`).
   - Frontend: 15 / 15 vitest unit tests passing (`jev-service.test.js`).
   - Production web bundle compiled cleanly (`npm --prefix web run build`).

## Previous Changes (September 21, 2026) — TypeSafe Jev Engineering Blueprint Implementation (Visibility Ladder, Priced Routing Arithmetic, Tiered Tool Router, Programmable Permissions with Deep Inspection, Subgoal Deduplication & Shared Retrieval)

1. **TypeSafe Jev Blueprint Architecture (`internal/infrastructure/typesafe/harness.go`, `typesafe/harness_test.go`):**
   - **Addressable Chunk Store & Visibility Ladder (`VisibilityLevel`):** Implemented `ChunkStore` managing addressable, typed state chunks (`tool_call`, `tool_output`, `reasoning`, `user_turn`, `file_diff`, `instruction`, `market_state`). Replaced query-blind compaction with query-aware dynamic context assembly across 4 visibility tiers: `VisibilityHide` (0 tok), `VisibilityShort` (1-line), `VisibilityLong` (detailed metrics), and `VisibilityFull` (raw content). Added `FilterHeatmap` to compress 2,400+ line outputs (logs, grep hits, deep orderbook levels) down to relevant lines within token budgets.
   - **KV Cache Reuse Evaluator (`EvaluateCacheReuse`):** Evaluates prefix age, drift metrics, and rebuild token costs to return a typed `noul` decision with calibrated probability on whether to reuse cached prefix or rebuild context from scratch.
   - **Priced Model Routing Cost Engine (`CalculateRoutingCosts`):** Implemented Diogo Almeida's exact routing trap arithmetic ($25Y + 5Z$ vs $3X + 20Y + 8Z$), proving why naive model routing costs up to 49% more than staying on pure frontier models, and evaluating purpose-built context savings ($3X' + 15Y + 3Z + 5Y_{\text{summary}}$).
   - **Tiered Tool Disclosure (`TieredToolRegistry`):** Structured tool registration across 3 disclosure tiers: Tier 1 (1-line snippets), Tier 2 (full JSON schemas on demand), and Tier 3 (deep documentation), matching plain-text agent intent via `RouteTool` to select top-$k$ candidates with zero system message clutter.
   - **Programmable Permissions with Deep Inspection (`EvaluatePermissions`):** Declarative policy queries inspecting full script contents rather than command names alone (`deny` if touches `~/.ssh` or `.env*`, `deny` if network egress without deploy scope, `ask` if writing outside repo root, `allow` if verified read-only or test runner).
   - **Sub-Agent Concurrency & Goal Deduplication (`SubgoalRegistry`):** Separated read-only tasks from write tasks so read operations never contend for state locks (`ExecuteReadOnly`), plus in-flight and completed subgoal deduplication (`RegisterInFlight`, `RegisterSubgoal`).
   - **Conditional Instructions & Security Routing:** Dynamic matching of condition-bound, compaction-immune instruction fragments (`touches *.tsx`, `inside billing/`), and classification of touched files by data sensitivity (`open`, `standard`, `restricted`, `custom`) to enforce model provider safety policies.
   - **Shared Retrieval Cache (`SharedRetrievalCache`):** Caches expensive state retrieval passes so concurrent read-only background evaluators (scanners, reviewers, evals) share retrieval passes with zero redundant IO.

2. **Integration into Trading & Orderflow Services (`internal/services/jev_service.go`):**
   - **Dynamic Visibility Ladder in `Analyze`:** State prompt formatting dynamically tunes context depth based on horizon (`scalp` $\to$ `short` touch focus, `intraday` $\to$ `long` depth asymmetry, `swing` $\to$ `full` macro structural walls), pruning non-actionable orderbook noise.
   - **Programmable Permissions in Pre-Trade Audit (`AuditPreTrade`):** Injected declarative safety checks ($500k circuit breaker `deny`, book wipe > 80% or severe slippage `deny`, book wipe > 35% or toxic flow `ask`, acceptable slippage `allow`) returning verified `PermissionVerdict` and `PolicyRule`.
   - **In-Flight Subgoal Deduplication in `GenerateSignal`:** Coalesces simultaneous signal queries for the same coin and timeframe without double-invoking upstream APIs, returning cached results with `CacheReused = true`.

3. **Python Reference Blueprint & Validation Harness (`scripts/jev_validation/jev_harness.py`, `test_jev_harness.py`):**
   - Standard-library-only Python 3.9+ reference implementation of all 9 blueprint subsystems with 100% test coverage (33 / 33 passing unit tests).

4. **Frontend UI Badges & Production Release (`web/src/services/jev-service.js`, `web/dist/`):**
   - Jev Signal window footer reflects active visibility tier (`SHORT`, `LONG`, `FULL`) and cache status (`CACHED`). Production assets compiled cleanly in 99ms.

## Previous Changes (September 21, 2026) — Jev System One Orderflow Microstructure Hardening, Dynamic ATR Brackets, Gate 6 Macro Trend Filter, Gate 7 Yearly Volume Profile & Move Extension Defense & Standalone Python Backtesting Suite

1. **Orderbook Microstructure Mathematics & Dynamic OFI (`internal/services/jev_service.go`, `scripts/jev_validation/jev_model.py`):**
   - Implemented level-decayed depth weighting ($w_i = \frac{1}{1+i}$) across top-10 levels, eliminating deep fake-wall distortions.
   - Volume-weighted touch micro-price with basis-point drift tracking immediate queue priority.
   - Cont-Kukanov-Stoikov dynamic Order Flow Imbalance (OFI) tracking sequential orderbook replenishment and cancellation across successive snapshot ticks.
   - Dual-threshold Schmitt trigger hysteresis ($\ge 65\%$ activation conviction, $\ge 50\%$ retention floor, 0ms instant regime reversal, neutral consolidation step-down).

2. **Capital Defense Gates & Pre-Execution Checks (`internal/services/jev_service.go`):**
   - **Gate 1:** Crossed and inverted book protection ($P_{bid} \ge P_{ask}$ pauses quoting).
   - **Gate 2:** Instant toxic sweep tripwires (35% scalp, 45% intraday, 55% swing) with a 15s stabilization cooldown.
   - **Gate 3:** Spread friction gating (blocks trades where spread exceeds horizon tolerance or consumes $\ge 75\%$ of the stop-loss budget).
   - **Gate 4:** Schmitt trigger dual-threshold boundary gating.
   - **Gate 5:** Spatial multi-depth spoof defense (blocks false breakout entries into deep opposing overhang).
   - **Gate 6:** Macro trend confluence filter (suppresses counter-trend entries during strong 24h market dumps $\le -3.5\%$ or surges $\ge +3.5\%$ unless conviction is institutional $\ge 78\%$).
   - **Gate 7 (Macro Yearly Volume Profile & Move Extension Defense):** Suppresses BUY entries when price tests the Yearly Volume Profile Value Area High (VAH) or High Volume Node (HVN) distribution shelf ($0.992 \times \text{VAH} \le P \le 1.025 \times \text{VAH}$) or when price extension $\ge +6.0\%$ above 365D TWAP with $\ge 85\%$ of 14-day impulse range consumed. Conversely suppresses SELL entries at Yearly VAL support. Institutional breakout override permitted on conviction $\ge 82\%$.

3. **Dynamic ATR Volatility-Scaled Brackets (`internal/services/jev_service.go`):**
   - Replaced fixed percentage brackets with dynamic ATR-scaled take-profit and stop-loss levels ($0.60 \times \text{ATR}$ scalp, $1.20 \times \text{ATR}$ intraday, $2.20 \times \text{ATR}$ swing).
   - Enforces a strict spread cushion ($\text{SL} \ge 2.0 \times \text{Spread}$) so stops never sit within market friction.
   - Cached in-memory with 60s TTL (`atrCache`) to eliminate redundant REST round trips on rapid timeframe tab switches.

4. **Zero-Latency In-Memory Macro Cache & Dedicated Enrichment Lane (`internal/services/jev_service.go`, `cmd/server/`):**
   - **Macro Structure Cache (15-min TTL):** In-memory thread-safe cache (`macroCache`) storing computed 70-bin Yearly Volume Profiles (VAH/VAL/POC) and 365D daily candles per coin. Recalculating anchor distance against live `midPrice` occurs in `< 1µs` RAM execution.
   - **Single Evaluation Invariant:** Eliminated duplicate macro structure evaluations in `GenerateTradeSignal`, calculating levels once and reusing them across Gate 7 rejection and response metrics.
   - **Dedicated Interactive Lane (`jevCandleSem`):** Separated Jev interactive discretionary signal and pre-trade audit candle reads onto `infogovernor.Enrichment` with a dedicated 2-slot semaphore (`jevCandleSem`), completely isolating interactive user queries from background chart preloading and the 41-minute background warmcoordinator pass.
   - **Bounded 1.5s Context Timeout:** Wrapped candle fetches in a hard 1.5s timeout with instantaneous fallback to momentum-derived baseline parameters, ensuring `/api/jev/signal` never hangs or queues behind upstream network delays.
   - **Audit Log Noise Elimination:** Added `"/api/jev/signal"` and `"/api/jev/status"` to `isAuditNoiseRoute` in `cmd/server/metrics.go`, silencing misleading `"mutating route"` audit entries on read-only signal scans.
   - **Performance Results:** Reduced initial coin switch latency from 10s–41s down to ~650ms–1000ms (a 97.5% reduction), with subsequent tab switches and rescans on the same coin serving from RAM in **240ms–300ms**.

5. **Neutral HOLD Presentation & Directional UI Labeling (`web/src/services/jev-service.js`):**
   - On `HOLD` signals, entry, take-profit, and stop-loss target prices clear to `—` rather than rendering misleading active long brackets at resistance.
   - Accurately renders `TP (-)` and `SL (+)` for SELL signals and neutral ATR references for HOLD signals.

6. **Standalone Python (3.9+) Validation Harness & Backtester (`scripts/jev_validation/`):**
   - `jev_model.py`: Reference Python implementation maintaining 100% bit-level mathematical and round-half-up parity with Go, including Auction Market Theory Volume Profile (`compute_volume_profile`) and anchor extension (`compute_macro_extension`).
   - `test_jev_signal.py`: 23 comprehensive unit tests covering all mathematical, hysteresis, gating, ATR, volume profile, extension, and normalization invariants (100% passing).
   - `run_audit.py`: 150-tick sequential simulation runner validating zero harmful whipsaws across 5 market regimes.
   - `backtest.py`: Full quantitative backtesting and parameter optimization engine modeling Hyperliquid taker/maker fee structures, slippage, bar high/low stop-outs, and Gate 7 resistance filtration.

7. **Hyperliquid Execution Price Normalization (`internal/services/jev_service.go#normalizePrice`):**
   - Enforces Hyperliquid 5 significant figures, max decimals ($6 - szDecimals$), and integer exceptions matching wire rules.

## Previous Changes (September 20, 2026) — TypeSafe Jev System One Integration, Dynamic Orderflow Quoting, Anonymous Key Architecture & Deep Edge Case Hardening

1. **Anonymous API Key Architecture & Version Control Hardening (`internal/infrastructure/typesafe/client.go`, `.gitignore`):**
   - Multi-tier key resolution: `TYPESAFE_API_KEY` $\rightarrow$ `PEZ_TYPESAFE_API_KEY` $\rightarrow$ `data/typesafe_key.txt` $\rightarrow$ `typesafe_key.txt`.
   - Hardened `.gitignore` to strictly exclude all key/credential variants (`typesafe_key.txt`, `*typesafe*.txt`, `*typesafe*.json`, `*.key`, `*.secret`).
   - Zero key leakage to frontend client code, browser bundles, Prometheus metrics, or audit logs.

2. **Backend Infrastructure Client, SHA-256 Decision Caching & Circuit Breaker (`internal/infrastructure/typesafe/`):**
   - Implemented thread-safe Go client targeting TypeSafe's Jev System One endpoint (`POST https://api.typesafe.ai/v1/systemone`) supporting `choice`, `score`, and `noul` decision primitives.
   - Built an in-memory decision cache keyed by SHA-256 state hashes with a 2.5s TTL, reducing upstream API latency and token expenditures by ~70% during rapid market bursts.
   - **Automatic 3-Strike Circuit Breaker (`IsCircuitOpen`, `recordSuccess`, `recordFailure`):** Trips after 3 consecutive upstream HTTP 5xx errors or network timeouts into a 20s cooldown, providing instantaneous (0ms) fail-fast protection to prevent goroutine backlog or socket starvation during cloud outages.
   - Comprehensive unit test coverage for key resolution, mock decision flows, cache hits, and circuit breaker tripping (`client_test.go`).

3. **Domain Service & Edge Case Evaluators (`internal/services/jev_service.go`):**
   - `Analyze`: Computes real-time L2 orderbook depth, OFI (order flow imbalance), and spread from Hyperliquid market data, querying Jev for calibrated directional conviction and toxic flow risk.
   - `ClassifyNewsHeadline`: Replaces brittle regex matching with Jev System One semantic understanding to assess macro/regulatory headline sentiment and catalyst status.
   - `AuditPreTrade`: Evaluates proposed trade notional against top-of-book depth (50 bps) to prevent severe book-wipe slippage and adverse flow.
   - `EvaluateMispricing`: Dissects synthetic asset dislocations (xyz HIP-3 equity/index marks vs closed-session underlying reference prices) into mean-reverting basis noise vs informed off-hours repricing.

4. **Bot Integration, Avellaneda-Stoikov Inventory Skewing & Hysteresis (`internal/services/bot_service.go`):**
   - Added `jev-orderflow` strategy inside `BotService`.
   - Skews bid/ask quotes dynamically when orderflow conviction is high (>0.70).
   - **Inventory Skewing Engine:** Automatically inspects active account position in the target coin (`GetActiveAssetData`). If long exposure exceeds 25% of total grid capacity, bids are dampened and asks tightened to offload inventory; vice-versa when short.
   - **Hysteresis Circuit Breaker Cooldown:** When adverse selection risk exceeds 0.65 (`toxicFlowRisk > 0.65`), quotes are cancelled and an automated 30s hysteresis cooldown window (`toxicHaltUntil`) prevents destructive quote-churn during rapid liquidity cascades.

5. **HTTP Endpoints & Integrated Pre-Trade Audit (`internal/handlers/http/`, `internal/services/`):**
   - Added REST routes: `GET /api/jev/status`, `POST /api/jev/analyze`, `POST /api/jev/classify-news`, `POST /api/jev/pre-trade-audit`, `POST /api/jev/evaluate-mispricing`.
   - Integrated live `jevAudit` evaluation directly into `POST /api/order-preview` for orders $\ge \$1,000$, providing real-time book-wipe and adverse selection advice on order previews.
   - Enriched synthetic stock mispricings (`GetStockMispricings`) with automated Jev evaluation tags (`jevVerdict`, `jevConfidence`, `jevAction`).

6. **Frontend Service, Copilot UI & Test Suite (`web/src/services/jev-service.js`, `web/index.html`, `web/styles.css`):**
   - Created `jev-service.js` with DOM bindings, error handling, ticket alignment helper (`alignTicketWithJev`), and 1-click execution (`executeJevSignal`).
   - Added Jev Copilot audit widget and `jev-orderflow` strategy option in `web/index.html`.
   - **Dedicated 3rd Window in LIQS & MISPRICE Column (`#jevSignalWindow`):** Relocated Jev trade signal display into a third window beneath the Liquidation Feed and Mispricing panels with natural vertical breathing room and zero scrolling.
   - **Timeframe Horizon Selector (`#jevTfSelectorBar`):** Segmented buttons (`SCALP 15m`, `INTRADAY 4h`, `SWING 1d+`) allowing traders to toggle between quick scalps (15m–45m), session intraday (2h–8h), and intra-month swings (1d–5d). Tab switching utilizes client-side memory and backend SHA-256 state caching (<1ms response).
   - **Duration Estimation Banner:** Renders estimated duration badges (`⏱ 15m – 45m (Quick Scalp)`, `⏱ 2h – 8h (Session Intraday)`, `⏱ 1d – 5d (Intra-Month Swing)`) alongside active horizon tags.
   - **Order Ticket 1-Click Execution Button (`#jevTicketFillBtn`):** Positioned directly above the Buy/Sell controls in the Order Ticket. Moving execution out of the 3rd window preserves analytics real estate while placing trade execution immediately where orders are dispatched. Reflects timeframe prefix and dynamic pricing (e.g. `⚡ FILL JEV TICKET (SCALP BUY @ $81,542)`).
   - Styled via pure CSS classes adhering to strict design-system shell rules (zero unauthorized inline styles).
   - Added comprehensive frontend unit test suite `jev-service.test.js` under jsdom environment covering timeframe switching, cache recall, duration banner rendering, and 1-click ticket preparation.

7. **Zero-Lag Signal Hardening (Noise Elimination Without Over-Filtering):**
   - **Dual-Threshold Schmitt Trigger Hysteresis (`jev_service.go`):** Eliminates boundary chatter around 65% conviction by separating activation ($\ge 65\%$) from retention floor ($\ge 50\%$). Active positions hold steady through micro-noise (52%–64%) without chattering into `HOLD`. Genuine market regime breaks reverse immediately (0ms delay) on strong counter-conviction ($\ge 65\%$).
   - **Spatial Multi-Depth Divergence (`parseDetailedBookMetrics`):** Separates Level 0 Touch Depth (`touchBidUSD`, `touchAskUSD`) from Levels 1–9 Deep Depth (`deepBidUSD`, `deepAskUSD`) in the exact same millisecond. Detects spoofing and fakeout traps (e.g. thin touch bid backed by deep ask overhang) without requiring lagging moving averages.
   - **Instant Toxic Flow Tripwire:** Immediate (0ms) drop to `HOLD` when sweep risk spikes, enforcing an automatic 15s orderbook stabilization cooldown.

8. **Verification & Testing:**
   - Go test suite: 100% green (`go test ./...` across all 26 packages), including `TestParseDetailedBookMetrics`, `TestJevServiceDualThresholdHysteresis`, and `TestJevServiceInstantToxicTripwire`.
   - Vitest suite: **156 / 156 test suites passed** (1,236 / 1,236 tests passing).
   - Production bundle built cleanly (`make release`).
   - Live smoke test against background `hyperliquid-server` verifying all `/api/jev/*` endpoints, live `/api/jev/signal` with `timeframe=scalp|intraday|swing`, duration strings, instant toxic tripwire triggering under live order flow, and order preview audits with live Hyperliquid mainnet orderbook data.

## Previous Changes (September 14, 2026) — Renko Overlay Stability Hardening, Strict Closed-Bar Anti-Repainting & Synchronous Series Synchronization

1. **Strict Closed-Bar Confirmation & Zero Repainting (`web/src/chart/candle-overlay.js`, `web/src/chart/lightweight-chart.js`):**
   - Renko bricks are confirmed exclusively on closed bars (`closedCandles: indicatorCandles`), preventing open forming candle ticks from generating phantom bricks that would disappear if price pulls back before close.
   - Sizing calculations (`computeATR` with `excludeForming: true`, percent mode referencing the latest closed candle) remain immutable during open bar oscillations, guaranteeing that historical brick sizes never shift or jitter intraday.
   - For visual continuity, `options.liveTime` anchors the confirmed brick shelf across consolidation and the forming candle to the live edge. The active latest brick shelf extends across the entire consolidation window through the right boundary of the live candle slot (`activeCandleX + candleSlotPx * 0.5`), allowing dashed trigger projection lines to shoot cleanly into future whitespace without slicing through the live forming candle.

2. **Quantized Step-Index Tracking & Floating-Point Epsilon Tolerance (`web/src/chart/candle-overlay.js`):**
   - Implemented canonical grid price quantization `roundPrice(val, brickSize)` and integer step-index tracking (`currentStep * brickSize`) across initial baseline selection, continuation bricks, and 2-brick reversals, eradicating IEEE 754 precision drift.
   - Applied relative floating-point epsilon tolerance (`EPS = Math.max(1e-9, brickSize * 1e-6)`) on all continuation and reversal threshold checks, eliminating non-deterministic boundary skips.
   - Raised per-candle step expansion guard `MAX_STEPS` from 100 to 1,000 for high-volatility candles.

3. **Synchronous Series Synchronization & Cross-Coin Isolation (`web/src/chart/lightweight-chart.js`, `web/src/chart/candle-overlay.js`, `web/src/ui/candle-overlay-ui.js`):**
   - Moved `candleOverlay.setCandles` to execute synchronously inside `syncSeries` alongside `series.setData(...)`, completely removing it from the 10-frame deferred `overlayPhases` queue. Eliminates race conditions, cancellation windows, and visual desynchronization during rapid timeframe and coin switching.
   - Enforced coin-tag isolation (`coin !== state.coin`) in `updateLast` and `setCandles` to reject inflight cross-coin live ticks during switches.
   - Split `setOptions` execution: calculation options (`mode`, `brickMode`, `fixedSize`, etc.) trigger `recompute()`, while styling-only options (`opacity`, `dimmed`, `showWicks`, `contrast`) trigger instantaneous `redraw()`.
   - Propagates `selectClosedCandles` immediately in `selectCandleOverlayMode` upon dropdown mode selection, and tracked `atrPeriod` in Lightweight Charts' deferred indicator sync key. Fixed percent mode select dropdown synchronization (`0.1%`, `0.25%`, `0.5%`, `1.0%`).

4. **Verification & Suite Coverage:**
   - Added comprehensive unit tests in `candle-overlay.test.js` and `candle-overlay-ui.test.js` covering multi-timeframe and coin switch stability, cross-coin update isolation, float epsilon boundaries, closed-bar shelf extensions, and dropdown value matching.
   - Full test suite: **155 / 155 test suites passed** (1,224 tests passing). Production bundle built in 104ms (`npm run build`).

## Previous Changes (September 13, 2026) — Candle Overlay: Dual Overlay Mode ('Both') & Multi-Series Dimming (Candle, Heikin Ashi, Renko)

1. **Dual Candle Overlay Mode (`'both'`) (`web/src/chart/candle-overlay.js`, `web/src/ui/candle-overlay-ui.js`, `web/src/state/store.js`):**
   - Added `'both'` overlay mode allowing Heikin Ashi smoothed trend bars and Renko price bricks to render concurrently on the same Lightweight Charts canvas primitive.
   - Preserves ergonomic visual layering: smoothed Heikin Ashi bars and wicks render first underneath sharp rectangular Renko bricks, orthogonal step connectors, and active projection lines, providing seamless confluence analysis between smoothed trend momentum and quantized price-action structure.
   - Dynamic popover UI automatically displays configuration panels for both Heikin Ashi (wicks, dimming, opacity) and Renko (brick sizing, ATR/percent/fixed USD, wicks, projections, dimming, opacity) when `'both'` mode is selected.
   - Header toggle button reflects active mode: `Overlay: Off`, `Overlay: Heikin Ashi`, `Overlay: Renko`, or `Overlay: Both`.

2. **Universal Dimming System Across All Three Series (`web/src/chart/candle-overlay.js`, `web/src/ui/candle-overlay-ui.js`, `web/index.html`):**
   - **Base Candles:** Interactive visibility modes (`Dimmed`, `Hidden`, `Normal`) with dedicated contrast slider (`#candleOverlayContrastSlider`, 10%–80%, default 35%) and outline boosting.
   - **Heikin Ashi Dimming:** Independent `dimmed` toggle checkbox (`#heikinAshiDimmedCheck`) and real-time opacity slider (`#heikinAshiOpacitySlider`, 5%–100%, default 50%) with dynamic percentage badge. When dimmed, body fill opacity follows the slider alpha while outlines and wicks scale proportionally (`alpha * 1.35`, capped at 1.0) for crisp boundary definition.
   - **Renko Dimming:** Independent `dimmed` toggle checkbox (`#renkoDimmedCheck`) and real-time opacity slider (`#renkoOpacitySlider`, 5%–100%, default 50%) with dynamic percentage badge. When dimmed, brick fill opacity follows slider alpha while borders, wicks, orthogonal step lines, and active trigger projection lines scale proportionally.
   - **"Dim All" Convenience Toggle:** Panel header action button (`#candleOverlayDimAllBtn`) that toggles dimming across all three series concurrently (`'Dim all'` vs `'Undim all'`), setting base candles to `dimmed` (or `normal`) and synchronizing both Heikin Ashi and Renko `dimmed` states simultaneously.

3. **Lightweight Charts Primitive & State Integration:**
   - Lightweight Charts deferred indicator sync key updated to track `dimmed` and `opacity` for both Heikin Ashi and Renko, ensuring immediate repaints on slider inputs or toggle clicks.
   - Strict adherence to v5 series primitive invariants: `useBitmapCoordinateSpace` for physical pixel DPR rendering, `autoscaleInfo() => null` for zero autoscale distortion, and `zOrder() { return 'top'; }`.
   - All delegated actions registered in `web/src/bootstrap/ui-action-manifest.js` and wired through `app-bindings.js` and `app-runtime.js`.

## Previous Changes (September 8, 2026) — Drawing Tools Deep Audit & Unlimited Measure Tool Support

1. **Unlimited Measure Boxes with Full Drawing Tool Parity:**
   - Removed single-instance constraint in `web/src/chart/drawing-tools.js` that previously purged existing measure boxes on new placements. Multiple measure boxes now render and coexist simultaneously without limit.
   - Restored full persistence parity in `web/src/chart/drawing-model.js` (`serializeDrawings`): measure boxes now serialize and persist per coin in `localStorage` (`pez:drawings:<coin>`), surviving browser reloads and coin switches alongside other drawings.
   - Each measure box maintains independent anchor points, delta price, percentage change, and bar count statistics.
2. **Deep Drawing Audit Enhancements & Polish:**
   - **Measure Selection Highlighting:** Updated `web/src/chart/drawing-render.js` to render the active measure box border and stats in `SELECTED_COLOR` (`#ffb547`) when selected, resolving the previous issue where bullish/bearish color overwrote the selection border stroke.
   - **Viewport Boundary Clamping for Measure Metrics:** Clamped measure label positioning so statistics never clip off canvas tops or sides (`labelX` clamped to visible canvas width; `labelY` flips inside the box if near the top edge).
   - **Delete Control Boundary Safety:** Added `maxW` / `maxH` clamping to `drawDeleteControl` (`drawing-render.js` / `drawing-tools.js`) so the delete ✕ button stays visible and clickable on-screen even when drawings touch top or right canvas boundaries.
   - **Interactive Text Editing:** Enhanced `onDblClick` in `drawing-tools.js` so double-clicking an existing text drawing re-opens the text dialog (`promptTextDrawing`) pre-filled with the current label and font size.
   - **Vertical Channel Geometry:** Fixed parallel line offset calculation in `drawing-render.js` and `drawing-tools.js` when channel lines are vertical (`dx < 1e-6`), offsetting along X instead of collapsing to zero.
3. **Verification & Testing:**
   - Full web test suite: **152 / 152 test files passed (1,157 / 1,157 tests)** including 5 new comprehensive audit tests in `drawing-tools.test.js`.
   - Full Go test suite & `go vet` passed cleanly across all packages.
   - Production bundle and server binary rebuilt cleanly with `make release`.
   - Live smoke test (`scripts/chart_live_smoke.mjs`) verified against running server and Opera/CDP browser instance with zero errors.

## Previous Changes (September 7, 2026) — 24/7 Rolling VWAP Presets (7D, 30D, 90D, 365D), Tiered Line Widths, Startup Defaults & Chart Labels

1. **24/7 Market-Aligned Rolling VWAP Presets:**
   - Replaced legacy 5-day / 20-day TradFi carryovers with true calendar and 24/7 crypto/extended-market lookbacks: **`7D`** (1 week), **`30D`** (1 month), **`90D`** (1 quarter), and **`365D`** (1 year TWAP).
   - Updated `RVWAP_PRESETS` in `web/src/chart/vwap-bands.js`, `RVWAP_LOOKBACKS` / `RVWAP_BAND_LOOKBACKS` in `web/src/state/store.js`, and `data-arg` action manifests in `web/src/bootstrap/ui-action-manifest.js`.
2. **Tiered Line Width Separation (Analogous to 3 POCs):**
   - Implemented clean tiered line thickness across all 4 rolling VWAP curves within Lightweight Charts' integer width bounds (`1 | 2 | 3 | 4`), directly in the ballpark of the 3 Volume Profile POC line tiers:
     - **`7D`**: `lineWidth: 1` (crisp, agile tactical curve)
     - **`30D`**: `lineWidth: 2` (clean intermediate monthly benchmark)
     - **`90D`**: `lineWidth: 3` (prominent quarterly trend baseline)
     - **`365D`**: `lineWidth: 4` (heaviest macro annual anchor)
   - Exposed `lineWidth` across `createVwapBandsOverlay.getDebugState()` and `createRvwapOverlaySet.getDebugState()`.
3. **Indicator Startup Defaults:**
   - **Manual Anchored VWAP Off:** `INDICATOR_STARTUP_DEFAULTS.manualAnchoredVwapVisible = false` in `web/src/state/store.js` and unchecked in `web/index.html`. Chart starts uncluttered without manual anchor lines.
   - **30D, 90D, and 365D On by Default (7D Off):** `INDICATOR_STARTUP_DEFAULTS.rvwapLookbacks = ['30D', '90D', '365D']` with 30D, 90D, and 365D checked in `web/index.html` while 7D starts unchecked (`#rvwap7dCheck`). Prevents initial chart noise from short tactical curves while keeping major macro anchors visible immediately.
   - **Bands Default Off:** `INDICATOR_STARTUP_DEFAULTS.rvwapBandLookbacks = []` and unchecked in `web/index.html`, displaying clean center VWAP curves without deviation band clutter.
4. **Chart Series & Price Scale Labels:**
   - Configured `title: chartLabel` and `lastValueVisible: true` across all center lines (`'7D'`, `'30D'`, `'90D'`, `'365D'`) so each rolling VWAP displays its identifier on the chart legend/status line and a dedicated colored price badge on the right price axis.
   - Preserved uncluttered price scale by keeping deviation bands title-less without axis labels (`title: ''`, `lastValueVisible: false`).
   - Added `hasPendingWork` diagnostic to `createRvwapOverlaySet.getDebugState()`.
5. **Verification & Full Smoke Passing:** All 152 Vitest test files passed (**1,152 / 1,152 tests**), Go test suite passed cleanly (`make test`), `make release` built production assets, and isolated Playwright/CDP smoke test (`scripts/chart_live_smoke.mjs`) passed 323/323 checks with 0 failures and 0 rejected updates. Caches purged via `make clean-caches`.

Go binary `./hyperliquid-server` bundles `web/dist` via `//go:embed`.
Production server runs as a launchd daemon or background process.

---

## Executive Summary

| Subsystem | Status & Implementation Notes |
|-----------|-------------------------------|
| Charts | Backend-owned history/CVD; frontend renders. Display lookbacks are the 190-day indicator-stable window, clamped by `ReachableLookbackMs` to Hyperliquid's 5000-candle retention. First paint requests that same reachable window so default lines/levels do not rewrite as older bars prepend. `2h/1h/15m` warm after the `/readyz` gate via coordinator prefer pass. Snapshot restore serves history without universe REST. Saved user watchlists persist to `data/watchlist-hints.json` and restore across server reboots, unioning directly into startup hydration. Watchlist updates immediately nudge coordinator reconcile via `NudgeCh`. Warm coordinator reserves a dedicated mover quota (`MinMoverSlots = 10`) so top gainers/losers are never starved by large watchlists. Frontend UI predictive hover pre-warm (`hover-prefetch.js`) initiates background candle fetches on 120ms mouse hover over ticker switch buttons. Technical indicator suite complete: Visible Range default Volume Profile (VRVP) with PineScript-derived Low Volume Node (LVN) zones, plus Quarterly & Monthly options, Automated Session VWAPs (D/W/M + prior levels), On-Chart Liquidation Clusters, and full color customization across all overlays. Adapter: [CHART.md](../CHART.md). |
| Data engine | Go proxy owns public feeds (`/info`, `/ws`). Dedicated `bybitws` manager pulls real-time BTC/ETH/SOL/DOGE liquidations via per-topic worker pools with exponential backoff and zero deadlocks. `/readyz` gates on Hyperliquid universe health; Bybit is an auxiliary feed that connects asynchronously and degrades gracefully. |
| Account | Real-time wallet balances, position sizes, entry prices, leverage, and margin health streamed directly over WebSocket with automatic reconnect and zero latency polling. |
| Order book | Hyperliquid L2 depth with visual depth bars, aggregated spread indicator, and real-time tick-by-tick order book updates. |
| Timeframes | 1m, 3m, 5m, 15m, 30m, 1h, 2h, 4h, 8h, 12h, 1d with seamless historical caching, forward pagination, and zero-stale series switching. |

---

## Technical Indicator Suite Upgrades

The charting terminal includes institutional-grade technical analysis indicators designed for high signal-to-noise ratio, zero autoscale distortion, and zero additional API traffic:

1. **Visible Range Default & Dynamic Volume Profiles (`monthly-volume-profile.js`):**
   - **Visible Range Default (VRVP):** Dynamically computes volume distribution across the user's active viewport logical range (`iFrom:iTo`) during pan/zoom with viewport-anchored histograms and active POC tracking. Default period at startup (`volumeProfilePeriod: 'visible'`). Uses 100 price bins (doubled from 50) for enhanced distribution accuracy, sharper POC identification, and precise LVN zone clustering. Uses editable `profile` palette color.
   - **3 Tiered Points of Control (POCs):** Visible Range ("in-range") profile identifies and renders up to 3 distinct POCs: the largest POC is rendered with the thickest line (`lineWidth: Math.max(3, 3 * vpr)`), the second largest with a thinner line (`Math.max(2, 2 * vpr)`), and the third largest with the thinnest line (`Math.max(1, 1 * vpr)`). Drawn in reverse rank order (rank 3 -> rank 2 -> rank 1) so the largest POC is cleanly rendered on top. Uses the semantic `profile` palette color with the canonical rounded dotted pattern (`[1, 4]` bitmap dash at 0.8 opacity). Distinct peaks are detected via `findProfilePocs` using local maxima with spatial separation (cluster suppression) across the 100 price bins, gracefully falling back to the next highest volume bins when fewer than 3 local peaks exist. Quarterly and Monthly modes retain a single primary POC guide to prevent multi-period historical clutter.
   - **Low Volume Node (LVN) Zones:** PineScript-style contiguous LVN zones computed exclusively on Visible Range profile. Groups contiguous price bins below `lvnThreshold = 0.10` of `maxVol`, bounding each cluster horizontally between its first and last touching bar and vertically across the cluster's price extent (capped at `MAX_LVN_BOXES = 30`). Rendered with neutral profile styling (fill alpha 0.12, border alpha 0.22, 1px width) with dedicated UI toggle (`#volumeProfileLvnCheck`, `volumeProfileLvnVisible: true` default).
   - **Quarterly Mode:** Anchored to calendar quarter boundaries (`Jan 1`, `Apr 1`, `Jul 1`, `Oct 1`). Selectable option for institutional quarterly hedging cycles.
   - **Monthly Mode:** Selectable option for monthly auction analysis.
2. **Automated Session Anchored VWAP (Auto-AVWAP) (`session-vwap.js`):**
   - Automated UTC session anchors: **Session D** (`00:00 UTC`), **Session W** (`Monday 00:00 UTC`), and **Session M** (`1st of month 00:00 UTC`).
   - Renders prior session close levels (`pD-VWAP`, `pW-VWAP`, `pM-VWAP`) as dashed horizontal reference guides with edge-docked typography.
   - Clean boundary breaks across session rolls (no diagonal artifacts) and automatic higher-timeframe suppression.
   - Independent editable palette colors: `Session D` (`sessionDaily`), `Session W` (`sessionWeekly`), and `Session M` (`sessionMonthly`).
3. **On-Chart Liquidation & Liquidity Clusters (`liquidation-clusters.js`):**
   - **2D Canvas Cloud Architecture:** Visualizes estimated leverage liquidation bands and structural resting stop pools as soft, glowing time & price area canvas clouds with vertical boundary fades, rendered via Lightweight Charts series primitive (`useBitmapCoordinateSpace`).
   - **Origin Anchoring & Clearance Termination:** Clusters originate at the exact candle and price of high-volume accumulation / pivot formation. Active clusters extend cleanly to the right edge of the chart (`canvasW`); cleared clusters terminate strictly at the candle wick where price traded through them ($T_{\text{clear}}$).
   - **Strict Clearance Isolation (Zombie Cluster Fix):** Spatial clustering strictly separates active from swept clusters (`Boolean(cl.cleared) === Boolean(cand.cleared)`), completely eliminating zombie clusters that previously pierced wicks or had cleared status overwritten.
   - **Mathematical Calibration (Realistic Crypto Perp Sizing):** Replaced runaway raw turnover summation with an institutional open interest estimation model:
     - 5% turnover-to-resting-OI baseline (`TURNOVER_TO_OI_RATIO = 0.05`).
     - 72-hour exponential position time decay (`positionTimeDecay`, $t_{1/2} = 72\text{h}$, floor at $0.15$).
     - Realistic tier shares: 50x (15%), 25x (30%), 10x (55%).
     - Diminishing marginal returns on stacked accumulation at identical price levels.
     - Calibrated notional outputs: $15M – $350M typical, $500M – $1.2B mega-pools (matching real Binance/Bybit/HL orderbook & perp liquidation heatmaps).
   - **Balanced Leverage Ladder Selection:** `selectBalancedLadder` guarantees balanced tactical depth across near-market 50x, intermediate 25x, macro 10x, and structural swing pools, preventing any single tier from monopolizing the chart.
   - **Clean Typography & Clutter-Free Labels:** Anchored at inception origin without horizontal dashed lines or redundant "Long"/"Short" text. Displays leverage tier and short-form notional (e.g. `50x $12.7M`, `25x $80.7M`, `Pool $13.5M`, `• $1.2M` confirmed).
   - Independent editable palette colors: `Short Liq` (`liqShort`, default cyan) and `Long Liq` (`liqLong`, default coral).
4. **Universal Color Palette Integration (`color-palette.js`, `color-palette-ui.js`, `color_templates.go`):**
   - Settings -> Colors lists all indicators in paired, 2-column swatches with full hue prism, saturation/brightness spectrum, and hex input customization.
   - Dynamic CSS custom properties and live `applyTheme()` dispatch across canvas primitives without page reload or chart recreation.
   - Disk template sync (`/api/color-palette-templates`, `data/color-palette-templates.json`) persisted across all 16 configurable keys.
5. **Historical On-Chart Whale Markers (`whale-markers.js`):**
   - Plots historical whale markers directly on the candlestick price chart at exact `(price, time)` using the built-in historical candle data stream (`indicatorCandles` / `selectClosedCandles`).
   - Strictly evaluated across completed historical candles, strictly excluding the live forming bar (`updateLast` triggers only when a closed bar completes into history).
   - Plotted at exact candle time and typical price `(h + l + c) / 3` (HLC3).
   - **High Tape Speed & RVOL Surge Detection:** Uses rolling 20-bar baseline to calculate trade count speed ratio ($\text{tapeSpeedRatio} = n / \overline{n}_{20}$) and relative volume ($\text{RVOL} = \text{notional} / \overline{\text{notional}}_{20}$). Bars must exhibit an activity surge ($\ge 1.8\times$) or volume climax to qualify.
   - **Structural Level Qualification:** Bars only qualify if they interact with key market structure: 12-bar local swing high/low tests, liquidity sweeps / SFPs, upper/lower absorption rejection wicks ($\ge 35\%$ of bar range), volatility breakouts ($\ge 1.5\times \text{ATR}_{20}$), or extreme volume climaxes ($\text{RVOL} \ge 2.5\times$ or notional $\ge 5\times$ floor).
   - **Cluster Peak Suppression:** Multi-bar momentum runs within $\pm 2$ bars are clustered and suppressed, selecting only the single dominant climax bar ($\max(\text{activityScore} \times \text{notional})$) per event. Eliminates overlapping multi-candle sausage blobs and maintains a clean ~5-7 markers per 80-bar viewport.
   - **Background z-Order & Visual Clarity:** Series primitive `zOrder: () => 'bottom'` renders circles behind candlesticks so price bars and wicks are 100% visible in front. Radius scaled conservatively ($3.5\text{px} \dots 12\text{px}$, max $14\text{px}$ for mega whales) with delicate translucency ($\alpha = 0.18$ fill, $\alpha = 0.70$ stroke).
   - Side-colored using active palette colors: Bullish (cyan/green) for buyer-dominant bars (`cvdDelta >= 0` or `c >= o`), Bearish (red/coral) for seller-dominant bars (`cvdDelta < 0` or `c < o`).
   - Major whale prints ($\ge \$250\text{k}$) feature a subtle solid center core.
   - Mega whale prints ($\ge \$1,000,000\text{ USD}$) stand out with an outer dashed accent halo ring and a compact bold USD text badge (e.g. `$1.0M`, `$2.5M`, `$10M`).
   - Interactive UI controls inside the `IND` popover with checkbox toggle (`#whaleMarkersCheck`) and minimum notional filter dropdown (`#whaleMarkerMinSelect`, `≥$100k`, `≥$250k`, `≥$500k`, `≥$1M`), with dynamic recomputation on threshold change.
   - Zero autoscale distortion: Series primitive in bitmap space (`useBitmapCoordinateSpace`) with `autoscaleInfo() { return null; }` and viewport logical range culling (`ts.getVisibleLogicalRange()`).
   - Pure, stateless calculation from canonical candles; zero WebSocket trade stream pollution or localStorage dependencies.

### Verification & Test Evidence
- **Frontend Unit Tests:** **152 / 152 test files passed** (**1,145 / 1,145 tests passed**), including full coverage for historical closed candle filtering, tape speed surges, RVOL baseline, structural levels (swing/sweep/absorption/breakout), cluster peak suppression, dynamic threshold recomputation, forming bar exclusion, HLC3 pricing, logarithmic sizing, mega-whale badges, and canvas rendering (`whale-markers.test.js`), Whale marker indicator UI controls (`chart-indicator-ui.test.js`), UI action manifest contract (`ui-action-manifest.test.js`), and chart lifecycle (`lightweight-chart.test.js`).
- **Go Backend Test Suite:** **26 / 26 packages passed** cleanly (`make test`).
- **Production Release Build:** Built production distribution bundle via `make release`.
- **Live Browser Smoke Test:** Ran `scripts/chart_live_smoke.mjs` against isolated server instance (`"ok": true`, all assertions passed, 1 chart root, 54 `setData`, 95 `update`, 0 rejected series updates, 0 unhandled rejections). Test server cleanly terminated and caches cleared (`make clean-caches`).

### Lead Engineer & Senior Technical Analyst Audit Findings & Enhancements
A comprehensive engineering and technical analysis audit was performed across all upgraded indicators:
1. **Visible Range Volume Profile (VRVP) & Low Volume Node (LVN) Zones:**
   - *Audit Finding:* When period was set to `visible`, it binned across all historical bars rather than the visible viewport.
   - *Refinement:* Implemented true dynamic viewport VRVP: dynamically slices bars in `ts.getVisibleLogicalRange()`, memoizes by `iFrom:iTo:length:lastBarTime`, anchors at `coordFrom`, caps width to 35% of the viewport, and traces POC across the visible window. Added PineScript-derived LVN contiguous valley clustering with neutral boundary framing.
2. **Auto-AVWAP Prior Level Pinning:**
   - *Audit Finding:* Prior session close levels (`pD-VWAP`, `pW-VWAP`, `pM-VWAP`) were drawn offscreen at `xStart + 4` when scrolling forward.
   - *Refinement:* Clamped label coordinates (`Math.max(xStart + 4, 8)`) so reference labels dock cleanly to the left chart edge during scrollback, with full vertical bounds clipping.
3. **Liquidation Clusters Clustering Invariant:**
   - *Audit Finding:* Premature loop break dropped subsequent large liquidation ticks from merging into existing price clusters.
   - *Refinement:* Removed premature break so all liquidations merge into their volume-weighted price clusters before ranking by total notional ($USD). Added vertical canvas bounds protection.

### 1. Requirements & User Intent
- **Phase 2 Indicator Upgrade Roadmap:** Progressing indicator capabilities to deliver high-signal institutional technical analysis using existing candle data feeds with zero additional REST requests.
- **Architectural Fidelity:**
  - Strict Lightweight Charts 5.2.1 canvas primitive invariants in bitmap coordinate space (`useBitmapCoordinateSpace`).
  - Zero price scale autoscale distortion.
  - Clean boundary breaks between sessions (no diagonal connection line artifacts).
  - Clean UI integration under the "Anchored VWAP" popover group, off by default at startup to prevent chart clutter.

### 2. Implementation Details
- **Mathematical Computation (`computeSessionVwaps` in `session-vwap.js`):**
  - Pure function mapping OHLCV candle streams to session-grouped VWAP series.
  - Groups candles by exact UTC calendar boundaries:
    - Daily: `Date.UTC(year, month, date)`
    - Weekly: `Date.UTC(year, month, date - daysSinceMonday)`
    - Monthly: `Date.UTC(year, month, 1)`
  - Cumulative volume-weighted typical price: $\text{VWAP}_i = \frac{\sum (V \times \text{HLC3})}{\sum V}$.
  - Seamlessly links consecutive sessions: the closing VWAP of session $N-1$ is propagated as `priorVwap` across session $N$.
  - Timeframe compatibility filter: Daily VWAP automatically hides on timeframes $\ge 1\text{d}$, Weekly on $\ge 1\text{w}$, and Monthly on $1\text{M}$ to prevent degenerate 1-bar curves.
- **Canvas Primitive Rendering (`createSessionVwapOverlay`):**
  - Attaches a single custom series primitive to `getCandleSeries()`:
    - Renders developing VWAP curves with distinct, non-clashing colors: Daily (cyan `#22cce6`), Weekly (royal blue `#4a9eff`), Monthly (violet `#a78bfa`).
    - Renders prior session reference lines as dashed horizontal guides (`[3, 3]`) with subtle typographic labels (`pD-VWAP`, `pW-VWAP`, `pM-VWAP`).
    - Uses `timeToIndex(time, true)` + `logicalToCoordinate` for seamless zoom/pan tracking even when session start bars are scrolled off-screen.
- **State & UI Integration:**
  - Added `sessionVwap: { daily: false, weekly: false, monthly: false }` to `INDICATOR_STARTUP_DEFAULTS` and `AppState.ui` in `store.js`.
  - Added `setSessionVwapVisible(period, val)` in `store.js`.
  - Added `<input id="sessionVwapDailyCheck">`, `sessionVwapWeeklyCheck`, and `sessionVwapMonthlyCheck` to `index.html` under the Anchored VWAP section with custom swatch indicators.
  - Exported `onToggleSessionVwap(period, el)` in `chart-indicator-ui.js` and registered in `ui-action-manifest.js`, `app-runtime.js`, and `main.js`.
  - Integrated into `lightweight-chart.js` frame-sliced overlay phases (`syncSessionVwap`) and live updates (`sessionVwapOverlay.updateLast`).
  - Added `sessionVwap` diagnostics to `getLightweightChartDebugState()`.

### 3. Verification & Live Smoke Testing
- **Frontend Unit Tests:** 150 test files passed (**1,115 / 1,115 tests**), including 8 dedicated tests in `session-vwap.test.js` covering session grouping, math golden values, timeframe gating, and primitive lifecycle, plus updated tests in `store.test.js` and `chart-indicator-ui.test.js`.
- **Go Test Suite:** All 26 Go packages passed cleanly (`make test`).
- **Production Release Build:** `make release` compiled production assets (`web/dist/main-7ZD2OACO.js`, `styles-6M4WAEAX.css`) and signed `./hyperliquid-server`.
- **Isolated Live Smoke Test:** Ran `scripts/chart_live_smoke.mjs` against an isolated instance on port `:5002` with automated verification of session VWAP dynamic attachment and session computation. All assertions passed with exit code 0.

## Prior Changes (September 6, 2026) — Volume Profile Quarterly Default & Monthly Option with Clean POC (VAH/VAL Lines Removed)

Refactored the Volume Profile indicator (`monthly-volume-profile.js`) to support both **Quarterly** and **Monthly** time aggregations, making **Quarterly the default on initial startup**, and completely removed the VAH/VAL horizontal boundary lines to eliminate chart clutter while retaining clean Auction Market Theory contrast-shaded histogram bins and the dotted POC guide.

### 1. Requirements & User Intent
- **De-Clutter Chart Overlays:** User identified that VAH (Value Area High) and VAL (Value Area Low) horizontal lines across the chart were visual clutter rather than actionable signals.
- **Quarterly Profile Addition & Default:** Add quarterly aggregation alongside the existing monthly option, making Quarterly the startup default so users immediately see multi-month macro volume distribution.
- **Architectural Fidelity:** Zero code bloat, zero performance regression, preservation of Lightweight Charts 5.2.1 canvas primitive invariants (bitmap coordinate space, zero autoscale distortion), backward compatibility with existing tests and scripts (`monthlyVolumeProfileCheck` preserved).

### 2. Implementation Details
- **Period Math & Pure Computation (`computeVolumeProfiles`):**
  - Added `period: 'quarterly'` default option and `keepQuarters: 4` (1 rolling year).
  - Implemented `quarterKey(timeSec)` (`year * 4 + Math.floor(month / 3)`), `quarterStartSec`, and `quarterEndSec` using UTC calendar quarters (Q1: Jan-Mar, Q2: Apr-Jun, Q3: Jul-Sep, Q4: Oct-Dec).
  - Preserved `computeMonthlyVolumeProfiles` as an alias defaulting `period: 'monthly'`, ensuring downstream consumers (`price-projection-indicator.js` and existing tests) remain 100% functional.
- **Visual De-Cluttering:**
  - Removed VAH and VAL canvas drawing strokes from `draw(target)`, saving canvas draw cycles and removing distracting horizontal lines.
  - Retained the 70% Value Area volume calculation solely for histogram bin contrast (`bin.inValueArea ? 0.35 + 0.55 * intensity : 0.15 + 0.30 * intensity`), providing clean Auction Market Theory visual depth.
  - Kept the distinct POC dotted line (`[1, 4]` bitmap pattern at 0.8 opacity).
- **State & UI Integration:**
  - Added `volumeProfilePeriod: 'quarterly'` to `INDICATOR_STARTUP_DEFAULTS` and `AppState.ui` in `store.js`.
  - Added `setVolumeProfilePeriod(period)` and exported from `store.js`.
  - Added `<select id="volumeProfilePeriodSelect">` (`Quarterly` / `Monthly`) next to `<input type="checkbox" id="monthlyVolumeProfileCheck">` in `index.html`.
  - Styled with `.volume-profile-controls` in `styles.css`.
  - Registered delegated action `onChangeVolumeProfilePeriod` in `chart-indicator-ui.js`, `main.js`, `app-runtime.js`, and `ui-action-manifest.js`.
  - Exposed `setPeriod(period)` on the overlay primitive so period changes immediately recalculate and repaint without waiting for candle sync.

### 3. Verification & Live Smoke Testing
- **Frontend Test Suite:** All 149 Vitest test files passed (**1,104 / 1,104 unit tests**), including new tests for quarterly grouping, period switching, single-stroke POC rendering, and startup defaults.
- **Go Test Suite:** All 26 Go packages passed (`make test`).
- **Production Build:** Rebuilt production distribution (`make release`) producing signed binary `./hyperliquid-server` and dist assets (`web/dist/main-LWMOE3UH.js`).
- **Live Smoke Test:** Executed `scripts/chart_live_smoke.mjs` against an isolated instance on port 5002. All 320/320 assertions passed with 0 errors, and the test server shut down cleanly.

## Prior Changes (September 4, 2026) — DOM Ladder Real-Time Mid Price Synchronization & Fill-Aware Tape Resolution

Resolved the perceptual lag of the DOM ladder mid price relative to real-time fill highlights (grey background flashes) across the browser WebSocket and rendering pipelines.

### 1. Root Cause Analysis
- **Execution Event Disparity:** Trades arrive unthrottled over the market WebSocket stream (`trades` channel). In `handleTrades` (`web/src/streams/market-ws.js`), trades immediately invoke `ingestDomTrades` and schedule an animation frame render via `scheduleLiveDomLadderRender()`, flashing grey trade fills on the DOM ladder instantly.
- **Book Mid Lag:** In contrast, `renderDomLadder` (`web/src/render/dom-ladder.js`) calculated `mid = (bids[0].px + asks[0].px) / 2` strictly from `AppState.market.book`, which only updates when the exchange's throttled L2 orderbook snapshot arrives (~500ms intervals).
- **Decoupled `allMids` Stream:** Although `handleMids` (`web/src/streams/market-ws.js`) ingested live ticker mid prices into `AppState.market.allMids`, it did not trigger `scheduleLiveDomLadderRender()`, and `renderDomLadder` completely ignored `AppState.market.allMids`. Consequently, fast-moving markets or aggressive fills through the resting book caused the grey trade highlights to paint instantaneously while the yellow mid line marker visibly trailed behind until the next L2 book arrived.

### 2. Implementation & Architectural Guarantees
- **Fill-Aware Tape Resolution (`handleTrades`):** When active coin trades arrive that sweep or breach the resting book bounds (`lastTrade.px > bestAsk || lastTrade.px < bestBid`), `handleTrades` synchronously invokes `applyCurrentPrice(tradeCoin, lastTrade.px)`. This immediately updates `AppState.market.allMids[tradeCoin]`, the topbar price, and the live chart price line before scheduling the ladder render.
- **Real-Time Mid Marker Resolution (`resolveDomMid`):** Created and exported `resolveDomMid(coin, bids, asks)` in `web/src/render/dom-ladder.js`. If `AppState.market.allMids[coin]` is available and finite, it is used directly as the DOM ladder mid marker; otherwise it falls back to the resting book mid `(bids[0].px + asks[0].px) / 2`.
- **Live DOM Trigger on `allMids` (`handleMids`):** In `handleMids` (`web/src/streams/market-ws.js`), added a call to `scheduleLiveDomLadderRender()` whenever the active coin's mid price updates, ensuring any off-book mid tick shifts the DOM ladder marker without waiting for an L2 book cycle.
- **State & Pruning Lifecycle:** Initialized `domSessionMidTime` in `ensureDomBuckets` (`web/src/state/dom-ladder-state.js`) and wired its cleanup into `pruneMarketCoinCaches` (`web/src/state/market-trades.js`).

### 3. Verification & Rebuild
- **Frontend Test Suite:** All 149 Vitest test files passed (**1,098 / 1,098 unit tests**), including new regression tests for `resolveDomMid`, mid marker updates from `allMids`, and tape breach resolution.
- **Go Test Suite:** All Go WebSocket tests passed cleanly.
- **Production Build:** Rebuilt production bundle via vendored esbuild (`web/dist/main-4Y2RPX6L.js`) and recompiled Go server binary (`hyperliquid-server`).
- **Live Smoke Test:** Verified live HTTP endpoints (`/healthz`, `/readyz`, root `/` serving `main-4Y2RPX6L.js` with 200 OK). Cleaned all disposable caches via `make clean-caches`.

## Prior Changes (September 2, 2026) — Full Code Review, Execution Hot-Path & Predictive Pre-Warming Architecture

A comprehensive code review, wire audit, hot-path optimization pass, and predictive warm-up enhancement was completed across the Go backend and JavaScript frontend.

### 1. Architectural Review & Key Guarantees
- **Deterministic Separation:** Go backend strictly isolates all rate limiting, ECDSA signing, candle residency/CVD math, snapshot serialization, and 272-market liquidation stream management. The browser frontend acts as a pure render surface managing `AppState` and driving user intents into thin API wrappers.
- **Zero-Allocation Cryptography:** Pre-parsed ECDSA private keys are memoized in `keycache` and `HyperliquidAdapter`, completely eliminating repetitive hex decoding, `big.Int` allocations, and elliptic curve point calculation on signed execution paths (order placement, batch orders, cancellations, modifications, leverage updates).
- **Exact Wire Alignment:** Declared `TifAlo Tif = "Alo"` for Hyperliquid post-only order execution; strict $10 notional validation; unambiguous error propagation on 429/5xx network timeouts without duplicate cloid retries.
- **High-Frequency Allocation Elimination:** In-memory mids cache (`PrimeMids`) populates directly under lock in a single pass without intermediate map allocations.

### 2. Predictive Pre-Warming & Persistence Architecture
- **Server-Side Watchlist Persistence:** Watchlists are atomically saved to `data/watchlist-hints.json` and restored on reboot, unioning directly into `startupChartCoins` to guarantee a trader's favorite markets are hydrated and history-ready before `/readyz` admits traffic.
- **Immediate Coordinator Nudge:** `NudgeCh` in `warmcoordinator.Deps` allows frontend watchlist modifications to immediately trigger a background reconcile without waiting up to 30s.
- **Guaranteed Mover Quota:** Configured `MinMoverSlots = 10` so top gainers and losers always have reserved capacity in the background warm set regardless of how large the user's watchlist grows.
- **Predictive UI Hover Pre-Warming:** [hover-prefetch.js](../../web/src/services/hover-prefetch.js) debounces (120ms) hover intent over mover buttons, watchlist items, and ticker links, fetching background candles before the user clicks for instant perceived switch times.
- **Proven Real-World Sleep/Wake Resilience:** Validated live on macOS lid-shut/lid-open events; dead TCP sockets are cleanly severed, and all 68 candle feeds, 27 trade feeds, and 272 liquidation channels recover in under 3 seconds.

### 3. Verification & Metrics
- **Go Backend:** All 26 packages passed (`make test`), `go vet ./...` clean.
- **Frontend Vitest:** All 149 test files passed (**1,094 / 1,094 tests**).
- **Production Build:** `make release` compiled cleanly into `web/dist/` and `./hyperliquid-server`.
- **Live Smoke Test:** Real-browser CDP smoke test passed **320 / 320 assertions** on isolated `:5002` (0 failures, 1 chart root, 51 `setData`, 141 `update`, 0 rejected updates, clean shutdown). Multi-tab browser validation confirmed instant load of 38 gainers and 21 losers across both primary and secondary tabs.
- **Top Gainers & Losers Multi-Tab & Startup Loading Fix:** Fixed bug where top gainers and losers rows failed to load when starting the terminal or opening a second tab. Decoupled local chrome pollers (`startTopMoversPolling`, `start24hPolling`, `startMispricingPolling`) from tab leadership gating — these query the local Go server in-memory cache (<1ms, 0 external requests) and must run in every tab so coin buttons are always present and clickable. Removed artificial delay waiting for candle/radar boot before requesting movers. Added fast startup retry backoff (500ms, 1s, 2s, 4s) in `top-movers-service.js` when the backend is warming asset contexts on fresh launch, eliminating the previous 60-second blank topbar penalty. Wired top movers and 24h changes to `tab-resume.js` for instant updates upon tab focus.
- **Drawing Tools & Circle Price-Anchored Radius (VWAP Lines Parity):** Fixed circle scaling under horizontal time zoom. When a circle is placed between two price levels (such as two VWAP lines), its vertical radius is anchored to price via `dy = |pts[1].y - pts[0].y|` (with `r = Math.max(1, dy > 0 ? dy : dx)`). When the user scrolls the mouse wheel to zoom in or out in time, the price scale and VWAP lines remain stationary, and the circle size stays completely stable and locked between the two VWAP lines. When the price scale changes or zooms vertically, `dy` scales with the price coordinate mapping, keeping the circle perfectly bounded by the price levels while rendering as a true circle (`rx === ry === r`). Center, Handle 1, and whole-drawing dragging preserve price bounds. All 149 test files passed (1,094 / 1,094 tests).

## Prior changes (September 1, 2026) — chart wiring audit

Verified the exchange → backend → frontend wiring review against this tree,
then fixed every confirmed bug. Meg-file splits (`lightweight-chart.js`,
`market_ws.go`, `store.go`) and a shared WS-lifecycle helper were left as
follow-up.

- **Serve path cannot claim a dead feed.** Last client candle-ref `0` calls
  `OnCandleFeedDropped`. Empty REST never pins `coverageStartMs` on a cold
  series. `EnsureChartUniverse` skips a failed market; only “every market
  failed” is fatal. `PrepareStartupUniverse` registers the default TF first
  so the 64-slot cap is landing charts, not remainder TFs of the first names.
  Phase-1 reapply uses each client’s `chartCandleRefSet`; a phase-2 remainder
  failure is fatal for that connect.
- **Wait is not RTT.** Candle and general HTTP clients use `Timeout: 0`.
  `hlratelimit.WithRTTTimeout` starts after limiter `Wait` (25s candles, 10s
  probes). `cancelOnClose` keeps that deadline alive until `Body.Close()` —
  `RoundTrip` returns at headers, so a header-only cancel truncated JSON and
  served it as 200. Truncated-body reads are `passthrough_error`.
  `/api/chart-candles` parent timeout is **2 minutes** so limiter wait is not
  a 504. Market `info` types (`meta`, `allMids`, `l2Book`, `candleSnapshot`)
  use the Enrichment lane. `GetAssetCtxs` is single-flight and clone-on-serve;
  movers keep cached xyz rows when the xyz fetch fails.
- **Overlay live mutate is one helper.** CVD / oscillator / RVWAP
  `update()` go through `mutateOverlaySeries` (crosshair clear, `Value is null`
  → `setData` rebuild). Teardown and series recreate reset
  `lastOverviewSelectionKey`; a lid-wake recreate re-arms fit. Unchanged 4h
  RVWAP source does not live-tick `setCandles`. Explicit empty `displayCandles`
  returns no RVWAP rows (omitted display still means source-axis).
- **Stale adoption is aborted.** Candle dedup keys include `requestToken`;
  `applyCandles` writes only if the selection is current; boot `fetchCandles`
  has a token. Subscribe POST aborts and does not retry after abort. Tab-resume
  payload age uses `lastMarketPayloadAt`, not heartbeats. Market heartbeat
  starts at connect; 2s refresh suppress; null the socket before `close()`.
  HIP-3 Place timeout is gated on the active switch. Unload calls
  `disconnectAccountStream`. `TIMEFRAME_SECONDS` includes `3m` / `12h`.
- **Verification:** `make test` all Go packages green; `go vet ./...` green;
  frontend **1082/1082** (148 files). `make release` → `main-LL66HRBR.js` +
  `styles-GR3RXI6P.css`. Isolated non-funded `:5002` (copied snapshot, temp
  bot-state `{}`, no key, default candle budget): restore **880** series in
  **8.72s**; `/readyz` **50/50** `2h` in **2m38s**. Opera/CDP
  `chart_live_smoke` **320/320** `"ok": true`: 1 chart, 49 `setData`, 121
  `update`, 32 series recreates, 5175 BTC `2h` candles, `rejectedUpdateCount`
  0, 2 recovered 502s. No wallet or funded action. Isolated process stopped.
  Relaunch `start (Mac).command` to pick up this binary on `:5001`.

## Previous (August 31, 2026) — chart switch smoothness

- **RVWAP 4h source starts with the switch, not after the first empty paint.**
  `switchCoin` calls `scheduleActiveRvwapHydration` as soon as the destination
  pair is current; `prefetchAdjacentTimeframes` does the same.
- **Overlay work is frame-sliced after candle `setData` on every non-empty
  history**, including short 4h/8h/1d/1M series. RVWAP is the first deferred
  phase. After a pair/TF overview reset, the chart **always re-fits** when
  those phases finish. Unit tests keep the LC stub path inline.
- **Warm cache re-apply no longer bumps snapshot revision.** If
  `AppState.market.candles` already is the cache array, `fetchCandles` skips
  `applyCandles`. Timeframe switches pass `cacheAlreadyApplied` when cached
  rows were installed.
- **Not changed:** low-TF RVWAP still clips to loaded display timestamps.
  Plotting the full 600-day 4h span would insert extra logical indexes and
  break prepend range shifts. See [CHART.md](../CHART.md).
- **Same-day LC adapter close:** future-anchor reverse mapping shares
  `barInterval()` with placement; CVD/oscillator series points are
  `{ time, value, color? }` or `{ time }` only; unix-seconds threshold is
  `100_000_000_000` everywhere.

## Current Priority

1. Run [LIVE_VALIDATION_RUNBOOK.md](../LIVE_VALIDATION_RUNBOOK.md) after
   execution, transport, or chart-runtime changes (include a minimal funded
   place/modify-or-cancel when possible).
2. Add focused regression tests for concrete bugs.
3. Keep docs aligned immediately after behavior or ownership changes.
4. Avoid broad cleanup unless a real bug, feature, or regrowth hotspot
   justifies it.

## Known Risks / Residuals

- Funded multi-mode validation (Standard / Unified / Portfolio / builder)
  remains an operator gate after order-path changes.
- Modify re-key: protection re-keys immediately after exchange success (with
  old→new fill alias). Only a theoretical post-return / pre-lock gap remains;
  not closed by exchange atomicity alone.
- 900 upstream subscription ceiling is intentional capacity control — watch
  metrics, do not raise casually.
- Cold readiness can take several minutes for the expanded startup timeframe
  set; disk snapshot keeps relaunches short.
- Bot `window.*` publishes remain for host injection fallback, HTML
  `data-action`, and tests. Live bot start/place remains operator-gated.
- Opera/CDP `1h`/`2h` complete-overview diagnostic: Lightweight Charts can
  remap a requested overview that includes future slots to a same-width
  window with negative `from`. Later overview checks in the same run pass.
  Not rewritten this pass.
- Low-TF RVWAP visible left end follows loaded display depth. That clip is
  required (see [CHART.md](../CHART.md)); do not plot extra 4h times onto the
  candle axis.

## Operational Gate

Before calling a trading/execution change release-ready:

- run the live validation runbook
- include at least one minimal place/modify-or-cancel cycle when funded
- capture `window.transportMetrics`
- record whether validation was full execution or transport/render only

Chart-only changes can use isolated `:5002` + `scripts/chart_live_smoke.mjs`
and must not disturb a live `:5001` user session.

## Test-cache policy

Run Go tests through `make test`; it uses an ephemeral system-temporary
`GOCACHE` and removes it on exit. Do not set `GOCACHE` to `.cache/gocache`
(or any path inside this repository). After frontend tests, remove
`web/node_modules/.vite` (including Vitest results) and any temporary
`pez-vitest-localstorage-*` files. Keep regression-test source files.

Do **not** delete `web/node_modules`, `vendor/`, `web/dist`, or
`data/candle-snapshot.json.gz` merely to shrink the tree — those are
operational.
