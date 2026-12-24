# PEZ$ Docs

Current operator/development contracts and dated verification records. Older
retired execution records live in [archive/](archive/README.md).

## Start here

| File | Use |
|------|-----|
| [RESEARCH_LAB.md](RESEARCH_LAB.md) | Research Lab workspace: read-only research dashboard, `/api/research/*` API, Python publisher contract, env vars and deployment |
| [PROJECT_STATUS.md](PROJECT_STATUS.md) | Current release status, November 1 swing horizon hardening, Schmitt-trigger hysteresis, atomic telemetry sync, adaptive EMA score smoothing, and 244 unit / 62 Python test pass |
| [SCANNER_IMPLEMENTATION_STATUS.md](SCANNER_IMPLEMENTATION_STATUS.md) | Scanner implementation status, multi-horizon VWAP anchors, urgent regime shift bypass, DCA vs Confirm gradient, and parity status |
| [SCANNER_CORRECTNESS_AUDIT_2026-11-01.md](SCANNER_CORRECTNESS_AUDIT_2026-11-01.md) | Scanner deep correctness audit, stop-loss and DCA invariant bounding, 100x squeeze funding fix, reversal candle confirmation, whale flow telemetry calibration, 16-screenshot live verification on port 5001, and 238 unit test pass |
| [SCANNER_CORRECTNESS_AUDIT_2026-10-31.md](SCANNER_CORRECTNESS_AUDIT_2026-10-31.md) | Systematic parity, intra-week trading horizon (2-7d), rolling 365d/YTD anchors, 7D resist/30D support symmetry, and 229 unit test pass |
| [PORT_5001_VERIFICATION_2026-10-29.md](PORT_5001_VERIFICATION_2026-10-29.md) | Production server live verification on port 5001: 8h+ uptime, 2,642 cached prices, zero 429s, memory candle reads in 5–16ms, 14/14 exchange parity smoke tests passed, and full 1,972 Vitest suite pass |
| [CANDLE_HISTORY_AUDIT_2026-10-28.md](CANDLE_HISTORY_AUDIT_2026-10-28.md) | Candle history completeness and loading speed audit, semaphore bypass for visible charts, floored token budget debt, active chart full history loading, test suite passes and compact release |
| [PORT_5001_VERIFICATION_2026-10-28.md](PORT_5001_VERIFICATION_2026-10-28.md) | Production server live verification on port 5001: 1.49ms memory candle reads, slotWaitMs: 0, budgetWaitMs: 130ms, zero 429s, 9m16s warm pass, and 1.2s auto-reconnects |
| [ARCHITECTURE_WIRING_AUDIT_2026-10-28.md](ARCHITECTURE_WIRING_AUDIT_2026-10-28.md) | Architecture and wiring audit, route/auth policy parity, CSP/handler hardening, dynamic-import and wallet-revision fixes, full live smoke pass and compact release |
| [RUNNING_RELEASE_FOLLOWUP_2026-10-27.md](RUNNING_RELEASE_FOLLOWUP_2026-10-27.md) | Activated operator release, sampled candle parity/latency, warmup interpretation and bounded candle snapshot retention |
| [FINAL_CLEANUP_2026-10-27.md](FINAL_CLEANUP_2026-10-27.md) | Final launcher/build consolidation, zero static import cycles, reset-control repair, full tests, isolated live acceptance and compact release |
| [CODEBASE_CLEANUP_2026-10-27.md](CODEBASE_CLEANUP_2026-10-27.md) | Broader backend/frontend/tool/CSS consolidation, exact equivalence checks, rebuilt release and remaining structural/platform opportunities |
| [SIMPLIFICATION_2026-10-27.md](SIMPLIFICATION_2026-10-27.md) | Shared chart calculations/timestamps and projection-validation helpers, exact parity checks, smaller frontend and live-test limitation |
| [FUTURE_WORK_2026-10-27.md](FUTURE_WORK_2026-10-27.md) | Prioritized investigations, maintenance and feature decisions with concrete acceptance checks and evidence links |
| [PORT_5001_FOLLOWUP_2026-10-27.md](PORT_5001_FOLLOWUP_2026-10-27.md) | Targeted CRCL/ZRO verification renewal, ten-minute BTC collection observation and focused repeated regressions |
| [PORT_5001_VERIFICATION_2026-10-27.md](PORT_5001_VERIFICATION_2026-10-27.md) | Running-release activation, live history/chart/scanner checks, targeted races and remaining freshness/collection limits |
| [CANDLE_REFRESH_REPAIR_2026-10-26.md](CANDLE_REFRESH_REPAIR_2026-10-26.md) | Closed-read demand ownership, queued proof reuse, accumulated repair ranges and rebuilt-release validation |
| [CANDLE_REFRESH_AUDIT_2026-10-26.md](CANDLE_REFRESH_AUDIT_2026-10-26.md) | Closed-read over-renewal, already-satisfied queued work and lost earlier coalesced ranges; baseline reproductions and candidate evidence; implemented in the linked repair |
| [CHART_SIMPLIFICATION_2026-10-26.md](CHART_SIMPLIFICATION_2026-10-26.md) | Timestamp-anchored viewport policy, explicit fetch plans/proof, regression and rebuilt-release validation |
| [RECENT_EDITS_REVIEW_2026-10-26.md](RECENT_EDITS_REVIEW_2026-10-26.md) | Original port-5001 review, interior-insertion viewport reproduction and cleanup rationale |
| [DOM_RESET_SCHEDULE_2026-10-25.md](DOM_RESET_SCHEDULE_2026-10-25.md) | Universal UTC DOM profile/whale reset option, weekly default, durable settings and verification |
| [COMPACT_CLEANUP_2026-10-25.md](COMPACT_CLEANUP_2026-10-25.md) | Stopped ports, unused-helper removal, cache/bundle cleanup and clean archive policy |
| [CHART_RUNTIME_REVIEW_2026-10-25.md](CHART_RUNTIME_REVIEW_2026-10-25.md) | Port-5001 history/browser review, recovery-snapshot viewport repair and rebuilt frontend verification |
| [CHART_DELAY_REPAIR_2026-10-24.md](CHART_DELAY_REPAIR_2026-10-24.md) | Delay repairs, release acceptance, and the 53-minute port-5001 follow-up with fresh 126–130ms candle responses |
| [CHART_DELAY_AUDIT_2026-10-24.md](CHART_DELAY_AUDIT_2026-10-24.md) | Five reproduced delay cases across repair priority, queued proof targets, retries, resident-history refetches, and watchlist cadence |
| [OVERNIGHT_RUNTIME_REVIEW_2026-10-24.md](OVERNIGHT_RUNTIME_REVIEW_2026-10-24.md) | Activated release, sleep/wake reconnects, live candle parity, and post-wake preparation delays |
| [CHART_EDGE_REPAIR_2026-10-23.md](CHART_EDGE_REPAIR_2026-10-23.md) | Historical continuity proof, visible CVD source recovery, bounded HTTP backlog, regressions and live acceptance |
| [CHART_RUNNING_REVIEW_2026-10-23.md](CHART_RUNNING_REVIEW_2026-10-23.md) | Port-5001 runtime observations and the historical verification/CVD recovery findings |
| [CHART_WATCHLIST_FOLLOWUP_2026-10-23.md](CHART_WATCHLIST_FOLLOWUP_2026-10-23.md) | HYPE stale history diagnosis, budgeted watchlist tail refresh, sparse-market cache reuse, transient-load retries, rebuild and validation |
| [CHART_STABILITY_REVIEW_2026-10-15.md](CHART_STABILITY_REVIEW_2026-10-15.md) | Exact VWAP rendering, resize aggregation/lifecycle repairs, five-DPR canvas regressions and rebuilt-release live smoke |
| [STARTUP_DEFAULTS_CLEANUP_2026-10-15.md](STARTUP_DEFAULTS_CLEANUP_2026-10-15.md) | Whale markers off, Movers expanded, sidebar layout verification and removal of obsolete builds and disposable caches |
| [RUNTIME_REVIEW_2026-10-15.md](RUNTIME_REVIEW_2026-10-15.md) | Fresh complete regression/build/data checks, port 5001 health and metrics, live feeds and profile restart verification |
| [PROJECT_STATUS.md](PROJECT_STATUS.md) | Current release status, historical continuity/CVD repairs, scanner work, and validation |
| [SCANNER_SCREENSHOT_REVIEW_2026-10-13.md](SCANNER_SCREENSHOT_REVIEW_2026-10-13.md) | BTC/HYPE operator screenshots, reproduced scores, wallet coverage/concentration and final cleanup |
| [SCANNER_REPAIR_2026-10-13.md](SCANNER_REPAIR_2026-10-13.md) | Current scanner repairs, full verification, rebuilt-release live acceptance and cleanup |
| [SCANNER_REPAIR_EVIDENCE_2026-10-13.json](SCANNER_REPAIR_EVIDENCE_2026-10-13.json) | Fresh test/build/live results, source and release hashes |
| [SCANNER_DEEP_AUDIT_2026-10-13.md](SCANNER_DEEP_AUDIT_2026-10-13.md) | Historical implementation/logic audit baseline, reproduced findings, scoring interpretation and repository-wide Bybit liquidation-only boundary |
| [SCANNER_DEEP_AUDIT_EVIDENCE_2026-10-13.json](SCANNER_DEEP_AUDIT_EVIDENCE_2026-10-13.json) | Tests, exact reproduction witnesses and isolated probe sources |
| [SCANNER_DEEP_AUDIT_BACKTEST_2026-10-13.md](SCANNER_DEEP_AUDIT_BACKTEST_2026-10-13.md) | Fresh seven-market saved-history diagnostic with actual dates and explicit reduced-model limits |
| [NEWS_FETCHING_REPAIR_2026-10-13.md](NEWS_FETCHING_REPAIR_2026-10-13.md) | Publisher freshness, RSS/Atom validation, sleep-aware deadlines and healthy operator-session follow-up |
| [NEWS_FETCHING_EVIDENCE_2026-10-13.json](NEWS_FETCHING_EVIDENCE_2026-10-13.json) | News regression/race/build/live evidence and operator-session summary |
| [COMPACT_CLEANUP_2026-10-13.md](COMPACT_CLEANUP_2026-10-13.md) | Source/cache cleanup, smaller signed release and repeatable archive preparation |
| [RUNTIME_VERIFICATION_2026-10-13.md](RUNTIME_VERIFICATION_2026-10-13.md) | Correctness, exact scanner parity, live timing and profile restart checks |
| [WIRING_EFFICIENCY_FOLLOWUP_2026-10-12.md](WIRING_EFFICIENCY_FOLLOWUP_2026-10-12.md) | Incremental scanner aggregates, redundant-work removal, further paired speedup, final release checks and cleanup |
| [WIRING_EFFICIENCY_FOLLOWUP_EVIDENCE_2026-10-12.json](WIRING_EFFICIENCY_FOLLOWUP_EVIDENCE_2026-10-12.json) | Follow-up paired samples, exact parity replay, source/release hashes and live observations |
| [WIRING_EFFICIENCY_AUDIT_2026-10-12.md](WIRING_EFFICIENCY_AUDIT_2026-10-12.md) | Shared hot-path optimizations, paired computation measurements, final tests/live verification and remaining performance limits |
| [WIRING_EFFICIENCY_EVIDENCE_2026-10-12.json](WIRING_EFFICIENCY_EVIDENCE_2026-10-12.json) | Paired benchmark samples, source/release fingerprints, exact-release live results and intermediate observations |
| [FRONTEND_ORIGIN_WIRING_AUDIT_2026-10-12.md](FRONTEND_ORIGIN_WIRING_AUDIT_2026-10-12.md) | All 53 API operations traced to their origins; ownership, unit and lifecycle repairs; completed repairs and validation limits |
| [FRONTEND_ORIGIN_ENDPOINTS_2026-10-12.json](FRONTEND_ORIGIN_ENDPOINTS_2026-10-12.json) | Reproducible route/handler/frontend-reference inventory and source fingerprints |
| [FRONTEND_ORIGIN_WIRING_EVIDENCE_2026-10-12.json](FRONTEND_ORIGIN_WIRING_EVIDENCE_2026-10-12.json) | Final test/build/live validation records and changed-file hashes |
| [DOM_PRICE_PRECISION_2026-10-11.md](DOM_PRICE_PRECISION_2026-10-11.md) | Metadata-derived price ticks, NEAR four-decimal DOM, zero size decimals, decade-boundary rows and all-market precision audit |
| [REVIEW_REPAIR_VERIFICATION_2026-10-11.md](REVIEW_REPAIR_VERIFICATION_2026-10-11.md) | All 11 trading/session/protection/snapshot repairs, 1,760 frontend tests, 729 Go race tests, final signed rebuild and completed live checks |
| [REVIEW_UPDATE_PLAN_2026-10-11.md](REVIEW_UPDATE_PLAN_2026-10-11.md) | Verified original findings and the completed six-group implementation plan |
| [CLEANUP_REBUILD_2026-10-11.md](CLEANUP_REBUILD_2026-10-11.md) | Unused CSS and disposable-cache cleanup, complete frontend checks and signed release rebuild |
| [RVWAP_CONTINUATION_2026-10-10.md](RVWAP_CONTINUATION_2026-10-10.md) | Confirmed-value rays, offscreen labels and autoscale; 1,752 frontend tests and 363 live chart checks pass |
| [DOM_PROFILE_IMPLEMENTATION_2026-10-10.md](DOM_PROFILE_IMPLEMENTATION_2026-10-10.md) | Durable profile, readable taker flashes in the price column, compact DOM without expanded hover details and verification |
| [DOM_PROFILE_PLAN_2026-10-10.md](DOM_PROFILE_PLAN_2026-10-10.md) | Accepted and implemented durable profile ownership, retention, coverage, scaling and acceptance plan |
| [DOM_VISUAL_IMPLEMENTATION_2026-10-10.md](DOM_VISUAL_IMPLEMENTATION_2026-10-10.md) | Visual DOM design, common time windows, regression/live verification and cleanup |
| [EDGE_CASE_REPAIR_2026-10-10.md](EDGE_CASE_REPAIR_2026-10-10.md) | Documentation/contract audit, execution/security repairs, full unit/live verification, cleanup and remaining acceptance cases |
| [WHALE_TRACKER_EXPANSION_2026-10-09.md](WHALE_TRACKER_EXPANSION_2026-10-09.md) | Implemented sampled exposure, breadth, concentration, full wallet inspection and independently delivered transition feed |
| [WHALE_TRACKER_EXPANSION_REVIEW_2026-10-09.md](WHALE_TRACKER_EXPANSION_REVIEW_2026-10-09.md) | Research proposal: wallet exposure, breadth, event timeline, discovery, history and request-budget constraints |
| [SCANNER_ACCURACY_REPAIR_2026-10-08.md](SCANNER_ACCURACY_REPAIR_2026-10-08.md) | Cached source age, monthly support crash/labels, complete indicator-cache invalidation, rebuilt release and completed live verification |
| [NEWS_FEED_EDGE_CASE_REPAIR_2026-10-08.md](NEWS_FEED_EDGE_CASE_REPAIR_2026-10-08.md) | Publisher retry deadlines, accepted cache validators, EIA Latin-1 decoding, final tests/build/smoke and activation |
| [WHALE_POSITION_AUDIT_2026-10-08.md](WHALE_POSITION_AUDIT_2026-10-08.md) | Reproduced/fixed wallet defects, signed net growth, strict metadata guards and audited release verification |
| [WHALE_POSITION_TRACKING_2026-10-08.md](WHALE_POSITION_TRACKING_2026-10-08.md) | Free-provider research, signed wallet size changes, freshness, sample coverage and verification |
| [SCANNER_RANKING_OPTIMIZATION_2026-10-08.md](SCANNER_RANKING_OPTIMIZATION_2026-10-08.md) | Evidence-priority ordering, full tests, live Chrome verification and accuracy limits |
| [SCANNER_SIMULATION_VALIDATION_2026-10-08.md](SCANNER_SIMULATION_VALIDATION_2026-10-08.md) | Expanded scoring simulations, repaired historical evaluation and remaining predictive optimization |
| [COMPRESSION_CLEANUP_2026-10-08.md](COMPRESSION_CLEANUP_2026-10-08.md) | Compression preparation, retained files, removal totals and preserved gap-audit summary |
| [DASHBOARD_REPAIR_2026-10-07.md](DASHBOARD_REPAIR_2026-10-07.md) | Candle compression, scanner accessibility, authoritative history repair, rebuilt acceptance and cleanup |
| [DASHBOARD_DIAGNOSTIC_2026-10-07.md](DASHBOARD_DIAGNOSTIC_2026-10-07.md) | Latest Stable Chrome/CDP diagnostics, full correctness checks and original findings |
| [RECOVERY_REPAIR_2026-10-05.md](RECOVERY_REPAIR_2026-10-05.md) | Six edge-case repairs, new recovery smoke, rebuilt release and current verification limits |
| [EDGE_CASE_AUDIT_2026-10-05.md](EDGE_CASE_AUDIT_2026-10-05.md) | Original reproduced defects before repair |
| [SMOKE_COMPLETION_2026-10-05.md](SMOKE_COMPLETION_2026-10-05.md) | Completed verification, operator acceptance, retired UI stress smoke and cleanup |
| [STRICT_UI_SMOKE_REPAIR_2026-10-04.md](STRICT_UI_SMOKE_REPAIR_2026-10-04.md) | Input task scheduling correction, unchanged strict limits, before/after stress evidence and full acceptance status |
| [UI_SMOKE_INVESTIGATION_2026-10-04.md](UI_SMOKE_INVESTIGATION_2026-10-04.md) | Smoke interception repair, cold-chart recovery versus timing targets, test-fixture correction and fresh verification |
| [CURRENT_RELEASE_VERIFICATION_2026-10-04.md](CURRENT_RELEASE_VERIFICATION_2026-10-04.md) | Cumulative DOM release, fresh test/build checks, approved book smoke, full live verification and build cleanup |
| [PERFORMANCE_FOLLOWUP_2026-10-04.md](PERFORMANCE_FOLLOWUP_2026-10-04.md) | Confirmed final fixes, cache-growth findings and practical performance acceptance |
| [SAVED_DATA_CLEANUP_2026-10-04.md](SAVED_DATA_CLEANUP_2026-10-04.md) | Disposable data removed, preserved candle persistence, verification and cleanup commands |
| [REALTIME_ORDERBOOK_VERIFICATION_2026-10-04.md](REALTIME_ORDERBOOK_VERIFICATION_2026-10-04.md) | Faster orderbook feeds, next-paint UI and 38-market live timings |
| [FINAL_VERIFICATION_2026-10-03.md](FINAL_VERIFICATION_2026-10-03.md) | Rebuilt release, live smoke results, worker/layout repairs and cleanup |
| [DEEP_CLEAN_AUDIT_2026-10-03.md](DEEP_CLEAN_AUDIT_2026-10-03.md) | Confirmed dead-code removals, duplicate-helper consolidation, checks and reversible source patch |
| [FINAL_UPDATE_2026-10-03.md](FINAL_UPDATE_2026-10-03.md) | Final repairs, release verification, account closure and cleanup |
| [TRADING_VALIDATION_2026-10-03.md](TRADING_VALIDATION_2026-10-03.md) | Live read-only Python/account verification, trading software tests and small-balance limits |
| [ARCHITECTURE_AUDIT_2026-10-03.md](ARCHITECTURE_AUDIT_2026-10-03.md) | Latest architecture/dependency review, repaired defects, measured speedup and verification limits |
| [SCANNER_IMPLEMENTATION_STATUS.md](SCANNER_IMPLEMENTATION_STATUS.md) | Current scanner rules, October 1 audit findings, validation and limits |
| [ARCHITECTURE_AUDIT_2026-09-28.md](ARCHITECTURE_AUDIT_2026-09-28.md) | Confirmed correctness risks, documentation review, test evidence and completed 4h20 soak |
| [ARCHITECTURE_REPAIR_VALIDATION_2026-09-28.md](ARCHITECTURE_REPAIR_VALIDATION_2026-09-28.md) | Implemented architecture repairs, release evidence and explicit limits |
| [ARCHITECTURE_REPAIR_PLAN_2026-09-28.md](ARCHITECTURE_REPAIR_PLAN_2026-09-28.md) | Targeted repair sequence and acceptance criteria; see repair validation for current status |
| [SCANNER_REPAIR_VALIDATION_2026-09-28.md](SCANNER_REPAIR_VALIDATION_2026-09-28.md) | Scanner repairs, measured coverage, regression and live validation |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Ownership boundaries and module map |
| [CHART.md](CHART.md) | Lightweight Charts 5.2.1 adapter, NY breakout boxes, switch/overlay lifecycle, RVWAP clip |
| [API.md](API.md) | Runtime paths, endpoints, payload notes |
| [LIVE_VALIDATION_RUNBOOK.md](LIVE_VALIDATION_RUNBOOK.md) | Browser / funded-session checklist |

After that, open the doc that matches the work:

| Area | File |
|------|------|
| Candle warm vs lazy | [CANDLE_WARMUP_RATIONALE.md](CANDLE_WARMUP_RATIONALE.md) |
| Bot runtime & Jev Signals | [STRATEGIES.md](STRATEGIES.md) |
| TypeSafe Jev Engineering Blueprint | [JEV_ENGINEERING_GUIDE.md](JEV_ENGINEERING_GUIDE.md) |
| Institutional Opportunity Scanner | [../scripts/scanner_validation/README.md](../scripts/scanner_validation/README.md) |
| Scanner repair priorities and acceptance criteria | [SCANNER_REPAIR_PLAN_2026-09-28.md](SCANNER_REPAIR_PLAN_2026-09-28.md) |
| Vendored deps / bump procedure | [DEPENDENCIES.md](DEPENDENCIES.md) |
| Feature backlog | [ROADMAP.md](ROADMAP.md) |
| Short dated notes | [PROJECT_STATUS_HISTORY.md](PROJECT_STATUS_HISTORY.md) (older dump in [archive/](archive/README.md)) |

Research overlays (opt-in, not trading truth):

| File | Use |
|------|-----|
| [PRICE_PROJECTION_METHOD.md](PRICE_PROJECTION_METHOD.md) | UTC-month occupancy map — equations, evidence limits |
| [PRICE_PROJECTION_VALIDATION.md](PRICE_PROJECTION_VALIDATION.md) | Archived 5/10/20-day freeze (does **not** transfer to the live map) |
| [WEEK_PATH_PROJECTION_METHOD.md](WEEK_PATH_PROJECTION_METHOD.md) | 2-week path (Mon+14d UTC) model card |
| [WEEK_PATH_PROJECTION_VALIDATION.md](WEEK_PATH_PROJECTION_VALIDATION.md) | Frozen week-path walk-forward (FAIL / unvalidated) |

## How to work in this repo

1. **Rebuild after source changes.** The server serves `web/dist`, not source.
   For frontend changes use `make web-build` (or `cd web && npm run build`);
   for backend changes use `make build`; use `make release` and restart when
   both must be packaged together. See PROJECT_STATUS.
2. **Tests.** Go: `make test` (ephemeral `GOCACHE`). Frontend:
   `cd web && npm run test:run`. Smoke harness: `node --test scripts/lib/recovery-smoke.test.mjs`.
   Isolated live recovery: `bash scripts/live_smoke.sh recovery`; complete suite:
   `bash scripts/live_smoke.sh all`. For current Stable Chrome, full suites,
   feed recovery, performance and memory capture, use
   `bash scripts/live_smoke.sh diagnostic`; set `PEZ_DIAGNOSTIC_MS=1800000`
   for a thirty-minute baseline. These require local TCP and market access.
   After reviewing reports, run
   `make clean-generated-data` to clear disposable reports, backtest downloads,
   and Vitest caches. See the [cleanup record](SAVED_DATA_CLEANUP_2026-10-04.md).
3. **Chart work.** Read [CHART.md](CHART.md) before touching
   `web/src/chart/**`. Isolated smoke: `:5002` +
   `node scripts/chart_live_smoke.mjs`. Do not disturb a live `:5001` session.
4. **Execution / transport.** Run
   [LIVE_VALIDATION_RUNBOOK.md](LIVE_VALIDATION_RUNBOOK.md) before calling it
   release-ready. Include a funded place/modify-or-cancel when possible.
5. **Docs.** Update PROJECT_STATUS (latest change only) and the owning current
   doc in the same change. Append a **short** entry to PROJECT_STATUS_HISTORY
   (one heading, a few bullets). Do not re-dump smoke transcripts — one latest
   acceptance line is enough; older passes belong in
   [archive/LIVE_VALIDATION_HISTORY.md](archive/LIVE_VALIDATION_HISTORY.md).

Do **not** delete `web/node_modules`, `vendor/`, `web/dist`, or
`data/candle-snapshot.json.gz` merely to shrink the tree.

Do not start another structural cleanup wave without a concrete bug, feature,
or hotspot. `window.*` is compatibility surface, not the preferred app API.
