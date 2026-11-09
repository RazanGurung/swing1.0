# Trading review repairs — October 11, 2026

All 11 findings in [the verified update plan](REVIEW_UPDATE_PLAN_2026-10-11.md)
are implemented. Automated verification, the signed rebuild, and all required live checks are
complete. Scanner needed a longer warm-up follow-up on the same final binary.

## Implemented behavior

| Reviewed defect | Result |
| --- | --- |
| Invalid limit price becomes market IOC | Blank, nonpositive, and nonfinite limit inputs stop before submission. Public single/bulk orders declare `orderType`; declared limits require positive prices, and markets require zero. |
| Delayed A intent executes with B signer | Signed HTTP mutations require the server-issued session ID and funded account. Handlers atomically capture an immutable signer/owner pair and reject missing or stale sessions with 409 before dispatch. |
| Fill arrives before protection registration | Protected single and bulk entries persist client-ID intent before dispatch. Early fills and terminal updates are buffered durably and reconciled when the exchange ID becomes known. |
| Cancellation discards delayed-fill intent | Confirmed cancellation and cancel-like updates retain records for the existing 10-minute terminal grace. Incomplete legs remain retryable afterward; unfilled canceled entries expire quietly. |
| Failed venue deletes cached/runtime orders | An incomplete supported-venue read returns an error and cannot replace the open-order cache. HTTP fallback preserves runtime orders and marks them stale. Initial stream errors do not advertise fresh orders. |
| Bot moves ownership after account selection | Placement, cancellation, registration, publication, and rate limiting use the bot's captured funded owner. Stop cleanup retains the original signer and owner. |
| Mixed bulk errors disappear | Accepted count and rejected/unconfirmed sibling errors both reach the scale UI. Accepted orders retain their locks and are never automatically replayed. |
| Canonical fields lose to duplicate JSON keys | Structural replacement produces one canonical orders/revision/freshness field while retaining other aggregate account fields. |
| Protection exchange calls block user reader | The reader persists/enqueues fills. Two lifecycle-owned workers perform attachment requests under a shared two-slot limit; queue overflow leaves durable units for retry. |
| Old hydration receives a newer timestamp | Initial account snapshots are stamped at request start, consistently with HTTP and execution refreshes. |
| Refresh request disappears during retirement | Dirty consumption and running-state retirement occur under one mutex; there is no deferred cleanup that can erase a successor worker. |

Pending protected entries reconcile lost acknowledgements and restart through
Hyperliquid's [order-status query by client ID](https://hyperliquid.gitbook.io/Hyperliquid-docs/for-developers/api/info-endpoint#query-order-status-by-oid-or-cloid).
An unknown order never authorizes replay. Persistence excludes private keys;
restored attachments wait for the matching funded signing account. A retained
in-memory signer can finish its original account's protection after selection
changes.

The protection queue holds 256 work references, with at most 128 pending entry
intents per account and 512 buffered fills/updates per intent. Buffer overflow
requests REST recovery. Recovery follows inclusive timestamp pages with trade-ID
deduplication, saves a cursor after each page, and processes at most eight pages
per sweep. Incomplete recovery remains retained across subsequent sweeps and
terminal expiry. This prevents a first page of unrelated fills from hiding the
protected entry's later fills.

## Automated and build verification

| Check | Result |
| --- | --- |
| Full frontend | **187 files / 1,760 tests passed** |
| Focused session/transport/frontend cases | **50 tests passed** |
| Bot UI start/stop session headers | **2 tests passed** |
| Complete Go race suite | **729 top-level tests / 22 packages passed**, no listener exclusions |
| Optional signing-parity exporter | One existing opt-in exporter test skipped |
| Go vet | Passed |
| Smoke-harness unit tests | **12 passed** |
| Release | Frontend and backend rebuilt offline with Go **1.26.9** and vendored dependencies |
| Server signature | Strict ad-hoc signature verification passed |
| Compression | **88 Brotli/gzip variants** decode to their raw assets |
| Detected bundle imports | **42 reachable assets / 402 edges**, no missing referenced assets |

New regressions cover early fills, both cancellation paths, restart without
private-key persistence, ambiguous order reconciliation, paginated backfill,
bounded attachment concurrency and queue overflow, partial venue failure,
canonical injection, captured bot placement/cleanup ownership, delayed initial
hydration, refresh retirement, mutation-session rejection, invalid limits,
partial bulk errors, and originating-session retention across retry backoff.
Asynchronous regression cleanup waits for durable worker completion before
`t.Chdir` restores the process directory.

Current entry: **`/dist/main-OXFUXBAJ.js`**.

Final backend SHA-256:
`a78348ff178c5f5e26fb4d6857980c7f35a73a479839e93e1b58018bd1fbafbe`.

## Live verification

The initial release run passed all live gates: harness, readiness, health,
recovery, chart, scanner, book, and unchanged artifacts. Its scanner passed
**25/25** checks during six minutes of live observation. That run preceded the
final paginated-backfill correction and remains historical.

The final exact-binary full run passed **8 recovery**, **363 chart**, and
**37 order-book** checks, plus readiness, health, harness, and unchanged
artifacts. Scanner passed **23/25**: its final observation
had five newly sampled wallets still warming, with zero eligible comparisons.
The two failed gates were fresh eligible wallet coverage and its detail display.
There were no page exceptions. The failure is retained rather than relabeled.

The unchanged-binary scanner-only follow-up passed **25/25** checks after eight
minutes of live observation. All five follow-up gates passed, including unchanged
artifact hashes. The full-run and follow-up backend fingerprints both match the
final SHA-256 above. Required live checks therefore pass across the final full run
and scanner follow-up; the earlier full-run failure remains recorded.

A [compact evidence record](REVIEW_REPAIR_EVIDENCE_2026-10-11.json) retains test
counts, the final release/source fingerprints, both runs' gates, and the initial
scanner failure after temporary raw reports are retired.

All live runs use isolated server/browser runtimes and copy neither signing
credentials nor bot state. Funded placement/cancellation/protection behavior is
verified with mocks; no live trading actions were performed. The smoke runner
stops its own server and removes its isolated runtime.

## Cleanup and activation

Cleanup completed after preserving the compact record: approximately
**1.34 GB** of project Go build cache, task-only verification
copies/build logs/live reports, Vitest cache, and the generated
protection scratch file were removed. Current release artifacts, previous hashed
assets required by open pages, dependencies, permanent regressions, and operator
saved data/credentials are retained. The smoke runner removed its own browser and
server runtimes.

The operator process was not restarted. Restart the normal launcher and refresh
the browser to activate the rebuilt backend and the new frontend API contract.
