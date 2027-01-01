# Architecture repair validation — September 28, 2026

**Report cleanup (September 29, 2026):** Generated `performance-results/` reports were removed. The measurements below are historical summaries; named raw artifacts are no longer available in this workspace. Source tests and audit tools remain, and future runs may recreate the report folder. Production persistence in `data/` was retained.

This records targeted repairs following the [audit](ARCHITECTURE_AUDIT_2026-09-28.md) and [plan](ARCHITECTURE_REPAIR_PLAN_2026-09-28.md). The original audit results are summarized in the audit document; its generated raw reports were subsequently removed during September 29 cleanup. Scanner weights and overlay algorithms remain unchanged. The existing production process on port 5001 is preserved; the rebuilt release is tested on port 5002 without keys, bot state, or funded orders.

The final backend is rebuilt in `hyperliquid-server`; the final frontend is preserved in `web/dist-next`. The active `web/dist` remains with the existing server until restart to avoid mixing identity contracts between releases. Restart using the normal launcher, which rebuilds both components together. `release-fingerprints.json` recorded the exact candidate files at validation time; this generated report was removed during September 29 cleanup.

## Implemented repairs

| Findings | Concrete change |
|---|---|
| A01 | Preserve significant integer zeros in common execution wire formatters. Fractional trailing zeros still trim. |
| A02 | Bot stop drains in-flight acceptance; cancellation removes only confirmed ownership. Unknown client IDs persist before dispatch; failed/partial cancellation halts replacement. Restore checks owner/network. Missing bulk/protection statuses remain unknown. Protection retries reconcile resting acceptance or explicit cancellation before replacement, persist unknown dispatch, retain expired incomplete work, and reject a different signing owner. |
| A03, A05 | Validated atomic key replacement; proposed-key derivation has no session side effects. Account epoch scopes REST state, fills, leverage caches, WebSocket commits, and pending cleanup; obsolete reads abort. Serialized frontend identity writes suppress obsolete queued setters. |
| A04, A17 | Server rejects untrusted/null-origin mutations before handlers. Token/audit/browser guards consume one method-aware route inventory. Added isolated-margin/cancel-by-cloid/bulk-modify coverage. Test-only warm-coordinator fake synchronization is repaired. |
| A06 | Snapshot/stream CVD closed buckets require full REST source range proof, including verified sparse tails. |
| A07 | Preserve Bybit venue, symbol and bankruptcy-price provenance. ETF proxy prices cannot produce index levels; finite/positive price/size/notional is required. |
| A08 | ICE Brent Europe/London regular weekday session, Sunday reopening and 2026–2027 product holidays/early closes. Settlement-only January/February holidays keep regular hours. |
| A09 | Go 1.26.8; advisory-fixed compatible x/net 0.57.0, x/crypto 0.56.0, x/text 0.41.0, gnark-crypto 0.19.2 and quic-go 0.59.1. Required x/sys/x/sync follow module constraints. Vendor regenerated and independently compared. Dependency query errors fail visibly. Release compilation fails closed and uses the installed required toolchain in offline mode. |
| A10 | Journal schema 2 declares units and phase, separates quoted from realized slippage, excludes/counts ambiguous legacy units, restores the recent rotated archive, bounds retention, rejects oversized entries and exposes write errors. $100 placement remains $100. |
| A11, A12 | Parse encoding token/quality rules and preserve Vary; enforce proxy TTL eviction and 256-entry/16 MiB limits, retaining coalescing and semantic keys. |
| A13 | Restore general chart null assertions; only the reproduced style lookup gets a fallback. Exact pinned version/input hash and replacement count are checked. |
| A14, A15 | Worker CSP permits self/blob workers. Reuse the fills date formatter. Classify rejected updates; catch failed canonical fallback. Visible desktop/mobile geometry is explicit in smoke testing. Heavy active overlay/profile callers remain synchronous. |
| A16 | Cancelable queued candle admission; queue residence included in wait metrics; bounded recent-repair priority shares all tokens with backfill. Account for inclusive estimates and actual returned rows; canceled undispatched requests refund reservation. |
| A18 | Document 4h defaults, readiness phases, session ownership, supported read network, deadline semantics, price/indicator estimates, and autonomous bot/key-clear behavior. |
| Live startup follow-up | Begin the initial chart session before dispatching its snapshot. Previously valid initial candles could coexist with an unowned `idle` session; live ticks still cannot complete an in-flight REST snapshot. |

## Verification

- Full Go race suite passes without the old audit overlay. Focused service/handler races and router regressions cover final owner/provenance changes. Vet passes.
- Frontend: 1,451 tests across 164 files pass; the subsequent ETF-proxy regression also passes in its 25-test suite (1,452 total distinct tests).
- Final startup follow-up: 22 relevant bootstrap/session tests pass, including one new initial snapshot ownership regression (1,453 total distinct frontend tests). Broad suites were not repeated for this bounded wiring change.
- Python numeric references: 15 CVD and 16 liquidation tests pass. Unchanged AI/whale suites were not repeated solely for these repairs.
- Offline official SDK parity: 33 cases, zero mismatches, including mainnet/testnet/expiry variants. Reference hash is recorded with results.
- Module verification and fresh vendor comparison pass. Final binary uses Go 1.26.8. Vulnerability scan has no package/symbol findings. Remaining module-only GO-2026-5932 concerns unmaintained OpenPGP, which is absent from the binary; it is not a clean-module claim.
- Mock dependency-query fixtures confirm failed Go/npm queries are nonzero, while ordinary valid npm-outdated exit 1 is accepted. This avoids another broad registry poll.
- Deterministic edge tests cover integer wire values, invalid key retention, partial/late/unknown bot acceptance, unresolved asset cancellation, per-leg protection status and recovery, owner mismatch, unsupported read networks, closed-bucket proof, fair/cancelable admission, cache flooding, journal rotation/legacy units, ICE DST/session/holiday behavior, origin enforcement, and compression/HEAD/range/conditional responses.

## Live validation

Default startup uses 60 liquid-market slots plus pinned markets and the intended 800 weight/min allowance, reusing the public snapshot. Snapshot checkpoint interval is lengthened only in the disposable stage to avoid repeated large disk writes. The performance fixture uses a small watchlist and synthetic account rows; it does not simulate funded trading. Production port 5001 remains separate throughout.

- The actual 20-minute interaction run exercised 147/147 static variants and 14 direct controls, with 23,518 soak actions. No JavaScript exceptions, console errors, canonical candle defects, or harmful rejected updates occurred. Post-GC heap fell 11.4%, nodes fell 27.6%, listeners fell 1.0%, and documents remained at one. One owner-transition rejection was legitimate.
- **The performance gate did not pass.** Trade-panel/trades/positions/mobile-account p95 exceeded the unchanged 50 ms budget; trade-panel/fills maxima exceeded 100 ms. The largest long task was 480 ms. Cold 1m readiness exceeded 10 seconds. Two read-only `/api/hl` requests returned 502 during rapid navigation; their original response bodies were not captured, so an upstream cause is not established. A subsequent one-minute read monitor saw no errors. These remain measured limits, not corrected by relaxing budgets.
- That run precedes the small startup-session follow-up. Its final geometry field used an obsolete selector; supplementary probing verified an actual 1143×660 chart within the 1600×1000 desktop viewport. The corrected harness now checks `chartWrap` dimensions explicitly.
- A brief diagnostic CPU profile separated local handler time from paint time. In the warmed empty-account fixture, panel handlers took under 3 ms; most samples were idle/native layout/paint. This does not establish synthetic fills/overlay performance or justify an unmeasured worker rewrite. Profiler timings are not acceptance measurements.
- Scanner resume smoke passed all ten checks over 17 samples, with 44/44 markets hydrated, finite scores, current revision, valid proof, and no page exceptions. Verified history has a 15-minute policy; live estimates have a separate two-minute policy. Expired proof is excluded while revalidation runs.
- Live untrusted-origin POST and null-origin preflight both returned 403; key state remained absent before and after. A blob worker ran successfully under CSP; active calculation worker counters stayed at zero.
- On the final frontend (`main-U224QKCN.js`), startup reached a correctly owned `ready` BTC/4h chart in 1,224 ms, with a visible 912×882 chart in a 1600×1000 viewport.

The additional observer ended at the user's request without waiting for another rollover. It captured 45 samples spanning 22 minutes (44 with a chart), zero recorded runtime/sampling/canonical/owner/forming-indicator/false-ready failures, and final 44/44 hydration. **No post-repair real rollover is claimed.** Its first eleven minutes precede the startup follow-up; the final build was then reloaded. The profile touched local panel controls during that early diagnostic interval. Runtime-event counts come from the last checkpoint; the final raw chart sample was 30 seconds later. This is not a repeat of the original multi-hour soak.

Final static live checks select gzip correctly for HEAD and return the exact requested 32-byte identity range with HTTP 206. Both servers remained healthy during validation. Final browser capture has one document, 5,192 DOM nodes and 180 listeners; it is a different configuration from the interaction fixture and is not a like-for-like heap comparison.

## Scanner data and optimization

At the repair snapshot: 2,622 valid journal rows, including 1,097 current-revision rows across 39 markets and 29 capture buckets. Classifier/eligibility replay has zero mismatches across 28,522 classifier and 6,582 eligibility comparisons. Full indicator-history replay requires separate complete history fixtures. These are correlated intraday snapshots, not independent outcome labels. No executable quote-path dataset is present, so 12/24/48/72h labels, costs, and purged time/market evaluation remain prerequisites for scanner weight changes. Journal files are preserved.

## Limits and operating behavior

Unknown or already-terminal orders without a confirmation may require manual reconciliation. A stopped bot retains unresolved ownership; reconnecting a browser does not authorize duplicate dispatch. A restored protection leg waits for its funded signing owner. Explicit API-wallet funded-account mapping remains the user's established mapping; this repair does not add role-discovery or change account authorization semantics.

The journal no longer calls a quoted submission price difference realized slippage. A live fill-slippage collector is not introduced. The worker pool is permitted/tested, but this repair does not route every overlay through it. Queue residence is measured; it is not a complete end-to-end request tracing system. Process readiness and scanner source readiness remain separate; request admission targets are not whole-request deadlines.

No new prediction claims or guarantee of maximum efficiency follows from passing tests. Live performance/freshness limits, if observed, remain explicit rather than being hidden by new budgets. A multi-hour post-repair soak is not implied by the preserved pre-repair 4h20 audit.

## Evidence and cleanup

Historical generated reports used `performance-results/architecture-repair-2026-09-28/` and `performance-results/architecture-audit-2026-09-28/`; these directories were removed on September 29. The Markdown summaries remain. The release binary/frontend candidate, active bundles, vendor, npm dependencies, live snapshot, journals, watchlist/preferences and keys are retained. Only disposable test stages, profiles and test-generated caches are removed after their processes stop; `cleanup.json` records reclaimed bytes.

Primary references: [Hyperliquid limits](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/rate-limits-and-user-limits), [Bybit liquidations](https://bybit-exchange.github.io/docs/v5/websocket/public/all-liquidation), [ICE Brent](https://www.ice.com/products/219/Brent-Crude-Futures), [ICE schedule](https://www.ice.com/publicdocs/Trading_Schedule.pdf), [Go releases](https://go.dev/doc/devel/release), [Go OpenPGP advisory](https://pkg.go.dev/vuln/GO-2026-5932).

Cleanup completed: approximately **369.6 MiB** of disposable stages/profiles, generated caches and redundant checkpoint data removed. The isolated server shut down normally after saving its test snapshot; the snapshot was then removed with the stage. Only the original production server (PID 26139) remained running. The production snapshot/journals, dependencies, active bundles and verified frontend candidate remain intact.

Documentation follow-up: current warmup rationale, live-validation runbook and strategy ownership notes now match the 4h startup default, post-admit 2h/1h/15m warming, actual timeout phases, rejection classifications and confirmed cancellation/restore behavior. Current Markdown local links were checked; dated reports/archives remain historical.
