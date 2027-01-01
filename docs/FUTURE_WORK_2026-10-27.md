# Future work to investigate

Updated October 27, 2026. This is a prioritized investigation and maintenance
list based on the project notes and latest running-release checks. An open
validation task is not proof of a current defect. Dates, measurements and
failures in older reports describe their recorded releases.

## Current starting point

The latest bounded checks of port 5001 passed. The chart viewport and
candle-refresh repairs are implemented. Follow-up testing found successful
CRCL proof renewal and ZRO hydration, with no new BTC collection gap during
ten-minute sampling. ZRO fell below the scanner volume floor; the qualified
universe finished 31/31 ready. These items do not currently justify another
repair. BTC's historical gaps remain recorded.

Use [running verification](PORT_5001_VERIFICATION_2026-10-27.md) and
[targeted follow-up](PORT_5001_FOLLOWUP_2026-10-27.md) as the starting evidence.

## Priorities

| ID | Priority | Work | Type |
| --- | --- | --- | --- |
| FW-01 | Near term | Verify and extend expiring market calendars (horizon test pinned Oct 28) | Maintenance |
| FW-02 | Near term | Observe the current release over a longer session and real recovery boundaries | Validation |
| FW-03 | Resolved (Oct 28) | Eliminate redundant `market-ws.js` dynamic-import race in timeframe switching | Resolved |
| FW-04 | Before accepting execution changes | Complete funded order lifecycle edge cases | Validation |
| FW-05 | Before adding portfolio-wide enforcement | Specify backend risk policy | Product/design |
| FW-06 | Routine / before releases | Refresh dependency and vendor evidence | Maintenance |
| FW-07 | Before predictive claims or new weights | Validate research projections and scanner outcomes | Research |
| FW-08 | Partially resolved (Oct 28) | Improve wallet coverage (live positive transition delivery observed Oct 28) | Validation/features |
| FW-09 | Routine / when measured | Clarify documentation status and profile concrete performance issues | Maintenance |
| FW-10 | Before Windows distribution | Complete native Windows launcher acceptance | Validation |

### FW-01 — Calendar coverage

**Why:** the October 10 record flags SSE coverage ending in 2026 and other
registered calendar tables covering 2026–2027. That warning needs checking
against the current implementation before it becomes a calendar outage.

- Inventory current coverage dates by venue and product in
  `internal/services/market_hours.go`, `internal/services/market_hours_test.go`,
  and `internal/services/mispricing.go`. (`sse-cash` covers 2026 and fails closed
  in 2027 until the official SSE 2027 holiday schedule is published; all other
  eight calendars cover 2026–2027.)
- Verify subsequent schedules against official exchange publications. Add
  published holidays, early closes and product-specific breaks before the
  currently supported dates expire. Define how emergency halts are handled.
- **Acceptance:** date-boundary and session-close tests pass; unsupported dates
  remain conservatively excluded; record source links and the new coverage end
  dates. Do not infer missing official schedules from weekday rules.

Source: [remaining calendar cases](EDGE_CASE_REPAIR_2026-10-10.md#remaining-cases-to-investigate).

### FW-02 — Longer runtime, memory and recovery observation

**Why:** the latest short checks do not establish overnight behavior of this
release. Earlier sleep/wake observations apply to earlier releases.

- Start with a 30-minute isolated diagnostic, then a practical overnight
  observation. Record the exact binary/frontend fingerprints, process lifetime,
  awake time, RSS, retained series, active subscriptions and reconnect counters.
- Exercise real OS sleep/wake and real hourly, daily, weekly and monthly
  boundaries in appropriately timed runs. Track history/CVD proof, viewport
  ownership, subscription cleanup and DOM generations across recovery.
- Keep the desired collector set stable for the baseline. Record intentional
  collection changes separately so expected pauses are not confused with feed
  outages. Correlate any new gap with collector intent, acknowledgements,
  upstream state, host sleep and storage errors.
- **Acceptance:** no candle rollback, orphan subscriptions or unhandled errors;
  fresh proof returns after recovery; reset generations advance once at their
  configured boundary. Explain memory growth using retained state and workload;
  demonstrate stabilization or eviction under a stable workload before drawing
  a leak conclusion. Preserve historical gap markers.

The existing diagnostic entry point is `bash scripts/live_smoke.sh diagnostic`;
`PEZ_DIAGNOSTIC_MS=1800000` selects the documented 30-minute baseline. Review its
isolation requirements before running it. Preserve the operator's port 5001
session when starting test servers or forcing failures.

Sources: [remaining limits](PROJECT_STATUS.md#remaining-limits),
[validation runbook](LIVE_VALIDATION_RUNBOOK.md),
[earlier overnight evidence](OVERNIGHT_RUNTIME_REVIEW_2026-10-24.md).

### FW-03 — Historical HYPE dynamic-import failure (Resolved October 28, 2026)

**Resolution:** Reproduced during rapid timeframe switching in `recovery_live_smoke.mjs` as `TypeError: Failed to fetch dynamically imported module: .../dist/chunks/market-ws-*.js`. `web/src/main.js` already statically imported `subscribeMarket` and `cancelPendingRenders` from `./streams/market-ws.js`, but `main.js` and `web/src/ui/tabs.js` still used `() => import('../streams/market-ws.js')`, causing esbuild to emit a redundant wrapper chunk that raced during rapid selection changes. Fixed by passing `{ subscribeMarket, cancelPendingRenders }` synchronously in `main.js`, routing `tabs.js` and `ticket-timeframe-runtime.js` through statically imported `market-session.js` helpers, and guarding `resolveMarketActions()`. Verified by `recovery_live_smoke.mjs` (`8/8` gates, `0` unexpected errors). See [ARCHITECTURE_WIRING_AUDIT_2026-10-28.md](ARCHITECTURE_WIRING_AUDIT_2026-10-28.md).

### FW-04 — Funded execution lifecycle

**Why:** read-only market and browser tests do not demonstrate real order
acceptance, trigger fills or protection under failure.

- Cover partial fills, rejected and ambiguous acceptance, modification/cancel,
  restart during protection attachment, trigger execution, and stop/flatten
  during failure. Track TWAP, bulk/scale, autonomous bots and scheduled cancel
  as distinct acceptance cases.
- Begin with the existing runbook and account preflight. Actual funded tests
  need explicit operator authorization, a selected account and a bounded
  notional/margin/fee budget; creating this work list does not authorize orders.
- **Acceptance:** reconcile order IDs, fills, protection side/quantity and final
  residual exposure against independent exchange reads. Preserve unrelated
  positions/orders and never automatically replay an ambiguous placement.

Sources: [manual gates](TRADING_VALIDATION_2026-10-03.md#manual-acceptance-gates-still-open),
[execution runbook](LIVE_VALIDATION_RUNBOOK.md).

### FW-05 — Backend portfolio risk policy

**Why:** the roadmap describes advisory/client checks separately from mandatory
server-enforced portfolio limits. This is a design decision and feature scope.

- Specify account/owner scope, per-trade size, aggregate exposure, position
  count, daily loss/weekly drawdown, stale-risk behavior and permitted reductions.
- Define consistent coverage for direct order routes, bulk/scale, TWAP and
  autonomous bots, including concurrent submissions and restart behavior.
- **Acceptance:** once a policy is chosen, test that every covered entry point
  enforces it and that cancellation/protective reductions remain available.
  Keep advisory audit output distinct from actual enforcement.

Source: [risk-control backlog](ROADMAP.md#risk-controls).

### FW-06 — Dependency and vendor evidence

**Why:** security scan results are dated evidence; today's runtime checks did
not refresh the external advisory databases.

- Re-run source/binary vulnerability checks, npm audits and independent vendor
  verification before relevant releases. Review available updates deliberately.
- Distinguish module-only warnings from affected packages or reachable symbols.
  A new version alone is not a reason to change a working dependency.
- **Acceptance:** record versions, database/check dates, findings and scope.
  For any required update, preserve signing goldens and run the checks appropriate
  to the affected chart, transport or execution behavior. Treat unavailable
  registries/databases as an incomplete check, not a clean result.

Source and commands: [dependency maintenance](DEPENDENCIES.md).

### FW-07 — Projection and scanner research validation

**Why:** the week-path report failed promotion gates. The live UTC-month map
remains unvalidated; a passing archived 5/10/20-day protocol does not validate
that different product. Scanner intensity is not a calibrated win probability.

- Evaluate week-path coverage/Brier failures on a deliberately selected,
  untouched chronological evaluation set. Evaluate month-open maps using their
  actual origin and horizon contract.
- For scanner outcome studies, collect synchronized source-complete cohorts,
  define causal entry/exit rules and execution costs, and keep a held-out period.
- **Acceptance:** publish the relevant material promotion gates and failed
  results, sample sizes and coverage limitations. Preserve research labels until
  the current model/protocol earns its own evidence. Do not tune and evaluate
  on the same holdout or promote weights from candle-only proxy results.

Sources: [week-path results](WEEK_PATH_PROJECTION_VALIDATION.md),
[price-projection protocol limits](PRICE_PROJECTION_VALIDATION.md),
[scanner accuracy limits](SCANNER_RANKING_OPTIMIZATION_2026-10-08.md#accuracy-limits-and-next-evidence-needed).

### FW-08 — Wallet evidence and positive transition delivery

- Check whether later evidence has closed the older live positive-transition
  observation gap. Otherwise observe a naturally qualifying transition and
  compare eligible source IDs and ordering with FEEDS. An honest empty state
  and positive unit fixtures establish different behaviors.
- Investigate fairer native/xyz discovery, bounded pinned wallets and persistent
  comparable 30m/1h/4h observations with explicit gaps, within the shared budget.
- **Acceptance:** no duplicate/stale transitions, bounded storage/request growth,
  honest unknown states and explicit sample coverage. Evaluate prospective
  cohorts before introducing wallet-based score weights or promotion rules.

Sources: [wallet backlog](ROADMAP.md#scanner-whale-wallet-tracking),
[open delivery observation](EDGE_CASE_REPAIR_2026-10-10.md#remaining-cases-to-investigate).

### FW-09 — Documentation and measured performance maintenance

- The [final cleanup](FINAL_CLEANUP_2026-10-27.md) implements the optional shared
  Go cache and removes the actual 31-module static frontend cycle. The older
  heuristic 38-module count also included lazy imports. Keep the parsed static
  graph gate passing; profile a concrete hotspot before further restructuring.
- Keep a clear current-release entry point. Mark older activation/restart
  instructions as historical or superseded without erasing original failures
  or changing dated acceptance claims.
- Reinventory the current import graph before quoting old module-cycle counts.
  Profile actual long-session memory and opt-in research responsiveness before
  proposing changes; older timings may describe code already replaced by workers.
- **Acceptance:** every current open item points to its latest evidence and has
  a concrete completion condition. Performance changes address a reproduced
  hotspot, preserve results and show a measured improvement. Avoid another
  broad structural cleanup without a concrete reason.

Sources: [architecture context](ARCHITECTURE.md),
[historical architecture opportunities](ARCHITECTURE_AUDIT_2026-10-03.md#remaining-architecture-work).

### FW-10 — Native Windows launcher acceptance

Both entry points now use the shared launcher: port 5001 by default, complete
release builds, readiness polling and refusal of unrelated listeners. Shared
tests cover paths with spaces, occupied ports, failed builds and graceful
shutdown on macOS; the Windows backend cross-build also passes. Before Windows
distribution, exercise those cases and console Ctrl+C on an actual Windows host
with Windows npm binaries installed. Source implementation is complete; native
console behavior was not certified from this macOS host. See
[the final report](FINAL_CLEANUP_2026-10-27.md).

## Optional feature work

The broader [roadmap](ROADMAP.md) also contains OI/footprint views, trade review,
news clustering, deployment tools and semi-automation. Choose these by product
need; they are not implied repairs from the recent runtime checks. Reassess
execution and risk acceptance whenever a feature can submit or manage orders.

## Using this list

Start with calendar coverage and the longer runtime baseline. Investigate the
import failure if it recurs; schedule funded acceptance when execution is in
scope. Run design and research tasks when those capabilities are needed.

For each task, record the tested release, reproduction or question, acceptance
result and remaining limits in its owning document. Update current status and
add a short history entry. Close or supersede items with evidence rather than
carrying every historical warning forward as a current defect.
