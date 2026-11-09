# Architecture and dependency audit — October 3, 2026

**Report cleanup (October 3, 2026):** Generated reports, profiles, patches and audit snapshots were removed. This document preserves historical work and results; raw artifacts are no longer available. See [final verification](FINAL_VERIFICATION_2026-10-03.md).

## Result

The review found and repaired concrete response-integrity, WebSocket ownership,
backpressure, worker lifecycle, and request-cancellation defects. The visible
price projection now computes one month instead of six while preserving its
current-month output. The frontend suite completed successfully, including the
previously failing scanner fixture and projection test.

This is a completed architecture review with targeted repairs, not a proof that
every execution path is correct or that every workload runs at its theoretical
maximum speed. Browser release acceptance, the socket-dependent Go tests, and
fresh vulnerability checks remain unverified for the reasons below.

## Scope and method

The final inventory covers **294 production source modules / 85,777 lines** and
**257 test or fixture modules** across `cmd`, `internal`, `pkg`, and `web/src`.
It also fingerprints build and dependency configuration. All first-party files
were inventoried; manual review concentrated on composition, ownership,
concurrency, external contracts, execution, persistence, and measured hotspots.
Inventory coverage does not mean every line received an independent manual
proof. Third-party code was checked through pinned versions, local contracts,
compiler resolution, package documentation, and the dependency-use checks below.

The generated architecture-audit bundle recorded source/dependency inventories
and verification results. Before/after fingerprints distinguished this run from
the September audit because this workspace has no Git repository. That bundle
was subsequently removed during report cleanup.

## Architecture assessment

```mermaid
flowchart LR
    UI[Browser intents] --> API[Go HTTP and scoped WebSockets]
    API --> Services[Order / account / market / bot / Jev services]
    Services --> Ports[Exchange port and first-party signing]
    Ports --> HL[Hyperliquid]
    Services --> TS[TypeSafe]
    HL --> Feeds[Market and account feeds]
    BB[Bybit liquidation feed] --> Feeds
    Feeds --> Stores[Candle / account / price stores]
    Stores --> API
    API --> State[AppState and owned sessions]
    State --> Render[Chart and DOM renderers]
```

| Area reviewed | Assessment |
|---|---|
| Composition, middleware, exposure | Composition stays in `cmd/server`; Gin routes use the explicit API policy and exposure validation. Mainnet/xyz restrictions and token/origin policy remain enforced. |
| Execution and signing | Services use the exchange port; typed wire actions, ordered msgpack, EIP-712 signing and recorded goldens protect the signature boundary. No signing format or order retry semantics changed. |
| Bots and protection | Owner identity, durable unresolved acceptance, reconciliation by client ID, cancellation before replacement, and protection retries stay backend responsibilities. Tests do not prove funded exchange behavior. |
| Admission and recovery | Process-wide weighted HTTP transport and priority lanes coexist with bounded candle admission and a single warm coordinator. Readiness is separate from deep-history/scanner coverage. |
| Candle/CVD storage | History coverage, closed-bucket proof, persistence and retention stay backend-owned. Snapshot metadata conversion was simplified without changing the legacy format. |
| Streaming | Dedicated downstream data writers and bounded queues are appropriate. Network writes now release the client state mutex; late upstream account handshakes must match the current session generation. |
| Browser ownership | State/session tokens reject stale snapshot and account commits. `state/app-state.js` is now a leaf module; the public store API remains compatible. A larger import cycle remains. |
| Chart and research | The adapter follows the pinned v5 API. Deferred paint phases and the exact library patch remain. The opt-in projection hotspot was measured and reduced; synchronous research can still block a frame. |
| Scanner, Jev, liquidation/news context | Existing coverage, provenance and opposing-evidence semantics remain. Scanner liquidity thresholds were preserved; an outdated test fixture was corrected. Four Python validation suites passed. |

## Repaired findings

| Priority | Finding and repair | Evidence |
|---|---|---|
| High | Generic info proxy discarded response-body errors and accepted malformed object/array JSON as success. It now returns 502 and resolves shared waiters as failures before any successful cache insertion. | `cmd/server/proxy_response_test.go`: truncated read, malformed JSON, valid cached response. |
| High | Exchange info reads could return partial bytes as success. Read failures now enter the existing error/retry path and retain the original error with `%w`. | `internal/infrastructure/exchange/info_response_test.go`. Signed-action retries were untouched. |
| High | A completed user WebSocket handshake could restore an account after session clear/switch, including switch-away-and-back. A monotonic generation and context check now gate connection adoption; dialing uses `DialContext`. | `internal/handlers/websocket/user_session_epoch_test.go`: clear, ABA switch, cancellation, current generation. |
| Medium | A slow downstream write held the mutex needed by broadcasting and disconnects for up to the five-second deadline. Data writes now snapshot the connection and release the state lock before I/O. Account control pings follow the same rule. | `stream_backpressure_test.go` uses `net.Pipe`: enqueue and disconnect complete during a blocked writer; close unblocks it. |
| Medium | Worker teardown left promises and timeout fallbacks alive; failed construction leaked its blob URL; superseded jobs could perform stale fallback work. Teardown now settles jobs, clears timers, and revokes resources; every fallback checks its generation. | Twelve worker tests pass, including five additional lifecycle/failure cases. |
| Medium | Canceled background candle requests remained queued until a slot freed, and retry sleeps delayed cancellation. Waiters now leave the queue on abort; backoff timers abort and release admission promptly. | Two new API admission tests plus the existing cancellation suite. |
| Performance | The chart rendered only the current projection month but computed every eligible display month. `currentMonthOnly` restricts output-window computation while retaining the complete analogue/calibration history. Historical research callers keep their default behavior. | Exact structural equality with the previous current month; all 33 projection tests pass. Benchmark below. |
| Maintenance | `store.js` and `chart-session.js` formed a static initialization cycle. Canonical state/default declarations moved unchanged to a module with no runtime imports. | Compiler graph and full frontend suite. |
| Test/static analysis | The compression fixture had $12M OI while the classifier requires the configured liquidity floors; OI is now $60M in the fixture. Ten staticcheck findings were cleared by removing a dead method, simplifying conversion/append, and normalizing error prefixes. | Full frontend suite, Go race tests, vet and staticcheck pass. Runtime classifier thresholds unchanged. |
| Documentation | Current docs still described the old scanner volume-or-OI filter, a 2h startup chart, and superseded indicator defaults. They now match the separate $50M OI/$10M volume floors, 4h startup, enabled manual AVWAP and 7D/30D rolling VWAP defaults. | Checked against scanner policy, chart requirements and the extracted AppState defaults. |

## Dependency contracts

Every pinned dependency is represented in the retained inventories: **53 vendored
Go modules**, of which **35 are linked by the server**, and **135 npm lock entries**,
of which **85 are installed on this platform**. The installed npm tree has no
resolution errors, version mismatches, or Node engine mismatches. Missing lock
entries are optional platform packages. Local Go package documentation and npm
README fingerprints are recorded; recording a README is not an exhaustive review
of all that dependency's documented features.

The checks below cover the contracts this application uses. Go compilation
checks imported transitive APIs, and the browser build resolves npm imports.
External documentation checks use the primary sources linked beside each result.

| Dependency / service | Pinned version and contract checked |
|---|---|
| Gorilla WebSocket | **1.5.3**: one concurrent data writer; `Close` and `WriteControl` may run concurrently with other methods. This supports releasing the state mutex without introducing another data writer. [Versioned documentation](https://pkg.go.dev/github.com/gorilla/websocket@v1.5.3). |
| Gin | **1.12.0**: binding, middleware/context use, recovery, route registration and server ownership reviewed against the vendored API and [versioned source](https://github.com/gin-gonic/gin/tree/v1.12.0). |
| go-ethereum | **1.17.2**: scalar validation, public address derivation, signing/recovery and EIP-712 dependencies; recorded signing tests pass. [Crypto API](https://pkg.go.dev/github.com/ethereum/go-ethereum@v1.17.2/crypto). |
| msgpack/v5 | **5.4.1**: typed action order and encoding are signature inputs; no map/order substitutions made. [Versioned API](https://pkg.go.dev/github.com/vmihailenco/msgpack/v5@v5.4.1). |
| Prometheus client | **1.23.2**: collector registration, observer use and bounded lane/status labels. [Versioned API](https://pkg.go.dev/github.com/prometheus/client_golang@v1.23.2/prometheus). |
| Lightweight Charts | **5.2.1**: local typings are authoritative for `addSeries`, seconds-based time, snapshot/live updates, conflation restrictions, primitive rendering, resize and disposal. Production build verifies the exact patched library hash and replacement target. [Series API](https://tradingview.github.io/lightweight-charts/docs/api/interfaces/ISeriesApi). |
| esbuild | **0.28.2**: ESM splitting, hashed entries, plugin loading, metafile and production target verified by a successful build. [Build API](https://esbuild.github.io/api/). |
| Vitest | **4.1.11**: pool configuration, isolated execution and timeouts verified by the completed suite. [Pool configuration](https://vitest.dev/config/pool). |
| jsdom | **30.0.1**: Node compatibility and DOM simulation limits checked. DOM tests cannot establish actual browser paint/worker performance. [Project documentation](https://github.com/jsdom/jsdom). |
| Hyperliquid | Weighted REST accounting, candle row charges, subscription limits and heartbeat checked against [rate limits](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/rate-limits-and-user-limits) and [timeouts](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/websocket/timeouts-and-heartbeats). Signing review used [official guidance](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/signing) and the [Python SDK source](https://github.com/hyperliquid-dex/hyperliquid-python-sdk/blob/master/hyperliquid/utils/signing.py). |
| Bybit | Cursor pagination, trading instrument filtering, liquidation position-side interpretation, event timestamps and bankruptcy-price provenance checked against [instrument metadata](https://bybit-exchange.github.io/docs/v5/market/instrument) and [all-liquidation](https://bybit-exchange.github.io/docs/v5/websocket/public/all-liquidation). |
| TypeSafe | Bearer auth, `/v1/systemone`, `jev-latest`, named choice/score/noul questions and response fields checked against the current [OpenAPI 0.2.0 schema](https://api.typesafe.ai/openapi.json). The client intentionally uses string state/instructions and string rubric descriptions, which are supported subsets; no paid model request was made. |

**Freshness limits:** npm audit could not resolve `registry.npmjs.org`. Module
verification/vendor regeneration could not fetch a missing module archive through
the Go proxy. No dependencies were upgraded or regenerated. Installed/lock parity
and offline builds passed, but these do not establish a fresh clean vulnerability
scan or independent vendor reproduction. Current SDK source was fetched and 33
Go signing cases exported; replay against Python was blocked by missing
`msgpack`/`eth_account`. Existing signing goldens passed; current SDK replay is
not claimed.

## Measured performance

On Node **26.5.0**, with **4,000 synthetic 4h candles**, one warm-up per mode and
three paired samples in alternating order:

| Projection mode | Median computation |
|---|---:|
| Previous full display-window calculation (6 months) | 1,589.23 ms |
| Current chart calculation (1 month) | 306.45 ms |
| Improvement | **5.19×** |

Current-month results were structurally identical. This is a model computation
benchmark, not a browser interaction percentile or exchange-latency measurement.
The remaining synchronous work is still long enough to stall a frame. Worker
migration should preserve session cancellation and compare structured-clone cost
with saved main-thread time before acceptance.

## Validation

Environment: macOS arm64, Go **1.26.8**, Node **26.5.0**, npm **11.17.0**.

| Check | Result |
|---|---|
| Full frontend suite | **166 files / 1,566 tests passed**, 144.20 seconds. |
| Go race suite available in sandbox | **586 top-level tests passed**, 21 tested packages; no reported races. One opt-in SDK exporter skipped normally. |
| Socket-dependent Go tests | **42 excluded** after unfiltered runs failed at TCP listener creation with `EPERM`. Exact names retained; no permanent source skips added. |
| Python validation | **128 passed**: scanner 66, Jev 40, liquidation 16, whale 6. |
| `go vet`, staticcheck 2026.1 | Passed. |
| Frontend production build | Passed; final entry `/dist/main-U5VVEQ7D.js`, stylesheet `/dist/styles-47MXKBYG.css`. |
| Backend build and `make build` | Passed; root binary rebuilt, path-scrubbed and locally signed by the existing release recipe. |
| Read-only running-server observation | Existing process reported ready, healthy API/market stream, 1,440 cached prices, 281 acknowledged Bybit topics and zero rejected topics. This was the earlier running binary, not acceptance of the repaired backend. |

At this audit stage the server was not restarted. The operator later restarted
with the normal launcher, tested trading and stopped it, as recorded below. No exchange
mutation or funded execution validation was performed. A fresh isolated server,
browser smoke and soak could not run because this sandbox denies TCP listeners
and no existing browser CDP endpoint was available.

### Operator follow-up — October 3, 12:31–13:17 PDT

After the audit, the operator restarted with the normal launcher and supplied
its terminal output. The frontend entry and stylesheet match this audit's build.
The log shows 913 snapshot series restored in 11.61 seconds, all 69 startup
markets ready on 4h, 281 Bybit topics acknowledged, successful market/timeframe
switches, the initial background warm pass complete in 1m43s, and a connected
account stream. It provides live evidence of filled standard and xyz orders,
trigger-order acceptance, order modification and a successful xyz position close.
Observed filled-order API durations were 807, 833 and 1,118 ms. This is
operator-provided evidence, not an independently controlled browser soak or
complete execution acceptance run; trigger acceptance does not prove later
trigger execution or that all account UI values reconciled.

Three exceptions remain in that log: a three-second targeted xyz account-refresh
deadline during key warm-up, `/api/schedule-cancel` returning 500 at 13:17:06,
and `/api/set-leverage` returning 500 at 13:17:16 before a successful 200 about
half a second later. The handlers currently classify all service errors on these
two routes as 500, so the status alone cannot distinguish an exchange rejection,
input constraint or transport failure. Their response error text is needed for
diagnosis. No failed action was replayed during this review. The 64 permanent
candle-feed cap is expected admission behavior; it does not limit the number of
historical markets ready in the cache.

## Remaining architecture work

1. **Frontend coupling:** the compiler graph still has one strongly connected
   component of **30 static-import modules** spanning chart, render, account,
   trading and UI. The heuristic inventory reports 37 when dynamic edges are
   included. Separate render invalidation and trading intent dependencies in
   future bounded changes; full tests passing does not remove initialization risk.
2. **Research responsiveness:** current-month projection still takes about
   306 ms on this fixture. Preserve exact outputs while evaluating dedicated
   worker execution and cache reuse; do not describe the whole UI as maximally fast.
3. **Startup shutdown — repaired in the final update:** signals are installed
   before metadata/hydration; canceled startup follows deferred cleanup, only
   started feeds are stopped, and bot/HTTP drain retains its live app context.
   Shutdown-order regressions pass. End-to-end signal timing remains unverified.
4. **Build availability — repaired in the final update:** compilation and
   compression use staging; hashed assets publish before atomic HTML replacement.
   Failed-compilation and failed-publication regressions preserve the served
   shell. Previous hashed files remain available for open-page lazy imports.
5. **Acceptance gates:** rerun the unrestricted Go suite, fresh dependency
   security/vendor checks, isolated browser interaction/soak, and the existing
   execution runbook before calling the rebuilt release fully verified.

The first two are the largest remaining structural/performance opportunities.
Startup and build defects were repaired after this audit. Acceptance gates and
the earlier predictive-calibration limits remain explicit. See the
[final update](FINAL_UPDATE_2026-10-03.md) for the latest 1,587 frontend / 590 Go
results, final operator close, cash-send evidence and cleanup.
