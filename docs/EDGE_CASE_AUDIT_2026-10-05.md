# Edge-case audit — October 5, 2026

**Historical pre-repair observations.** The six findings below are now repaired
and covered by ordinary regression tests. See [repair verification](RECOVERY_REPAIR_2026-10-05.md)
for the rebuilt release and its live acceptance limits. The obsolete adverse-result
fixtures were removed after conversion; this record preserves the original evidence.

The then-existing frontend suite passed, but targeted observations reproduce six defects that ordinary usage and current tests can miss. The most immediate concerns are live-candle rollback during history loading and market subscriptions becoming stuck or reverting during recovery and rapid switching.

This audit searched the current source, ran existing tests, and drove deterministic adverse interleavings. Application code, release bundles, credentials, and production persistence were not changed. The audit originally added this report and a separate observation harness; that
temporary harness has since been replaced by normal regression tests.

## Evidence and limits

| Check | Result |
| --- | --- |
| Existing frontend suite, `npm run test:run` | **175 files, 1,628 tests passed**, 188.58 seconds |
| Existing targeted backend subscription/recovery tests | **22 passed** |
| Added Go observation fixtures | **5 passed**, reproducing adverse outcomes |
| Go observation fixtures with `-race` | **5 passed**, no data-race report in these deterministic probes |
| Added frontend observation fixtures | **5 passed**, four defect observations and one coverage-gap observation |
| Full backend suite, `go test ./... -count=1` | Incomplete: six packages hit sandbox-denied local TCP listeners; other packages passed |
| Live application/browser | Not verified in this session; localhost port 5001 could not be reached |

The initial Go invocation also encountered the restricted default build-cache directory. Re-running with a writable temporary `GOCACHE` completed compilation and exposed the listener restriction. The six listener-limited packages were `cmd/server`, `internal/handlers/http`, `internal/handlers/websocket`, `internal/infrastructure/candlecache`, `internal/infrastructure/typesafe`, and `internal/services`. These are environment failures, not evidence of application failures, and do not constitute a clean full backend run.

Observation fixtures deliberately assert the adverse result. Their passing status means **reproduced**, not repaired. They were stored as `.txt` files and excluded from ordinary test discovery;
they have since been removed. Lifecycle/request ordering probes simulate valid interleavings directly; their frequency in an actual browser is unmeasured.

## Confirmed findings, in repair order

### E01 — P2: late history responses overwrite newer live candles

**Source:** [chart-candle-service.js:428](../web/src/services/chart-candle-service.js#L428), [snapshot commit:543](../web/src/services/chart-candle-service.js#L543), [background extension:333](../web/src/services/chart-candle-service.js#L333).

`fetchCandles` captures `cachedCandles` before awaiting history. When the response resolves, it merges against that earlier array and commits the result to both the cache and active chart. Live updates received in the meantime replace the current arrays, so they are absent from the captured array. The historical response also wins all same-timestamp conflicts without a freshness comparison.

**Reproduced:** While a repair was pending, a live candle opened a new minute. Resolving the older response removed that new candle from the cache and active chart. In a second probe within one bucket, a live close of **115**, trade count of **20**, and CVD delta of **14** were overwritten by an older response with close **102**, trade count **6**, and delta **3**.

**User effect:** The chart and derived indicators can jump backward during reconnect repair or history loading, even though newer exchange data already arrived. A subsequent live tick may repair the visible tail; a quiet market may leave it reverted longer. Background history extension has the same captured-base commit pattern by source inspection; that path was not separately reproduced.

**Missing test:** Existing authoritative-repair tests preserve scrollback and existing deltas, and RVWAP tests stage live updates during loading. The visible candle history path lacks equivalent live-versus-delayed-snapshot assertions.

**Repair acceptance:** Merge against current state at commit time, preserving live rows appended during the request and using an explicit freshness policy for overlapping forming buckets. Verify both a new bucket and an updated same bucket; history repair must still correct older completed rows.

### E02 — P2: a failed subscription can remain stuck while socket heartbeats continue

**Source:** [market-stream.js:196](../web/src/streams/market-stream.js#L196), [heartbeat watchdog:146](../web/src/streams/market-stream.js#L146), [market-ws.js:693](../web/src/streams/market-ws.js#L693).

The initial subscription POST has a short retry ladder. After it finally returns `false`, socket-open handling ignores that result and schedules no further subscription retry. The watchdog measures any incoming message, so backend heartbeat traffic keeps the socket alive even with no useful chart/book/trade subscription.

**Reproduced:** The subscription returned `false`; the socket received a heartbeat every ten seconds. After **120 seconds**, there was still only **one subscription attempt** and **one socket**, with no recovery scheduled. A new tab/client ID has no saved pending subscription to rescue this case. Reconnecting a known client may be rescued by the backend pending-restore grace, so this does not affect every failed POST.

**User effect:** Global mids can continue and make connectivity appear live while selected book/trade/candle feeds are missing. Recovery may depend on another focus event, selection change, or page reload.

**Missing test:** Subscription-request retries and socket liveness are tested separately; the transport mocks normally resolve a successful subscription. Exhaustion of the retry ladder with a healthy downstream socket is missing.

**Repair acceptance:** Retain unacknowledged intent and retry with bounded backoff while the current socket/selection remains valid. Cancel work on selection or socket replacement; verify recovery without focus/reload.

### E03 — P2: an older canceled selection POST can overwrite newer backend intent

**Source:** [MarketSubscribeHandler:787](../internal/handlers/websocket/market_ws.go#L787), [backend apply:459](../internal/handlers/websocket/market_ws.go#L459), [frontend generation check:665](../web/src/streams/market-ws.js#L665).

The frontend aborts superseded requests and ignores superseded responses. The backend request carries no comparable intent generation, and application does not reject canceled request contexts. A request already accepted or waiting on a lock can still commit after newer intent.

**Reproduced interleaving:** Applied the newer **BTC/2h** selection, then completed the older **ETH/1m** POST with its request context already canceled. The handler returned **200** and replaced backend intent with **ETH/1m**.

**User effect:** Under delayed/reordered handling during rapid switching, the frontend can show the new selection while the backend streams the old one. Frontend response-generation guards alone cannot restore backend ownership. This probe demonstrates the backend acceptance behavior; it does not measure real HTTP reordering frequency.

**Missing test:** The existing A→B→A test ignores stale HTTP *responses*, but its mocked fetch does not verify final backend subscriptions.

**Repair acceptance:** Bind monotonic intent generations to the relevant client/socket lifetime and reject older generations atomically with application. Check request cancellation as an additional guard. Verify final server ownership after intentionally reordered requests.

### E04 — P2: subscription application can reacquire references after client teardown

**Source:** [client lookup:414](../internal/handlers/websocket/market_ws.go#L414), [locked apply:472](../internal/handlers/websocket/market_ws.go#L472), [stream teardown:198](../internal/handlers/websocket/account_stream.go#L198).

An update captures an open client pointer before acquiring `MarketSubMu`. Teardown/replacement can then close that client and release all its references. The apply path checks for a nil pointer but does not revalidate `closed` under the client mutex before acquiring new references.

**Reproduced interleaving:** Cleared and removed a client, then completed the application step of a POST that had captured that client. Result: **zero live clients**, but **ETH trade ref = 1** and accompanying book/candle refs acquired for the closed client.

**User effect:** Repeated socket/POST races can retain upstream feeds that no live browser needs, consuming capacity and accumulating unused state. This is a lifecycle race, not a demonstrated Go data race.

**Missing test:** Replacement and pending restoration have broad coverage, including closed-client checks in pending restoration. A POST captured before teardown and applied after final cleanup is missing.

**Repair acceptance:** Revalidate lifecycle ownership within the serialized apply operation. Coordinate closure/reference release so no application can succeed after final teardown; assert zero orphan refs after the adverse interleaving.

### E05 — P2: capacity admission mishandles shared feeds and a fully occupied budget

**Source:** [capacity reclamation:483](../internal/handlers/websocket/market_ws.go#L483), [admission:586](../internal/handlers/websocket/market_ws.go#L586).

Admission adds four feeds whenever a coin is new to this client, even when those feeds already exist globally for another client. It also starts from the old global count without subtracting references that the same update will release. Separately, the active coin is always admitted, even when permanent-feed reclamation cannot free sufficient capacity.

**Reproduced shared-feed error:** At the **900-feed** operational budget, tab A already owned BTC and ETH. Tab B requested exactly those existing feeds. ETH was dropped even though accepting it would add **zero upstream feeds**.

**Reproduced budget overflow:** Four ordinary requests with distinct sets of 100 coins produced upstream counts of **405 → 808 → 899 → 906**. The fourth tab was accepted rather than rejected or accommodated by shedding eligible background feeds. This fixture uses synthetic coin names to exercise accounting; it does not send them upstream. A separately prefilled no-reclaim scenario reached **907**.

**User effect:** At high multi-tab load, a tab can lose background flow/book coverage unnecessarily, or active-chart admission can violate the manager's own budget. The 900 value is this application's operational budget; the probe does not establish the exchange's current hard limit.

**Missing test:** Current budget tests reclaim permanent warm feeds and account for an indicator candle. They do not cover shared global refs at capacity or exhaustion where all remaining refs are client-owned.

**Repair acceptance:** Calculate the exact global reference-set difference for the proposed update, including releases and shared refs. If active-chart capacity is unavailable, use an explicit admission/shedding policy while preserving the hard invariant `count <= maxMarketSubscriptions`.

### E06 — P3: repeated brief downstream connections bypass reconnect backoff

**Source:** [market-stream.js:192](../web/src/streams/market-stream.js#L192), [reconnect delay:226](../web/src/streams/market-stream.js#L226).

`onopen` resets attempts immediately. If a socket repeatedly opens and then closes before becoming useful, every close becomes the first attempt and schedules a zero-delay reconnect.

**Reproduced:** Eight OPEN/close cycles generated **nine sockets**, all with immediate reconnection. No increasing delay was required between cycles.

**User effect:** A backend/network that accepts connections but immediately drops them can cause connection/subscription churn. The supplied long-session logs do not demonstrate this storm; this is an additional short-session edge case. The upstream Go reconnect helper already uses a stable-session threshold, but the frontend market transport does not.

**Repair acceptance:** Preserve the first fast reconnect, but reset subsequent backoff only after useful data or a stable session. Test both long-session recovery and repeated brief OPEN sessions.

## Additional coverage gap tied to the supplied logs

The logs repeatedly show **upstream** reconnects while the browser's **downstream** socket remains alive. The frontend `upstream` status handler changes connectivity only; it does not request active candle repair. A probe confirmed that a down/up status pair invoked neither candle-recovery helper.

This is **not proof of corrupted history**: the backend marks series degraded and has its own verification/backfill paths. What remains unverified is end-to-end reconciliation for a quiet 2h/4h market whose existing candle and numeric CVD delta remain in the same bucket throughout a disconnect. Sleep/wake tests exercise a forced repair, but an upstream-only reconnect is a different trigger.

Add a scenario that disconnects only the exchange socket, retains the browser socket, advances source data within the same display bucket, and verifies OHLCV/CVD against the repaired backend snapshot. Include a quiet market with no immediate post-reconnect trade. Assert final data values, not just `connected` status or reapplication logs.

## Practical UX scenarios still worth exercising

- Switch coin/timeframe while recovery history is delayed; receive live ticks before the response and confirm no rollback or selection mismatch.
- Open a fresh tab during temporary subscription POST failures; confirm books/trades/candles recover without a click or reload.
- Reconnect while a selection POST is queued, then close the tab; confirm upstream refs return to the expected count.
- Use overlapping watchlists across tabs near capacity; ensure shared coins remain admitted and dropped coverage is understandable.
- Start offline or with a cold/invalid snapshot. The launcher intentionally waits indefinitely while the process remains alive; verify that its progress text explains the unavailable dependency and that stopping it remains responsive.
- Cross UTC day/week/month boundaries after sleep, including a market with sparse trades; verify closed-bar indicators and fallback/enriched CVD reconciliation.

These last scenarios are a follow-up matrix, not claims of additional reproduced defects. No funded execution was attempted.

## Current regression and live checks

The adverse-result observation harness was retired after conversion to normal
tests asserting repaired behavior. Use the current tests and isolated release
suite rather than assertions that expect broken behavior:

```sh
go test -race ./internal/handlers/websocket -run Recovery -count=1
npm --prefix web run test:run -- src/services/__tests__/candle-recovery.test.js src/streams/__tests__/market-recovery.test.js src/streams/__tests__/market-stream.test.js
node --test scripts/lib/recovery-smoke.test.mjs
make release
bash scripts/live_smoke.sh recovery
```

Go listener tests and live runs require local TCP access; the live suite also
requires exchange access and a CDP-capable browser. Updated permissions enabled
the full listener suite and live recovery/chart checks. Current scanner and
overall acceptance results are in [the repair record](RECOVERY_REPAIR_2026-10-05.md).
