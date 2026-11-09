# PEZ$

Single-user Hyperliquid trading terminal: Go backend plus a vanilla ES-module
frontend. Exchange is Hyperliquid mainnet and xyz HIP-3 only.

**Docs:** [docs/README.md](docs/README.md)

Latest scanner advancement: [November 4 Scanner Stabilization, 2R–3R Swing Targets, $25M OI Floor & 5–10% Move Backtest](docs/SCANNER_IMPLEMENTATION_STATUS.md)
re-orders the signal hierarchy placing structural resistance/support tests ahead of generic taker flows, gates `WHALE_ACCUMULATION` and `WHALE_DISTRIBUTION` by structural boundaries (permanently fixing the BTC 30D resistance flipping scenario), debounces the candidate state machine so unconfirmed contested watch noise cannot destroy established swing setups, establishes an expanded $25M Open Interest cutoff (growing the qualified universe from 39 to 60 instruments), computes mathematical 2R/3R swing targets rendered in the UI detail modal, normalizes intensity to a 10-point scale, and completes an exhaustive 13,868-signal multi-horizon backtest (69.8% capture of $\ge 5\%$ moves and 47.6% of $\ge 10\%$ moves over 14 days; 89.8% capture of $\ge 5\%$ moves over 90 days). Verified with 100% pass across all 305 Vitest scanner tests and 98 Python parity tests.

Prior scanner advancement: [November 1 1-Day to 1-Month Swing Horizon Hardening & Dynamic Responsiveness](docs/SCANNER_IMPLEMENTATION_STATUS.md)
deploys Schmitt-trigger level hysteresis (preventing micro-tick straddle flip-flops on VWAP touches), atomic setup stickiness state retention (synchronizing invalidations, execution profiles, and tactical guidance), urgent regime shift fast-tracking (`CLIMAX_TOP`, `CLIMAX_BOTTOM`, `LIQ_FLUSH`, `TOP_BREAKDOWN`, squeezes), and adaptive EMA score smoothing ($\alpha = 0.75$ on volatility jumps $\ge 12$, else $0.25$). Verified across all 244 Vitest tests and 62 Python model tests (100% pass rate).

Prior scanner advancement: [November 1 Correctness, Invariant Hardening & Live Audit](docs/SCANNER_CORRECTNESS_AUDIT_2026-11-01.md)
guarantees stop-loss invalidation prices are strictly bounded relative to market price (eliminating long stops above market and short stops below market), hardens DCA safety boundaries, fixes a 100x squeeze funding display magnification, connects candidate reversal bars to confirm blow-off climax tops and capitulation bottoms into `EARLY CONFIRM`, prioritizes executed orderbook absorptions and whale accumulation prints over generic oscillator distance proxies, and calibrates active whale flow weighting (e.g. ZEC $1.98M whale buy calibrated from 39 to 71). Verified across 16 live terminal screenshots on port 5001 and 100% pass across all 238 scanner tests.

Prior scanner advancement: [October 31 Systematic Parity & Intra-Week Trading Horizon](docs/SCANNER_CORRECTNESS_AUDIT_2026-10-31.md)
establishes bidirectional tactical VWAP horizons (`7D resist` / `30D support`), replaces multi-year inception anchor distortion with 365-day rolling extremes and tax-year anchors (`avwapYtdHigh` / `avwapYtdLow`), and symmetrizes collision resolution and directional squeeze execution (`funding > 0.015`) to serve intra-week swing trading (2–7 days) without flattening natural market asymmetry. All 202 Vitest suites (1,988 tests) and all 89 Python parity tests pass with 100% parity.

Prior scanner advancement: [October 30 Signal Stage Differentiation & Empirical Analysis](docs/SCANNER_DCA_VS_CONFIRMED_ANALYSIS.md)
classifies market opportunities into `CONFIRMED` (directional moves with verified structural support/resistance defense and technical stop-loss invalidation) versus `EARLY_DCA` (statistical dislocations, capitulation flushes, and overextensions requiring multi-tranche DCA scaling grids).
Evaluated across 102,972 hourly bars in 20 markets over ~215 days: DCA tranche scaling on Early setups boosted 48h win rate from 50.9% to 60.4% (+9.5%), tripled net returns (+0.38% to +1.38%), and doubled profit factor (1.21 to 2.27), while Confirmed directional setups delivered +0.54% net return and 6.12% MFE under single-stop execution. All 202 Vitest suites (1,978 tests), 86 Python parity tests, and Go builds pass.

Latest runtime verification: [October 29 port 5001 live verification](docs/PORT_5001_VERIFICATION_2026-10-29.md)
confirms 8h+ continuous uptime, zero upstream 429s, 5–16ms resident chart reads, 14/14 exchange
parity smoke checks passed (360 closed candles matching Hyperliquid), and 100% pass across all 202
frontend Vitest test suites (1,972 tests), `go vet`, and Go unit suites.

Latest candle history & speed repairs: [October 28 candle history completeness and speed](docs/CANDLE_HISTORY_AUDIT_2026-10-28.md)
bypasses background semaphore serialization for visible chart requests (eliminating 8s builder
perp stalls), floors token budget debt at `-burst` with real-clock burst borrowing (eliminating
63s interactive debt lockups), increases frontend history chunks to 2,500 bars, and immediately
loads complete active chart history via `ensureActiveChartFullHistory()`.
All 202 frontend test suites (1,972 tests) and all uncached Go packages pass; release rebuilt
and compacted. [Port 5001 live verification](docs/PORT_5001_VERIFICATION_2026-10-28.md) confirms
1.49ms memory-served candle reads, `slotWaitMs: 0`, `budgetWaitMs: 130ms`, zero 429s, and 1.2s auto-reconnects.

Latest architecture & wiring audit: [October 28 codebase architecture and wiring audit](docs/ARCHITECTURE_WIRING_AUDIT_2026-10-28.md)
enforces 1:1 route/auth policy parity, offline CSP self-containment, structured HTTP error
classification, and synchronous market session wiring.

Latest cleanup: [October 27 final release verification](docs/FINAL_CLEANUP_2026-10-27.md)
completes the shared launcher/build workflow, removes static frontend import
cycles and fixes a DOM reset-selector race found during live acceptance.
The full regression suites pass; final isolated live and compaction evidence
is recorded in the linked report. The release is rebuilt and compacted.
[Running-release follow-up](docs/RUNNING_RELEASE_FOLLOWUP_2026-10-27.md): the
operator has activated this release in `pez_HL321`. Health/readiness pass;
128 sampled closed candles match exchange data, warm BTC reads take 1.4–3.4 ms,
and the saved candle cache respects its 6,000-candle cap per series.

Latest refresh repair: [October 26 candle scheduling](docs/CANDLE_REFRESH_REPAIR_2026-10-26.md)
removes implicit forming-tail renewal from closed-history reads, reuses independently
satisfied queued work, and absorbs earlier repair ranges at the correct weight.
The rebuilt release passes the full suites and all nine live gates. Restart the
normal launcher to activate it.

Latest chart cleanup: [October 26 viewport and fetch simplification](docs/CHART_SIMPLIFICATION_2026-10-26.md)
preserves inspected timestamps when recovery inserts missing candles, shares
one viewport policy across series mutations, and makes fetch intent/proof
explicit. Frontend and signed backend are rebuilt; restart the launcher and
refresh to activate both. Validation and compact-release details are linked.

DOM reset schedule: [universal UTC resets](docs/DOM_RESET_SCHEDULE_2026-10-25.md)
adds weekly, daily and manual modes for all markets. Weekly Monday 00:00 UTC is
the default. Old profiles are archived before rollover, and their DOM whale
markers clear with the new generation. Restart the launcher and refresh to
activate the rebuilt frontend/backend.

**Repository-wide source rule:** Bybit is strictly a liquidation source. Its
events may be recorded, displayed and used in liquidation-related calculations.
Bybit must not supply general prices, candles, order books, trade/whale flow,
volume profiles, CVD, funding, account/position data or execution inputs anywhere
in this codebase. Liquidation-event prices retain their venue and price kind;
they must not replace Hyperliquid market prices. See
[the architecture contract](docs/ARCHITECTURE.md#bybit-source-boundary) and
[the October 13 scanner audit](docs/SCANNER_DEEP_AUDIT_2026-10-13.md).

Chart follow-up: [October 23 watchlist history review](docs/CHART_WATCHLIST_FOLLOWUP_2026-10-23.md)
repairs stale watchlist tails, incorrect hover-prefetch arguments, redundant sparse
history reads, and blank-chart recovery after transient failures. Complete fresh
browser caches paint immediately; stale/cold charts fetch current history before
painting. Startup readiness covers default 4h history and its CVD sources. Other
timeframes warm in the background; admitted watchlist charts on clients' active
timeframes also receive budgeted recent-range refreshes. Exchange retention,
listing age, network latency, and shared-budget contention still bound loading.
See the linked record for current verification and cleanup results.

Operator follow-up: [October 13 scanner screenshots](docs/SCANNER_SCREENSHOT_REVIEW_2026-10-13.md)
reproduce BTC intensity 67 and HYPE 73, explain wallet sample coverage and
concentration, and confirm coherent candidate/WATCH labels. These are bounded
screenshot and implementation checks; prior full release acceptance remains
its dated record. Final cleanup preserves the running operator and saved data.

Scanner repair: [October 13 accuracy fixes](docs/SCANNER_REPAIR_2026-10-13.md)
resolve all six reproduced audit findings, pool attribution and stale hydration
selection. Independent CVD repairs now reach scanner reads; oscillator-only
distance hypotheses remain WATCH. Factor weights and numeric thresholds are
preserved. Bybit liquidation activity remains available, while its bankruptcy
price cannot establish native execution-price rejection. Scanner turnover and
HL session-gap labels describe what their inputs actually measure. Validation,
rebuilt-release live checks and cleanup are recorded in the report. Restart the
normal launcher and refresh to activate both rebuilt components. All 1,860 frontend,
166 Python and 750 Go race tests pass, along with vet, 5,600 cache comparisons
and all eight live smoke gates.

News repair: [October 13 publisher polling](docs/NEWS_FETCHING_REPAIR_2026-10-13.md)
uses bounded publisher freshness, validates RSS/Atom roots and expires deadlines
across sleep. All 749 Go race tests, vet and rebuilt-release recovery checks pass.
The operator has restarted on port 5001: health/readiness pass, all news providers
currently report healthy, and CryptoSlate recorded 14 successful/unchanged fetches
with zero errors over approximately 65 minutes. Final disposable-file cleanup is complete.

Compression cleanup: [October 13 compact release](docs/COMPACT_CLEANUP_2026-10-13.md)
removes obsolete bundles, unused code and caches, and reduces the production
server size. Use `make compact` before archiving; refresh older open tabs afterward.

Fresh verification: [October 13 runtime checks](docs/RUNTIME_VERIFICATION_2026-10-13.md)
pass the complete regression/race suites, exact scanner comparisons, independent
build checks and live chart/scanner/orderbook/recovery plus profile restart checks.
No production code changes were needed; evidence and bounded-observation limits are recorded.

Latest bottleneck repairs: [October 12 incremental follow-up](docs/WIRING_EFFICIENCY_FOLLOWUP_2026-10-12.md)
reuse verified scanner history aggregates, share indicator windows, remove retired
render wiring, paint funding/account results independently and skip rejected
candle work. The changing-candle computation fixture improves **5.66×** with
identical output. All **1,829 frontend tests**, **746 top-level Go race tests / 22
packages**, **85 scanner validation tests**, vet and **12 harness tests** pass.
The signed release is rebuilt; all eight final live gates pass. Review evidence,
source diff, the earlier chart comparisons, harness correction and cleanup are recorded in the
report. Restart the normal launcher and refresh to activate the rebuilt release.

Earlier efficiency audit: [October 12 wiring performance](docs/WIRING_EFFICIENCY_AUDIT_2026-10-12.md)
removes repeated scanner serialization/window scans, candle copies, flow expiry
scans and per-tab broadcast encoding; public metadata paints without waiting for
account leverage. Paired computation benchmarks improve scanner evaluation by
**1.75–3.32×**, flow ingestion by **5.61×**, and four-tab fan-out by **3.87×**.
All **1,819 frontend tests**, **746 top-level Go race tests / 22 packages**, vet,
signed/compressed rebuild checks and all eight exact-release live gates pass.
Remaining scanner computation and benchmark limits are recorded in the report.
Restart the normal launcher and refresh to activate both rebuilt components.

Latest wiring repair: [October 12 frontend-to-origin audit](docs/FRONTEND_ORIGIN_WIRING_AUDIT_2026-10-12.md)
traces all 53 API operations and repairs delayed-response ownership, builder
positions/orders, palette conflicts, preview work, bot stopping, tab polling,
funding, chart validation and cache retention. The redundant BOOK meter above
Flow is removed; live DOM depth and Flow/Whale meters remain. Source diff, endpoint inventory,
full test results and live smoke evidence are linked in the report. Restart the
normal launcher and refresh to activate the rebuilt frontend/backend together.

Latest DOM precision repair: [October 11 price audit](docs/DOM_PRICE_PRECISION_2026-10-11.md)
replaces legacy tick floors with metadata-derived perp precision, preserves
zero size decimals, and keeps decade-crossing rows valid when picked. All 292
active native/xyz markets pass the 7,300-row snapshot audit and all 1,773 frontend
tests pass. Frontend rebuilt; refresh to activate.

Latest execution repair: [October 11 trading review repairs](docs/REVIEW_REPAIR_VERIFICATION_2026-10-11.md)
fix all 11 verified findings: explicit limit intent, captured signing sessions and
bot ownership, durable/nonblocking protection, partial bulk feedback, and account
snapshot consistency. All **1,760 frontend tests**, **729 Go race tests / 22
packages**, vet, signed rebuild, and required live checks pass. Scanner passed its
longer warm-up follow-up on the final binary. Restart the normal launcher and
refresh to activate the new API contract.

Earlier cleanup: [October 11 cleanup and rebuild](docs/CLEANUP_REBUILD_2026-10-11.md)
removes 69 unused CSS rules and about 3.3 GB of disposable caches. Maintained
regression tests remain; all 1,752 frontend tests pass. Frontend and signed
server are rebuilt, including the DOM profile-side dimming. Restart the normal
launcher and refresh to activate.

Latest chart work: [RVWAP lower-timeframe extensions](docs/RVWAP_CONTINUATION_2026-10-10.md)
draw dashed confirmed-value rays through the current candle to the right price
scale. Closed 4h calculations and historical timestamps stay unchanged. All
**1,752 frontend tests**, 63 focused checks, 12 harness tests, signed release
rebuild, 88 compression checks and **363 isolated live chart checks** pass.
The tightly zoomed 5m browser view confirms rays and center labels remain visible
with the source endpoints offscreen. Restart the normal launcher and refresh to activate.

Latest DOM work: [durable volume profile](docs/DOM_PROFILE_IMPLEMENTATION_2026-10-10.md)
keeps executed history at its prices across coin switches, browser refresh and
server restart. Whole-profile scaling and compact coverage states make SESSION
history useful without adding visual noise. Expanded DOM hover/tap/focus details
are removed; visuals and LEVEL/CUMULATIVE, SESSION/10s/30s/60s, reset and scale
controls remain. Live book
stays left, history and both buy/sell whale markers stay right. At each profile
price, the smaller executed side is dimmed to 30% of the dominant side's
brightness; equal volumes retain equal brightness.
The empty lane between live depth and price flashes bullish for buy takers and
bearish for sell takers, with a visible minimum brightness and a 1.2-second fade.
[Historical flash calibration](docs/DOM_FLASH_CALIBRATION_2026-10-13.md) keeps
BTC's full-brightness threshold at $100k and scales other tickers using seven
days of hourly execution-size history, with a $1k floor. Flash totals use a
true rolling 1.2-second window; expired executions never brighten grouped rows.
The calibration update passes **1,873 frontend tests across 194 suites**, including
75 focused calibration/DOM tests. The original profile release's Go, browser and
persistence verification is recorded in its report. Refresh to activate the
rebuilt frontend.

Latest maintenance: [October 10 execution/security audit and cleanup](docs/EDGE_CASE_REPAIR_2026-10-10.md)
repairs ticket/TWAP/scale risk, exchange acknowledgments, execution-price
freshness, fill handling and account ownership. The required toolchain is Go
1.26.9 with patched networking dependencies. All 1,720 frontend and 694 Go race
tests pass; unused helpers and approximately 2.9 GB of disposable caches/reports were
removed while retaining regression coverage, saved data and release graphs.
The signed release is rebuilt and all eight isolated live gates pass. Restart
the normal launcher and refresh to activate; funded/overnight acceptance remains separate.

The [folder-size follow-up](docs/EDGE_CASE_REPAIR_2026-10-10.md#folder-size-follow-up)
removed 518 older compression copies and prevents them accumulating on rebuild.
At that audit, the project measured approximately 252.6 MiB without the server
executable. The current rebuilt release footprint is recorded in the DOM report;
saved history and offline development dependencies remain the largest parts.

[October 9 compression cleanup](docs/WHALE_TRACKER_EXPANSION_2026-10-09.md#compression-cleanup)
reclaimed 22.38 MiB and retains its dated archive record. The
[October 8 cleanup](docs/COMPRESSION_CLEANUP_2026-10-08.md) retains its earlier record.

Earlier maintenance: [news-feed edge-case repair](docs/NEWS_FEED_EDGE_CASE_REPAIR_2026-10-08.md) honors publisher retry deadlines, preserves accepted cache validators after failed reads, and decodes EIA Latin-1 XML. At that release, all 669 Go race tests, vet, signed build and 20/20 final browser gates passed. The existing port 5001 process was left running.

Latest scanner audit: [wallet tracking logic audit](docs/SCANNER_WALLET_LOGIC_AUDIT_2026-10-16.md) verifies signed coin quantity tracking, price-neutral revaluation, asymmetric conflict demotion, and adds opposing whale position tactical guidance. Passed Go tests, 85 Python validation tests, 246 scanner tests, signed release rebuild and cache cleanup.

Earlier scanner work: [wallet evidence expansion](docs/WHALE_TRACKER_EXPANSION_2026-10-09.md) adds sampled exposure, breadth, concentration, actual observation intervals, full wallet inspection and an independent transition feed. Passed 1,694 frontend tests, 166 Python tests, full Go race/vet, signed rebuild and all 25 final live scanner checks. All 38 candle sources verified after the longer warm-up. Restart the launcher and refresh to activate the rebuilt release.

Earlier [wallet tracking audit](docs/WHALE_POSITION_AUDIT_2026-10-08.md), [wallet provider research](docs/WHALE_POSITION_TRACKING_2026-10-08.md) and [evidence ranking](docs/SCANNER_RANKING_OPTIMIZATION_2026-10-08.md) retain their dated verification records.

Earlier maintenance: [October 7 dashboard repair](docs/DASHBOARD_REPAIR_2026-10-07.md).
That diagnostic used Stable Chrome **155.0.8059.39**. Public
candle responses are compressed; scanner accessibility and two saved history
gaps are repaired. Full frontend **1,639 tests**, Go race **647 top-level tests**,
**147 Python tests**, vet and Staticcheck pass. The rebuilt diagnostic passed
all **16 gates**, including live recovery/chart/scanner/book and profiling.
The user shortened the planned extended soak after at least ten minutes.
The final scanner-label rebuild passes the full frontend and all live/Lighthouse
checks: **97 performance / 100 accessibility / 100 best practices**, including
the otherwise unscored visible-label audit. See the repair report for exact
release evidence, cleanup and unavailable-history limits.

Earlier [smoke completion](docs/SMOKE_COMPLETION_2026-10-05.md) records the
previous release's live checks and operator acceptance. The retired UI stress
harness remains retired. Obsolete defect observation fixtures and generated
test reports/caches were removed; normal regression tests are retained.

Historical cumulative DOM release details: [release verification](docs/CURRENT_RELEASE_VERIFICATION_2026-10-04.md).
The new visual release defaults to per-level depth and retains cumulative mode.
The prior orderbook smoke passed 16 checks (p95 16.5 ms BTC / 16.1 ms
NEAR). The final October 8 book test passes 16 checks at p95 16.1 ms BTC / 16.2 ms NEAR.
Cleanup previously archived 23.6 MB of older build output while preserving recent release graphs.

Earlier release checks: [October 4 performance follow-up](docs/PERFORMANCE_FOLLOWUP_2026-10-04.md).
Fast near-depth and best-quote feeds remove the observed five-second ladder
wait; price displays update on the next paint. Verified by 1,624 frontend tests,
the complete Go race suite across 21 packages, 341 live chart checks and a live
orderbook test with the saved 38-market watchlist. The former strict UI memory/performance gate is retired; practical
responsiveness was accepted after final chart/book checks. Obvious diagnostic retention, frame ownership, catch-up and redundant
funding-read issues are repaired. October 3 and October 4 cleanup removed generated
raw verification reports; documented results remain. Run `make clean-generated-data`
to remove disposable test reports and backtest caches after future checks. The
[saved-data cleanup](docs/SAVED_DATA_CLEANUP_2026-10-04.md) removed approximately
13 MB from the project while preserving candle persistence, settings, trade
history, and release files. Both release artifacts are rebuilt. Go 1.26.9 is
required. The [deep clean audit](docs/DEEP_CLEAN_AUDIT_2026-10-03.md) records the
latest dead-code removals and behavior-preserving consolidation.
[Trading verification](docs/TRADING_VALIDATION_2026-10-03.md) records
operator execution and independently checked account closure.

| Start with | For |
|------------|-----|
| [docs/EDGE_CASE_REPAIR_2026-10-10.md](docs/EDGE_CASE_REPAIR_2026-10-10.md) | October 10 execution and documentation audit, repairs and acceptance limits |
| [docs/PROJECT_STATUS.md](docs/PROJECT_STATUS.md) | Current build, latest change, known risks |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Ownership and module map |
| [docs/STRATEGIES.md](docs/STRATEGIES.md) | Bot runtime, Jev System One & Trade Signals |
| [docs/JEV_ENGINEERING_GUIDE.md](docs/JEV_ENGINEERING_GUIDE.md) | TypeSafe Jev Engineering Blueprint |
| [docs/CHART.md](docs/CHART.md) | Lightweight Charts 5.2.1 adapter |
| [scripts/scanner_validation/README.md](scripts/scanner_validation/README.md) | Institutional Market Opportunity Scanner & Backtest Suite |
| [docs/LIVE_VALIDATION_RUNBOOK.md](docs/LIVE_VALIDATION_RUNBOOK.md) | Browser / funded-session checklist |

## Run

The server serves `web/dist`, not source. Rebuild after any change.

```sh
./start\ \(Mac\).command    # builds frontend + backend, then starts; or: make run
```

On Windows, use `start (Windows).bat`. Both launchers use the same build and
readiness workflow. For a reusable local Go cache, set `PEZ_GO_CACHE=shared`;
the default cache is disposable. `make compact` rebuilds and removes obsolete
bundles and disposable files; refresh older tabs afterward.

Default listen is `127.0.0.1:5001`. Isolated chart smoke uses a separate
`:5002` process — do not point `scripts/chart_live_smoke.mjs` at a live
funded session.

## Tests

```sh
make test                  # Go, ephemeral GOCACHE
cd web && npm run test:run # Frontend Vitest suite
python3 -m unittest discover -s scripts/scanner_validation # Scanner parity & unit tests
node --test scripts/lib/recovery-smoke.test.mjs # Smoke harness checks
bash scripts/live_smoke.sh recovery # Isolated release recovery checks
bash scripts/live_smoke.sh all      # Frontend + Go race + live chart/scanner/recovery
bash scripts/live_smoke.sh diagnostic # Latest Stable Chrome + feed/performance/memory diagnostics
```

The diagnostic mode defaults to a ten-minute baseline; use
`PEZ_DIAGNOSTIC_MS=1800000 bash scripts/live_smoke.sh diagnostic` for thirty minutes.
It adds multiple tabs, CPU/network
throttling, controlled socket outage/recovery, traces, CPU profiles, heap snapshots
and an accessibility tree. It downloads official Stable Chrome for Testing into
`.tools/` and verifies the exact browser version. See
[usage and current results](docs/DASHBOARD_DIAGNOSTIC_2026-10-07.md).
The [October 7 repair report](docs/DASHBOARD_REPAIR_2026-10-07.md) records candle
compression, accessible scanner controls, historical gap recovery and cleanup.

## Institutional Opportunity Scanner

The scanner is currently used for informational market monitoring, not for trading decisions. Verification focuses on implementation correctness and source/display recovery; trade outcomes and predictive calibration are outside the current acceptance scope. See [scanner implementation status](docs/SCANNER_IMPLEMENTATION_STATUS.md) for the latest checked behavior and remaining verification gaps.

- **Scanner Liquidity Floors:** Requires at least $50M notional OI and $10M 24-hour notional volume. The active chart ticker does not bypass the scanner filter. These thresholds are not execution-liquidity or fill guarantees.
- **Full Data Stream Utilization:** Real-time synthesis of all terminal caches: `largeTradeCache` (aggressive whale flow & prints), `candleCache` (multi-horizon OHLCV, ATR, 7D/30D/90D/365D rolling VWAPs, Anchored VWAPs, Volume Profiles, Weekly CVD), `flowCache` (order flow deltas), `liquidationCache` (cascades & bursts), `newsByCoin` (ISO 8601 & unix ms parsed catalysts), `cvdReadings` (90D CVD oscillator & multi-week Weekly CVD bull/bear divergences), and `assetSnapshots` (OI turnover & macro extremes).
- **Evidence-aware labels:** `VOL SQUEEZE` requires measured closed-candle contraction; otherwise small-net-move activity shows `TURNOVER`. Funding-only positioning shows `SQZ RISK L/S`. Value-area fades test VAH/VAL, with heavily opposed fades marked `VP WATCH`. Absorption archetypes display `Weekly bull div` or `Weekly bear div` when current vs. prior week volume delta diverges from WoW price displacement. Upper-range drops and extended rebounds distinguish `TOP PULLBACK` from `TOP BREAKDOWN` and `RECOVERY RALLY` from `BOTTOM REV`; moderate drops above recent value do not become `CLIMAX BOTTOM`. Card scores are labeled `INT` for intensity; incomplete inputs show `PROV`, and opposing weekly CVD, oscillator, whale, Jev or strong news evidence shows `MIXED`/`WATCH`. News scoring filters retail/unrelated headlines and duplicates.
- **11-Factor Multi-Stream Engine:** Combines price overextension, liquidation cascades, volume turnover, funding stress, multi-horizon VWAPs & AVWAPs, CVD (oscillator & weekly divergence), whale flow, news, Volume Profile, liquidation pools, and stock mispricing. Scanner-derived candle indicators use adequately covered 4h history.
- **Tactical Archetypes:** Distinguishes lower-range rebounds (`BOTTOM REV`) from extended recoveries, upper-range pullbacks from moves below available structural levels, value-area locations, sweep reversals, absorption candidates, and squeezes.
- **Copilot System One Directional Confluence:** Integrates live Copilot signals into opportunity scoring (+up to 15 pt bonus for matching directional setups, -15 pt penalty and `⚠️ Toxic halt` guard on adverse microstructure sweeps).
- **Dual Sub-Tabs (OPPS & FEEDS):** Widened to 290px (`--col-scanner: 290px`), default-open. Houses ranked setups under `OPPS` and absorbs the live cross-exchange liquidation tape and closed-session Hyperliquid gap feeds under `FEEDS`.
- **Wallet inspection:** Hover details allow one second to move into the window. Expanding wallets, selecting an address or scrolling keeps it open; the header also offers **Keep open**. Close with **×**, Escape or an outside click. Live updates preserve wallet expansion, address selection and window position during inspection, and ranking changes keep the detail attached to its ticker.
- **Relocated Execution Co-Pilot:** Positioned in the Order Ticket with 1-click execution (`⚡ FILL COPILOT TICKET`), multi-horizon tabs (15m scalp, 4h intraday, 1d swing), and microstructure telemetry.
- **Letter Grading:** Maps non-linearly scaled composite scores into intensity grades (`A+` to `D`), available in the detailed tooltip. Grades do not imply directional confirmation.
- **Scanner Ranking and Validation:** Complete, coherent directional candidates precede WATCH and provisional rows; active toxic halts rank last. Intensity, volume and ticker break ties within each priority. October 8 verification passes 1,649 frontend tests, 84 Python tests, 6,000 seeded scoring/ranking scenarios and 17 live Chrome scanner checks. Historical simulator defects are repaired; factor weights remain unchanged. Predictive calibration still requires full historical multi-stream data. See [ranking results](docs/SCANNER_RANKING_OPTIMIZATION_2026-10-08.md), [simulation results](docs/SCANNER_SIMULATION_VALIDATION_2026-10-08.md) and [scanner method](scripts/scanner_validation/README.md).
