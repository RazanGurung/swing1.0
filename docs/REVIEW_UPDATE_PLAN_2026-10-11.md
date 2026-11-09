# Verified review and update plan — 2026-10-11

**Implementation status:** all six groups are implemented. Automated tests,
release rebuild, and all required live checks pass across the final full run and
scanner follow-up. See [repair verification](REVIEW_REPAIR_VERIFICATION_2026-10-11.md).

The findings and baseline results below describe the pre-repair audit.

All 11 supplied findings remain actionable. Verification used the current source, isolated frontend copies, Go test overlays, in-process exchange mocks, and a local mock WebSocket server. No application fixes or live trading actions were performed during that audit. No Git repository is available, so this verifies current behavior rather than a diff.

## Verification results

| Finding | Priority | Independently observed behavior |
| --- | --- | --- |
| Invalid limit price | P1 | Blank, zero, negative, NaN, and infinite ticket inputs each dispatched `/api/order` with `limitPx: 0` when a live price was available. The exchange adapter treats zero as market IOC. |
| Signing-session mismatch | P1 | An account-A request arriving after the cached signer changed to B returned an accepted order signed with B. Client account/session fields were not enforced. |
| Protection registered after dispatch | P1 | A fill delivered inside the mocked placement call, before its acknowledgement, was ignored. A subsequent retry sweep placed zero protection orders. |
| Canceled protection removed too early | P1 | Both confirmed cancellation and a canceled stream update removed the protection record before a delayed partial fill arrived; neither path attached SL. |
| Partial venue snapshot treated as complete | P2 | Standard-venue success plus xyz HTTP 503 returned only BTC with a nil error and replaced a cached xyz order with the incomplete list. |
| Bot owner changes with selected account | P2 | A cycle retaining signer/account A registered its accepted orders under selected account B. With the harness's default configuration, runtime A had zero orders and B had 15. Cancellation uses the same mutable owner resolver. |
| Bulk errors discarded after any acceptance | P2 | One acceptance plus an insufficient-margin rejection produced `acceptedCount: 1` and an empty error. The batch was submitted once, so no-replay behavior already works. |
| Duplicate canonical JSON fields | P2 | Decoding an injected compact message yielded upstream `orders: []`, revision 1, and stale freshness instead of the canonical builder order, revision 4, and fresh flag. |
| Fill attachment blocks stream reader | P2 | `ProcessUserFills` remained blocked until a mocked protection exchange call was released. The user WebSocket reader calls this method before broadcasting or reading another frame. |
| Initial snapshot timestamp is too late | P2 | Holding initial hydration while an event refresh completed caused the older initial result to receive a later timestamp. Reproduced through the actual trading stream handler and a local WebSocket. |
| Refresh request lost during retirement | P2 | A refresh requested after the final clean check but before deferred cleanup produced only one fetch. A temporary overlay inserted a scheduling callback at that precise gap; the production branch logic was unchanged. |

Baseline validation passed:

- Frontend: 187 test files, 1,752 tests.
- Full Go race suite: `go test -race ./...` with Go 1.26.9 and vendored dependencies.
- Static analysis: `go vet ./...`.

The initial sandboxed Go run could not bind local test ports. The permitted rerun passed, including the listener-dependent tests. The added audit assertions fail intentionally against the current defects; they are separate from the passing baseline suite.

The temporary audit reproduction copies, overlays, and raw logs were retired after repair verification. Permanent regression tests now cover the findings; final evidence is retained in [the repair record](REVIEW_REPAIR_VERIFICATION_2026-10-11.md).

## Ordered implementation plan

### 1. Reject invalid limit tickets and preserve partial bulk errors

Update `web/src/services/trading-service.js` to require a finite, positive price for a limit ticket before sizing or dispatch, and retain the positive-price check after tick rounding. Avoid normalizing invalid input into a market request. Add explicit order intent to the public request contract and validate it on the backend so a declared limit request cannot silently become market IOC. Update internal callers to supply the intended order type where needed.

In `trading-service-order-api.js`, retain rejected or unconfirmed sibling errors alongside the accepted count. Keep the existing rule that a batch with any acceptance is never automatically replayed. Ensure the scale UI displays the partial result and retains accepted order locks.

Acceptance checks: invalid prices cause zero submissions; valid limit and market requests retain their respective behavior; mixed bulk responses report both acceptance count and rejection; ambiguous siblings are surfaced without replaying accepted orders.

### 2. Capture signer and funded owner atomically

Introduce a server-owned signing-session snapshot containing signer, funded account, and an opaque session identifier. Key loading, account selection, and clearing must update that state atomically. Return the identifier through connection/bootstrap responses and capture it with each frontend trading action.

Require the originating identifier and funded account on mutation requests. Validate them against the server session and capture the execution identity atomically before service dispatch. Reject stale or missing identities without an exchange call. Pass the captured owner through runtime updates, protection records, publications, and rate limiting. The request must never reload ownership from a replacement selected session after asynchronous work.

Apply the shared guard to order placement, bulk placement, cancellation, modification, position close, trigger orders, TWAP actions, leverage/margin changes, scheduled cancellation, and bot start/restore. Preserve read-only key derivation behavior. Update frontend/backend contracts together; do not retain an unguarded mutation fallback.

For autonomous bot cycles and stop cleanup, pass the bot's captured signer and funded owner directly into service execution. A running bot's owner must survive selection of another account. Do not derive the funded owner solely from the signer address, because agent keys can represent a different funded account.

Acceptance checks: delayed A requests arriving after selection of B are rejected; an already-dispatched A action remains attributed to A; A→B→A session changes invalidate the original token; agent-key ownership is preserved; bot placement and cancellation affect only A after selecting B.

### 3. Persist protection intent before entry dispatch and retain terminal records

Extend protection persistence to support a pending entry keyed by account and client order ID before an exchange order ID exists. Persist this intent before sending a protected entry, and fail before dispatch if persistence fails. Once acknowledgement supplies the order ID, bind the pending record and reconcile fills/status updates observed while placement was in flight. Since fills may lack client order IDs, retain a bounded, account-scoped buffer of unmatched events while relevant placements are pending.

Retain intent for ambiguous placement outcomes and reconcile before retrying. Retire explicitly rejected entries appropriately. Preserve immediate-fill and trade-ID deduplication so acknowledgement plus stream delivery produces one protection attachment per fill.

For confirmed cancellation and cancel-like stream updates, retain terminal records through the existing 10-minute late-fill grace period even if no fill or incomplete leg has yet been observed. Continue retrying incomplete legs beyond that grace period. Preserve modify aliases, including the rule that cancellation of a replaced order must not clear its replacement's protection. Distinguish normal unfilled cancellation expiry from expiry that abandoned observed protection work.

Acceptance checks: pre-ack fills receive protection without needing replay; cancellation-before-fill works through both paths; repeated fills and immediate-fill replay do not duplicate legs; partial fills get appropriate sizes; pending work survives restart without persisting private keys; ambiguous placement is reconciled without duplicate entries.

### 4. Move protection exchange calls to a bounded worker

Split fill ingestion from attachment execution. Ingestion records and persists attachment units, then wakes a bounded worker; the WebSocket reader resumes without waiting on exchange network calls. Use the existing per-leg claiming, stable client IDs, and retry rules to prevent the live path and retry sweep from placing duplicate legs.

Use service lifecycle cancellation rather than a single WebSocket connection's context. Queue saturation must retain persisted work and schedule later processing; it must neither discard fills nor create unbounded goroutines. Wake workers promptly so ordinary protection does not wait for the 20-second retry sweep.

Acceptance checks: a blocked attachment request does not delay subsequent fill/order/account messages or reader progress; concurrency stays bounded; overflow, reconnect, retry, and shutdown preserve unfinished units; protected replay remains idempotent.

### 5. Preserve authoritative account orders and replace canonical JSON fields

For the first correction, make `HyperliquidAdapter.GetOpenOrders` return an explicit error when a supported venue fails instead of caching or declaring its partial result complete. Audit callers so that error retains last-known runtime orders and marks the snapshot stale; initial WebSocket hydration currently ignores the order-fetch error and must stop marking failed reads fresh. Cached fallback data must also disclose staleness. A later per-venue snapshot contract can refresh successful venues independently while preserving failed venues' orders, but is not required for the initial fix.

Replace canonical `orders`, `orderRevision`, and `ordersFresh` structurally in aggregate JSON, using the existing parse-and-marshal fallback as the initial implementation. Retain other payload fields and avoid emitting duplicate keys.

Acceptance checks: xyz failure cannot erase its entry or protection orders; successful recovery removes genuinely absent orders; both successful-empty and failed-empty responses are distinguished; compact and spaced aggregate messages decode to the canonical orders/revision/freshness; other account fields survive injection.

### 6. Fix snapshot ordering and refresh-worker retirement

Capture initial account snapshot time immediately before the account fetch, consistently with HTTP snapshots and `RequestAccountRefresh`. Retire a clean refresh worker by clearing its running/dirty state under the same lock as the final clean check. Ensure deferred lifecycle cleanup cannot erase the state of a newly started worker.

Acceptance checks: a held initial fetch cannot overwrite a newer event refresh; an event at the retirement boundary either causes a follow-up fetch or starts a new worker; events during an active fetch still coalesce; shutdown releases worker state safely.

## Completion criteria

Land permanent regression tests for the verified behaviors with their corresponding fixes. Run focused tests after each group, then the frontend suite/build, full Go race suite, and Go vet after integration. Keep exchange interactions mocked for this work. Steps 1–3 resolve the P1 findings; steps 4–6 complete the P2 corrections. No live trading test is required to validate these updates.
