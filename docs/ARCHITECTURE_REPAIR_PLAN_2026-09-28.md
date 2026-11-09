# Targeted architecture repair plan — 28 September 2026

**Implementation status:** targeted repairs and qualifications are recorded in [repair validation](ARCHITECTURE_REPAIR_VALIDATION_2026-09-28.md). The plan below preserves its original acceptance criteria; the implementation report states what was actually measured.

This is the implementation-ready result of the [architecture audit](ARCHITECTURE_AUDIT_2026-09-28.md). Production repairs were not applied during the audit. Keep the existing service/adapter/chart architecture and make bounded changes in the following order. Scanner score weights remain unchanged until labeled outcome evidence is sufficient.

## 1. Correct execution wire numbers and key/account identity

Findings: A01, A03, A05, A18.

- Make numeric trimming conditional on a decimal point; preserve integer zeros. Consolidate shared wire formatting where it removes divergent behavior without changing tick/lot policy.
- Validate a proposed private key's exact hex/scalar contract before changing any key/account/WebSocket state. Return an explicit client error for invalid replacement and leave the previous valid identity intact.
- Introduce account + network + monotonic session epoch. Apply it to account, spot, open-order, fills, leverage, cached/pending requests, WebSocket commits, and request cleanup. Abort obsolete work, but also reject late results because abort alone is insufficient.
- Define whether account reads support testnet. Either reject unsupported selection explicitly or scope URLs, caches, asset metadata, and stream ownership to the selected network.

Acceptance: zero-decimal quantities 10/20/100/1000 remain exact on HIP-3 place/close and all modify/trigger/TWAP paths; ordinary placement remains correct. Cover fractional trailing zeros, valid rounded boundaries, non-finite/negative input rejection, and price significant-figure rules. Invalid hex/zero/out-of-range scalar replacement cannot report success. Deferred A responses after A→B or A→clear cannot populate state, clear B's pending request, or reuse A's leverage. Existing official SDK signature parity remains 33/33.

## 2. Preserve order ownership through cancellation, stop, and recovery

Findings: A02 and additional protection/retry contracts.

- Make bulk cancellation return per-request confirmation/error, including unresolved assets. Never report an all-skipped batch as success.
- Retain unconfirmed owned IDs and halt replacement when cancellation fails. Remove only explicitly confirmed cancellations.
- Add a stopping state and bounded drain/reconcile of in-flight placements. Late accepted orders must remain owned and receive cleanup/reconciliation even after the visible bot session stops.
- Persist client order IDs and account/network owner identity before signed dispatch. Represent ambiguous transport results as unknown, and reconcile by client order ID before retry or restore.
- Require explicit per-leg success for protection placement; preserve failed/unknown legs for retry/reconciliation.
- Define restore ownership and autonomous bot/key-clear semantics, accounting for API-wallet roles rather than assuming the signing address equals the funded account.

Acceptance: failed cancel produces no replacement; partial cancel retains residual IDs; missing asset metadata produces an error without signing an incomplete action; stop-during-placement cleans up late acceptance; repeated stop is safe. Crash/restore and 5xx/lost-response scenarios reconcile owned orders without blind duplicate dispatch. TP-success/SL-error and missing-leg status cannot mark both legs complete. No live funded test is needed for these regressions; use a deterministic adapter/mock exchange.

## 3. Enforce mutation origin policy and unify route metadata

Findings: A04, A17.

- Reject untrusted/null Origin on state-changing routes before side effects. Keep a documented policy for non-browser requests without Origin and the configured local origin.
- Export/share a method-aware route policy for HTTP middleware, UI audit mutation interception, and route coverage checks. Include isolated-margin, cancel-by-cloid, and bulk-modify endpoints.
- Preserve loopback binding, existing WebSocket origin checks, token behavior, and nil trusted proxies.

Acceptance: simple text/plain cross-origin JSON cannot execute a mutation; rejected preflight and direct POST agree; trusted local requests still work; deliberate CLI behavior is explicit. Every mutating backend route appears in the browser guard. Read-only requests remain usable.

## 4. Make verified range and external price provenance explicit

Findings: A06, A07, A08.

- Carry verified-from/through and degraded state with every CVD source window. Closed destination buckets require proof covering their entire interval; stream and snapshot enrichment use the same rule. Forming estimates stay explicitly forming.
- Carry liquidation venue, original symbol, price kind, and price comparability. Keep estimated external USD context while preventing ETF proxy prices from becoming index chart levels. Explain bankruptcy price in tooltips.
- Give Brent its own Europe/London ICE product calendar, Sunday reopening, and venue-specific holiday exceptions.

Acceptance: the truncated 30-minute source cannot enrich a closed 1h bucket as complete; snapshot/stream deltas agree when verified. Sparse closed markets are handled using range proof. Real Bybit arrays and both sides preserve correct notional/direction; SPY/QQQ proxies cannot create incompatible price levels. Test ICE weekday halt/reopen, Sunday, holidays, and US/UK DST mismatch weeks.

## 5. Bound queues/caches/journals and correct accounting

Findings: A10, A12, A15, A16.

- Give proxy caches entry/byte limits, TTL eviction, coalescing, and account-safe semantic keys.
- Record end-to-end queue age starting before admission, plus token wait, transport, outcome, and cancellation separately. Use a cancellation-aware admission queue if measurement confirms harmful blocked callers.
- Prioritize recent closed-tail verification before deep backfill when proof expiry is approaching. Keep global IP headroom, fair background progress, and foreground lanes; do not merely raise request budgets.
- Check context before reservation and reconcile returned candle rows with actual request weight.
- Version execution journal units/phase fields and distinguish quoted from realized slippage. Bound retention and expose write errors. Keep legacy ambiguous rows explicitly legacy.

Acceptance: 1,000 expired unique funding keys cannot leave unbounded resident entries; cache limits hold under unique-key floods. A cancelled waiter exits within a declared bound without spending tokens. Metrics include mutex/queue residence and distinguish failures. At the intended production scanner universe/budget, freshness recovers within a stated deadline across proof expiry and 4h rollover, while no rate-limit storm or starvation occurs. $100 notional remains $100 in summaries. Fill slippage is computed from actual fills only.

## 6. Update affected dependencies and fail closed on build/checker drift

Findings: A09, A11, A13, A17.

- Upgrade the toolchain to at least the cited fixed Go version and the affected x/net/quic-go versions, staying within their documented compatibility constraints. Refresh vendor and validate the deployed binary rather than stopping at go.mod changes.
- Make dependency query failures visible and nonzero; distinguish a normal npm-outdated exit from a registry/query failure.
- Parse Accept-Encoding quality/token semantics and merge Vary rather than overwrite it.
- Narrow the Lightweight Charts workaround to the reproduced missing-bar case. Restore the general null assertion and enforce pinned input hash/version plus exact replacement counts. Prefer an upstream correction when available and validated.
- Fix the warm-coordinator test fake's synchronization in its own test-only change.

Acceptance: module verification and fresh vendor comparison pass; all suites pass; the unmodified race suite passes after the fixture repair; SDK signatures remain identical; the newly built binary's applicable advisories are cleared or individually documented. Failed update queries never claim dependencies are current. Compression token/quality, identity, HEAD, conditional, and range cases pass. Unexpected chart patch input fails the build; rapid zoom/pan, whitespace, overlays, conflation, crosshair, and owner transitions produce no library exceptions.

## 7. Optimize measured frontend work and document contracts

Findings: A14, A15, A18.

- Profile the fills-panel and mobile-trade outliers and distinguish cold hydration from rendering cost. Classify rejected updates by missing series/invalid input/owner/ordering/fallback failure; do not use a single counter as corruption proof.
- Fix worker loading under CSP with a static URL or explicit policy. Move only measured expensive pure calculations off the main thread, preserving selection epoch, latest-result commit, cancellation, timeout, and numeric parity.
- Repeat post-GC memory measurement with a fixed warmed configuration and equivalent endpoints; inspect retained objects before declaring a leak.
- Update architecture/API/chart docs to actual 4h defaults, readiness phases, deadline semantics, network support, estimated indicator provenance, and autonomous session behavior.

Acceptance: existing UI budgets pass under a declared, reproducible environment or the product deliberately adopts justified new budgets. Cold chart readiness has a bounded documented target; warm owner-switch correctness is preserved. Rejected-update reasons are observable without excessive hot-path logging. Worker and synchronous calculations agree within specified tolerances, stale worker responses never commit, listeners/documents do not grow, and equivalent warmed post-GC heap remains bounded.

## Release sequence and evidence

Use small reviewable changes corresponding to steps 1–7. Steps 1–3 take priority before relying on affected trading paths. Range/provenance and resource repairs may follow independently where their contracts do not overlap. Capture a before/after artifact for each confirmed reproducer; the current observation fixtures assert defects and must be converted into acceptance regressions.

For each change, run relevant unit/integration checks first, then the full Go/frontend suites at a combined checkpoint. Re-run races for concurrency changes, SDK parity for signing/dependency changes, and browser tests for chart/identity/CSP changes. The final candidate must repeat the declared 20-minute interaction run and actual 4h-boundary soak using intended production settings, with no keys and complete mutation guards. Preserve the original audit evidence rather than overwriting it with repaired results.

Scanner optimization is a later research step: collect valid quote-path data, mature outcome windows, market/time splits, and sufficient independent labeled observations; replay the current revision before comparing alternatives. Journal counts alone are not an optimization acceptance criterion.
