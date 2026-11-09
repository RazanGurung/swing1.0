# Documentation and execution edge-case repairs — October 10, 2026

## Result and scope

Repaired the concrete defects found in this audit, added ordinary regression
coverage and rebuilt the release. This is not a claim that every possible market
condition has been exhausted. Historical acceptance is distinguished from this
release's tests and from live conditions that remain unobserved.

The documentation sweep inventoried **69 first-party Markdown files / 15,713
lines**, including README, current contracts, all dated reports, archives and
validation-harness documentation. It checked local links, searched requirements,
open findings and acceptance claims, then traced current execution, identity,
market-data, recovery and scanner contracts to implementation and tests. The
appendix records every document in that baseline. Manual depth concentrated on
current contracts and risk-bearing paths; inventory/search coverage is not an
independent proof of every line, nor a new replay of historical observations.
Third-party vendor/node_modules documentation is outside that document count.
Pinned dependency contracts, signing goldens and the installed chart typings
were checked where used. Final source inventory: **309 production modules / 87,773
lines**, **284 test/fixture modules**; the heuristic frontend import cycle remains
37 modules. The cleanup removed 24 production lines. No signing wire schema, scanner score weights or exchange account
settings were changed. No funded transaction was submitted.

## Repaired cases

| ID | Defect and resulting behavior | Regression evidence |
|---|---|---|
| E01 | Opposite-side tickets could bypass entry risk even when large enough to reverse a position. Only a bounded reduction is exempt and is sent reduce-only; excess reversal notional goes through entry checks. | `risk-engine.test.js` reversal, execution-price sizing, cap and reduction cases |
| E02 | Buying-power caps could bypass Fade restrictions; zero availability could fall back to equity; five-position limits could reject increases on an existing market. Checks now precede caps, use available collateral, reject zero rounded caps, and distinguish existing markets. Explicitly stale account-risk snapshots block entries while bounded reductions remain possible. | `risk-engine.test.js` |
| E03 | TWAP bypassed the ticket risk check and accepted empty outer-ok envelopes. It now shares ticket risk, validates size/duration, reads the real nested backend response, requires a positive safe-integer running id, and recognizes nested exchange errors. | `trading-service-twap.test.js`, exchange error test, service validation |
| E04 | Scale risk was not rechecked when sending a preview; pending responses could attach a preview to another selection. Send checks aggregate risk, preview/selection identity and values; in-flight sends are guarded and preview generations reject old responses. | `trading-service-scale.test.js`, risk engine tests |
| E05 | Jev could report safety from a cached mark after the book fetch failed. Assessment requires a recent ordered two-sided finite snapshot, matching market when supplied, and usable depth. Failed/missing/stale/crossed data returns unavailable. | `edge_audit_test.go` failed-book, cached-mark, timestamp and numeric cases |
| E06 | The `depth50Bps` result counted distant top-ten liquidity; malformed typed answers could imply safety. Depth now counts only top-ten levels within 50 bps of mid. Invalid answers use measured-book heuristic fallback. | Thin-touch/remote-depth and TCP-free typed-decision regressions |
| E07 | Updating one coin renewed every cached execution price; bare symbols and mainnet mids could leak across venues/networks. Cache timestamps are per canonical coin, nonfinite mids are rejected, and testnet fetches cannot use or overwrite the mainnet stream cache. REST builder reads use the requested DEX and canonical key. | `hyperliquid_market_cache_test.go` per-coin TTL, venue and network cases |
| E08 | Mixed-asset builder ladders compared all prices against the first asset's midpoint. Every market now receives its own bounds check. | Mixed GOLD/TSLA ladder regression |
| E09 | An empty cancellation object could clear order/TWAP ownership. Only explicit exchange `success` confirms cancellation; unknown/extra statuses retain ownership. | `hyperliquid_cancel_status_test.go`, TWAP ownership test |
| E10 | Bulk submissions skipped per-order validation and could inherit per-item network flags. The whole batch is validated before dispatch and top-level owner/network flags are applied to every order; invalid requests return a nonnil canonical error. | Bulk validation/network regression |
| E11 | Missing/malformed acceptance could look like a definite rejection and permit a fresh retry. Unknown results remain ambiguous; error-plus-id contradictions, unsafe/fractional ids and excess status counts cannot be accepted or assigned to an order. | Canonical result and extra-status regressions; existing retry/reconciliation tests |
| E12 | Filled IOC/limit responses could be fabricated as resting orders, and a market's USD request could appear as coin quantity. Completed fills are not inserted into open-order caches/locks; accepted resting orders retain reduce-only. | Backend completed-order regression, frontend confirmation/lock test |
| E13 | Native Hyperliquid ask code `A` was interpreted as buy for replay/hedge and displayed as unknown. A shared side parser handles native/legacy sides and known directions; unknown or incomplete fills cannot deploy a guessed plan. PnL is no longer used as coin quantity, and another selected market cannot provide a missing fill price. | `fill-actions.test.js`, account fill-model regression |
| E14 | Nonfinite OI/volume/environment thresholds could qualify invalid markets. Liquidity qualification rejects missing/negative/nonfinite values and overflowing OI notional. | Liquidity/env regressions |
| E15 | Bybit instruments with no status were eligible. Subscription discovery now requires explicit `Trading`; pending/settled/unknown states are excluded. | Pagination/eligibility regression |
| E16 | Mispricing candidates renewed cached mark observation time on each service call. `_sourceAsOfMs` is preserved, and malformed/future source stamps are excluded. | Source-age regression |
| E17 | Duplicate mispricing polling and late responses could roll data backward or commit after stop. Polling start is idempotent; generation/sequence guards reject superseded responses. | New `mispricing-service.test.js` |
| E18 | A 100% long stop or short take-profit produced a zero trigger after the entry was accepted. Invalid resulting bracket percentages are rejected before dispatch. | Protection-price regression; ticket validation |
| E19 | Unknown acceptance was journalled as accepted and market submissions as limits. Canonical acceptance determines journal status/error, and the request determines market/limit type. API docs now match real record and summary shapes. | Journal truthfulness regression |
| E20 | A late ticket/scale/TWAP acknowledgment could populate a replacement account's optimistic state. Submission owner guards keep those results attached to the original account; scale previews also retain ticket-type/generation ownership. A prior-account execution is reported for reconciliation without inserting it into the current account. | Deferred ticket/TWAP acceptance and account/type-switch scale regressions |
| E21 | Fresh security scans found October 8 advisories in Go 1.26.8 and `x/net` 0.57.0. The required toolchain is now Go 1.26.9; `x/net` is 0.60.0 with its required transitive pins. | Full Go race suite, fresh source/binary scans, exact vendor regeneration and 33 matching official SDK signing cases |

## Documentation corrections

The roadmap/API/strategy docs now describe Jev's audit as **advisory**. The
ordinary order, bulk, TWAP and bot paths do not enforce its permission verdict.
Portfolio-wide server risk controls remain a design decision in the roadmap;
this audit does not silently introduce a new account policy.

The journal is a bounded operational JSONL/ring diagnostic. The unsupported
SEC/MiFID compliance, immutable complete-fill-ledger and pagination claims were
removed. Its actual schema, endpoints, 500-record request maximum, accepted
submission notional and lack of live fill-slippage collection are documented.
Six Jev guide links to obsolete local checkout directories were made relative.
Unsupported 100% fallback uptime, zero-latency and predictive-calibration wording
was corrected; historical strategy simulations are labelled as simulations.
The TWAP envelope/acknowledgment and mispricing source-age contracts now match
implementation. Dated release reports remain historical evidence.

## External contract checks

The exchange acknowledgment and numeric rules were checked against
[Hyperliquid exchange API](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/exchange-endpoint),
[batch error responses](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/error-responses),
[tick/lot precision](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/tick-and-lot-size),
and [info API](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint).
Native sell fills retain ask-side semantics; Bybit liquidation `S` denotes the
liquidated position side and its price is a bankruptcy price, so the existing
normalization/provenance distinction remains necessary. See
[Bybit all-liquidation](https://bybit-exchange.github.io/docs/v5/websocket/public/all-liquidation)
and [instrument discovery](https://bybit-exchange.github.io/docs/v5/market/instrument).
The installed lightweight-charts 5.2.1 typings and the chart skill were used for
chart adapter review; no speculative chart rewrite was required.

Cash-session spot checks matched the maintained 2026 US holidays/early closes
and 2026–2027 Japan holidays against
[Nasdaq](https://www.nasdaqtrader.com/Trader.aspx?id=Calendar) and
[JPX](https://www.jpx.co.jp/english/corporate/about-jpx/calendar/).
These spot checks do not re-certify all product calendars. Existing tests cover
DST, lunch intervals, holiday/early closes, futures maintenance, exact canonical
product eligibility and dates outside coverage. The code conservatively excludes
unsupported product-specific futures holidays rather than guessing.

## Verification and release

| Check | Finished-source result |
|---|---|
| Full frontend `npm --prefix web run test:run` | **183 files / 1,720 tests passed** after cleanup, 279.40 seconds |
| Full Go race suite | **694 top-level tests / 21 packages passed** on Go 1.26.9; includes all 48 previously restricted listener tests, one ordinary opt-in exporter skip |
| Go vet / Staticcheck | Passed |
| Python validation | **166 tests passed** |
| Node recovery/chart/CDP harness self-tests | **12 tests passed** |
| Release | Offline frontend/backend builds passed; backend path scrub and local code signature verified |
| Asset integrity | **604 gzip/Brotli variants** decode exactly across **906 retained release files**; current HTML entry references exist |
| Dependency security | Fresh npm audit: zero vulnerabilities. Final Go source/binary scans: no affected package or symbol findings; only the known unused OpenPGP module warning remains. |
| Dependency/signing integrity | Module archives verified; vendor matches independent regeneration; **33 official SDK signing comparisons match**, zero mismatches |
| Source integrity | Final source/dependency fingerprints unchanged after verification |
| Documentation | **70 current project Markdown files**, zero broken local Markdown links |
| Saved candle data, earlier read-only session check | 935 series / 4,848,399 candles, no structural errors; 67 observed gaps retained as gaps |
| Live release / funded acceptance | **All eight isolated live/harness/integrity gates passed**, exit 0: 8 recovery, 341 chart, 25 scanner and 16 book checks. No funded action performed. |

The initial sandbox blocked TCP listeners in six Go packages and isolated
port-5002 startup. After the permission update, the full Go race suite passed
all 694 tests, then passed again on the security-patched, cleaned source. No
permanent exclusions or relaxed assertions were added. The optional SDK exporter
was also invoked explicitly for the 33-case parity check.

The first permitted live run passed readiness/health, 341 chart checks, 16 book
checks and unchanged artifacts, but failed one recovery book check and four
scanner wallet checks (21/25 passed). The final sample had stale wallet data;
fresh independent frames arrived 6.7 seconds afterward. The recovery harness
now foregrounds its page and requires a book message on the replacement socket,
in addition to rendered rows. Final acceptance uses a six-minute scanner window.
Freshness, coverage and latency assertions are unchanged. No operator session
was restarted.

The second full run passed all eight recovery checks, 341 chart checks, 16 book
checks and artifact integrity. Scanner passed **24/25**: its two verified wallets
had unchanged positions, so no qualifying transition existed and the feed was
correctly empty. The previous harness incorrectly required a nonempty feed in
every real market period. It now compares rendered IDs/order to eligible source
events (bounded at 50), requires the honest empty-state text for zero events,
and reports positive transition observation separately as `observed` or
`not-observed`. Existing wallet normalization/rendering tests passed **15/15**.
This fixes acceptance of a valid quiet period without claiming an unobserved
live transition or relaxing freshness, coverage or latency policy.

The final complete run passed **all eight gates** with unchanged release/harness
hashes: harness self-tests, readiness, health, recovery, chart, scanner, book
and artifact integrity. Scanner ended at **23/23 hydration targets ready**.
BTC wallet comparison was ready with **2/2 verified wallets**; two independent
wallet frames updated the view while **17 public trade messages** were withheld.
Eligible transition IDs and rendered rows were both empty, with the correct
"No observed ≥$50K wallet transitions in the last 10m" message. Positive live
transition delivery was **not observed** in this run; its normalization/rendering
fixtures pass, and the live check requires exact source IDs/order when events
exist. Book receive-to-DOM p95 was **15.9 ms BTC / 16.2 ms NEAR**, below 50 ms.
The runner stopped its own server/browser resources and removed its runtime.

Activation uses the normal launcher restart and browser refresh. Final entry:
`main-CDYQE5AY.js`; stylesheet: `styles-KPX2BGUN.css`. Older immutable release
graphs remain available for already-open pages. The backend was rebuilt with
Go 1.26.9, paths scrubbed using the normal release recipe, and locally signed.
Accepted backend SHA-256:
`1e068eade9fe36f6a53cd45f66a0ce30c1c07f509a26a6a67c59d854e244f6c3`.

## Cleanup

Removed the uncalled chart-candle leverage helper and its import, plus two Jev
book-metric wrappers used only by tests. Those tests now call the maintained
extended parser directly, preserving their assertions and the 694-test total.
Production source decreased by **24 lines**; no maintained test source file was
removed. All **284 test/fixture modules** remain. Parsed frontend candidate
analysis reports no unused import bindings or uncalled local function
declarations; Go reachability with test roots reports no unreachable functions.
These analyses are review aids, not proofs of every dynamic branch.

The worker entry and UI action manifest remain because build and diagnostic/test
consumers use them. Standalone signing goldens, reference harnesses, live checks
and regression suites retain real consumers. No redundant maintained test file
was identified. The temporary listener-skip helper and its generated name list
were removed after the complete race suite passed.

Disposable Go/Staticcheck/Vitest caches and Finder metadata were removed:
**2,747.27 MiB of file contents / 27,687 files**, approximately **2.98 GB** of
allocated disk space. Cleanup preservation verified **6,937 baseline files**:
**6,860 unchanged**, **77 intentional source/config/security/release changes**,
zero missing or unexpected changes. All prior immutable assets remain. Active
production persistence and the operator process were untouched. Application npm
dependencies remain; Go dependency changes are solely the verified security
update. Raw audit/test reports and the empty `performance-results` directory were
removed after recording results here. They are no longer available; future runs
recreate reports. A pre-edit source rollback ZIP remains outside the project.

## Folder-size follow-up

The follow-up measured the project at **259.6 MiB on disk** before cleanup.
The earlier approximately 2.98 GB removal mostly concerned temporary testing
caches outside this project; it was not a 2.98 GB reduction of this folder.

Removed **518 older JavaScript/CSS gzip and Brotli copies**, reclaiming
**5.31 MiB of file contents / 6.92 MiB on disk**, plus regenerated Finder metadata
and the targeted test's Vitest cache. All **388 retained release files** have
the same SHA-256 as before cleanup; all **86 remaining compression variants**
decode exactly to their originals. The current entry and stylesheet hashes are
unchanged. All old uncompressed assets remain available for open-page lazy loads;
the static handler serves those originals when no compression copy exists.

`web/build-output.mjs` now retains compression copies only for the published
build, preventing older compression copies from accumulating on each rebuild.
The existing four publication tests passed, including expanded coverage for
old JS/CSS cleanup, retained old originals, shared current compression, unrelated
gzip files and failed-build preservation. The actual frontend rebuild passed.
Application modules and backend source were unchanged; full unit/live results
above describe the preceding accepted application release.

The project now occupies approximately **252.6 MiB on disk**:

| Directory | Allocated size | Retention reason |
|---|---:|---|
| `data/` | 96.5 MiB | Active candle history and production settings/state |
| `web/node_modules/` | 83.1 MiB | Installed offline build/test dependencies |
| `vendor/` | 51.5 MiB | Vendored offline Go dependencies |
| `web/dist/` | 11.7 MiB | Current compressed build and retained raw release graphs |
| Source, tests, docs and other files | About 9.9 MiB | Maintained project contents |

The candle snapshot itself is **86.74 MiB of file contents**, not disposable test
data. The server executable was already absent when this follow-up began, so
the folder measurement excludes it; the normal launcher rebuild adds its size.
Further reduction would mean a deployment-only package without development
dependencies, fewer retained release graphs after open pages are refreshed, or
an explicit shorter market-history policy. Raw release graphs can still grow
with distinct builds; only their historical compression copies are automatically
pruned. Saved history already has lookback pruning and seven-day idle eviction.

## Remaining cases to investigate

| Priority | Case | Concrete next acceptance / decision |
|---|---|---|
| High | Funded lifecycle: partial fills, rejected/unknown acceptance, restart during protection attach, trigger execution and stop/flatten under failure | Run the existing funded checklist with minimal operator-selected size; verify position and order ids against read-only exchange state. Unit fixtures cannot demonstrate an actual trigger fill. |
| High | Server-enforced portfolio risk vs advisory/client checks | Specify owner-scoped limits, allowed reductions, stale-risk policy and coverage for direct routes/bots before adding a mandatory gate. Exchange constraints remain final; current frontend checks are not universal server policy. |
| Medium | Real sleep/wake, quiet-market hourly/weekly/monthly rollover, overnight feed outage and restart | Observe a bounded isolated soak crossing real boundaries and OS sleep, with fresh source proof, no candle rollback/orphan refs and memory trend. Injected clocks/reconnect tests are useful but are not that observation. |
| Medium | Calendar coverage expiry and emergency/product-specific hours | SSE coverage ends with 2026; other registered tables currently cover 2026–2027. Verify and add official subsequent calendars before those dates, retaining conservative exclusion of unsupported schedules. Ad hoc halts need an explicit source/policy. |
| Medium | Scanner prediction and wallet representativeness | Prospective source-complete cohorts, costs and held-out outcomes are needed before adding wallet weights or describing intensity as success probability. Native/xyz discovery fairness, pins and bounded fixed-horizon wallet history are separate roadmap features. |
| Medium | Positive wallet transition delivery on this release | The final live run correctly validated zero qualifying events. Observe a naturally occurring qualifying transition and require exact eligible source IDs/order in the feed; positive fixtures are not that live observation. |
| Medium | Retained memory and opt-in research responsiveness | Measure long-session candle retention, eviction and projection main-thread stalls on realistic workloads. The 37-module cycle is a coupling risk; change it only around a concrete fault/hotspot. |
| Low | Journal execution analytics | Add actual fill-phase observation, setup attribution and durable export requirements before using diagnostics as executed-volume/slippage accounting. |

## Documentation inventory appendix

Baseline hashes below precede this repair; links lead to current files. Dated
records/proposals inform the requirement sweep and retain their original dates.

| Document | Baseline lines | SHA-256 prefix |
|---|---:|---|
| [README.md](../README.md) | 120 | `95fa2868dc6e` |
| [docs/API.md](API.md) | 939 | `937f2c5de29e` |
| [docs/ARCHITECTURE.md](ARCHITECTURE.md) | 707 | `024234240fa5` |
| [docs/ARCHITECTURE_AUDIT_2026-09-28.md](ARCHITECTURE_AUDIT_2026-09-28.md) | 254 | `299fca33c1ef` |
| [docs/ARCHITECTURE_AUDIT_2026-10-03.md](ARCHITECTURE_AUDIT_2026-10-03.md) | 204 | `f6a121494a78` |
| [docs/ARCHITECTURE_REPAIR_PLAN_2026-09-28.md](ARCHITECTURE_REPAIR_PLAN_2026-09-28.md) | 92 | `f0b6eae6aeaa` |
| [docs/ARCHITECTURE_REPAIR_VALIDATION_2026-09-28.md](ARCHITECTURE_REPAIR_VALIDATION_2026-09-28.md) | 76 | `2299cb6a0d41` |
| [docs/CANDLE_WARMUP_RATIONALE.md](CANDLE_WARMUP_RATIONALE.md) | 252 | `af6fb09f2850` |
| [docs/CHART.md](CHART.md) | 473 | `a7e6f0831147` |
| [docs/COMPRESSION_CLEANUP_2026-10-08.md](COMPRESSION_CLEANUP_2026-10-08.md) | 136 | `1ceca9e2fb23` |
| [docs/CURRENT_RELEASE_VERIFICATION_2026-10-04.md](CURRENT_RELEASE_VERIFICATION_2026-10-04.md) | 184 | `bf4a22c7ad8e` |
| [docs/DASHBOARD_DIAGNOSTIC_2026-10-07.md](DASHBOARD_DIAGNOSTIC_2026-10-07.md) | 160 | `01cdafcd9ed2` |
| [docs/DASHBOARD_REPAIR_2026-10-07.md](DASHBOARD_REPAIR_2026-10-07.md) | 97 | `127407e92bb0` |
| [docs/DEEP_CLEAN_AUDIT_2026-10-03.md](DEEP_CLEAN_AUDIT_2026-10-03.md) | 102 | `bd2cdb2d7c36` |
| [docs/DEPENDENCIES.md](DEPENDENCIES.md) | 176 | `7a0cd062e754` |
| [docs/EDGE_CASE_AUDIT_2026-10-05.md](EDGE_CASE_AUDIT_2026-10-05.md) | 152 | `51d9194c59e8` |
| [docs/FINAL_UPDATE_2026-10-03.md](FINAL_UPDATE_2026-10-03.md) | 100 | `54e1313faf19` |
| [docs/FINAL_VERIFICATION_2026-10-03.md](FINAL_VERIFICATION_2026-10-03.md) | 92 | `465f5c751149` |
| [docs/JEV_ENGINEERING_GUIDE.md](JEV_ENGINEERING_GUIDE.md) | 175 | `da9953225f24` |
| [docs/LIVE_VALIDATION_RUNBOOK.md](LIVE_VALIDATION_RUNBOOK.md) | 391 | `0088a23aa736` |
| [docs/NEWS_FEED_EDGE_CASE_REPAIR_2026-10-08.md](NEWS_FEED_EDGE_CASE_REPAIR_2026-10-08.md) | 94 | `6f34681c6c47` |
| [docs/PERFORMANCE_FOLLOWUP_2026-10-04.md](PERFORMANCE_FOLLOWUP_2026-10-04.md) | 94 | `1c547baeb6e4` |
| [docs/PRICE_PROJECTION_METHOD.md](PRICE_PROJECTION_METHOD.md) | 412 | `369436586b3f` |
| [docs/PRICE_PROJECTION_VALIDATION.md](PRICE_PROJECTION_VALIDATION.md) | 58 | `17f97671fb8c` |
| [docs/PROJECT_STATUS.md](PROJECT_STATUS.md) | 212 | `847f07f40859` |
| [docs/PROJECT_STATUS_HISTORY.md](PROJECT_STATUS_HISTORY.md) | 622 | `9325bad524e7` |
| [docs/README.md](README.md) | 100 | `43bec5cc5a0e` |
| [docs/REALTIME_ORDERBOOK_VERIFICATION_2026-10-04.md](REALTIME_ORDERBOOK_VERIFICATION_2026-10-04.md) | 89 | `bd88b8fb2c8d` |
| [docs/RECOVERY_REPAIR_2026-10-05.md](RECOVERY_REPAIR_2026-10-05.md) | 215 | `d04aef81d2f8` |
| [docs/ROADMAP.md](ROADMAP.md) | 79 | `6b6267b186c2` |
| [docs/SAVED_DATA_CLEANUP_2026-10-04.md](SAVED_DATA_CLEANUP_2026-10-04.md) | 62 | `fd3c95f1e7ec` |
| [docs/SCANNER_ACCURACY_REPAIR_2026-10-08.md](SCANNER_ACCURACY_REPAIR_2026-10-08.md) | 105 | `a0451260cbba` |
| [docs/SCANNER_AUDIT_2026-09-27.md](SCANNER_AUDIT_2026-09-27.md) | 49 | `c2ff324968f1` |
| [docs/SCANNER_CAPTURE_FIX_2026-09-29.md](SCANNER_CAPTURE_FIX_2026-09-29.md) | 43 | `e76c8eb98a58` |
| [docs/SCANNER_FOLLOWUP_2026-09-28.md](SCANNER_FOLLOWUP_2026-09-28.md) | 79 | `4107a1f13260` |
| [docs/SCANNER_IMPLEMENTATION_STATUS.md](SCANNER_IMPLEMENTATION_STATUS.md) | 578 | `6eed95bac539` |
| [docs/SCANNER_LIVE_REVIEW_2026-09-27.md](SCANNER_LIVE_REVIEW_2026-09-27.md) | 96 | `edd452827fa4` |
| [docs/SCANNER_RANKING_OPTIMIZATION_2026-10-08.md](SCANNER_RANKING_OPTIMIZATION_2026-10-08.md) | 157 | `f64b28cad017` |
| [docs/SCANNER_REPAIR_PLAN_2026-09-28.md](SCANNER_REPAIR_PLAN_2026-09-28.md) | 136 | `b66e2e0dd72e` |
| [docs/SCANNER_REPAIR_VALIDATION_2026-09-28.md](SCANNER_REPAIR_VALIDATION_2026-09-28.md) | 51 | `9162725f3c6c` |
| [docs/SCANNER_SIMULATION_VALIDATION_2026-10-08.md](SCANNER_SIMULATION_VALIDATION_2026-10-08.md) | 176 | `ae6787c1bbee` |
| [docs/SMOKE_COMPLETION_2026-10-05.md](SMOKE_COMPLETION_2026-10-05.md) | 120 | `eddf53143984` |
| [docs/STRATEGIES.md](STRATEGIES.md) | 187 | `86c839c4524e` |
| [docs/STRICT_UI_SMOKE_REPAIR_2026-10-04.md](STRICT_UI_SMOKE_REPAIR_2026-10-04.md) | 67 | `bd9c988d6dca` |
| [docs/TRADING_VALIDATION_2026-10-03.md](TRADING_VALIDATION_2026-10-03.md) | 143 | `71b96f8a6790` |
| [docs/UI_SMOKE_INVESTIGATION_2026-10-04.md](UI_SMOKE_INVESTIGATION_2026-10-04.md) | 127 | `93189bc02e33` |
| [docs/WEEK_PATH_PROJECTION_METHOD.md](WEEK_PATH_PROJECTION_METHOD.md) | 128 | `e601a3ba192b` |
| [docs/WEEK_PATH_PROJECTION_VALIDATION.md](WEEK_PATH_PROJECTION_VALIDATION.md) | 36 | `ec0a64df42bf` |
| [docs/WHALE_POSITION_AUDIT_2026-10-08.md](WHALE_POSITION_AUDIT_2026-10-08.md) | 186 | `c1e42a4c690f` |
| [docs/WHALE_POSITION_TRACKING_2026-10-08.md](WHALE_POSITION_TRACKING_2026-10-08.md) | 146 | `f5ca7f996812` |
| [docs/WHALE_TRACKER_EXPANSION_2026-10-09.md](WHALE_TRACKER_EXPANSION_2026-10-09.md) | 76 | `1b715b56019b` |
| [docs/WHALE_TRACKER_EXPANSION_REVIEW_2026-10-09.md](WHALE_TRACKER_EXPANSION_REVIEW_2026-10-09.md) | 281 | `eb578cf75786` |
| [docs/archive/ARCHITECTURE_HARDENING_IMPLEMENTATION.md](archive/ARCHITECTURE_HARDENING_IMPLEMENTATION.md) | 136 | `8de0e49dde8c` |
| [docs/archive/ARCHITECTURE_IMPROVEMENT_PLAN.md](archive/ARCHITECTURE_IMPROVEMENT_PLAN.md) | 63 | `de72e364a700` |
| [docs/archive/CHART_LOADING_AND_RVWAP_ISSUES.md](archive/CHART_LOADING_AND_RVWAP_ISSUES.md) | 177 | `22b8191b877b` |
| [docs/archive/CODEBASE_REFACTOR_LOG.md](archive/CODEBASE_REFACTOR_LOG.md) | 1339 | `fe324cb5d194` |
| [docs/archive/LIGHTWEIGHT_CHARTS_V5_REVIEW.md](archive/LIGHTWEIGHT_CHARTS_V5_REVIEW.md) | 58 | `a443b919c0fc` |
| [docs/archive/LIVE_VALIDATION_HISTORY.md](archive/LIVE_VALIDATION_HISTORY.md) | 940 | `33a433682b7f` |
| [docs/archive/PROJECT_STATUS_HISTORY.md](archive/PROJECT_STATUS_HISTORY.md) | 1113 | `d4d7035d9437` |
| [docs/archive/PROJECT_STATUS_SNAPSHOT_2026-10-03.md](archive/PROJECT_STATUS_SNAPSHOT_2026-10-03.md) | 1028 | `3681b70154cb` |
| [docs/archive/README.md](archive/README.md) | 18 | `ddabdd041def` |
| [docs/archive/WIRING_AUDIT_2026-07-20.md](archive/WIRING_AUDIT_2026-07-20.md) | 99 | `4c6b0c9623fd` |
| [scripts/architecture_audit/README.md](../scripts/architecture_audit/README.md) | 30 | `61a463657c8e` |
| [scripts/cvd_validation/README.md](../scripts/cvd_validation/README.md) | 130 | `d437e7e6cd2f` |
| [scripts/jev_validation/README.md](../scripts/jev_validation/README.md) | 126 | `371e7d1787d1` |
| [scripts/liquidation_validation/README.md](../scripts/liquidation_validation/README.md) | 131 | `728834ac99ed` |
| [scripts/scanner_validation/BACKTEST_REPORT.md](../scripts/scanner_validation/BACKTEST_REPORT.md) | 74 | `640a8d057d81` |
| [scripts/scanner_validation/README.md](../scripts/scanner_validation/README.md) | 306 | `50095b39b6d2` |
| [scripts/trading_validation/README.md](../scripts/trading_validation/README.md) | 59 | `18a04c5c5444` |
