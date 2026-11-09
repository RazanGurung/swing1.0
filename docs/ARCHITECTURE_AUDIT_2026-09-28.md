# Architecture audit — 28 September 2026

**Report cleanup (September 29, 2026):** Generated `performance-results/` reports were removed. The measurements below are historical summaries; named raw artifacts are no longer available in this workspace. Source tests and audit tools remain, and future runs may recreate the report folder. Production persistence in `data/` was retained.

Status: audit complete, including both 20-minute UI runs and the actual 4h20 isolated soak. This is an audit of the existing implementation, not a production repair release.

The terminal has a coherent architecture and extensive verification, but it does **not** currently meet an unrestricted correctness, stability, or maximum-efficiency claim. The most consequential defects concern numeric order serialization, bot order ownership across cancellation/stop, stale account responses, and mutation origin enforcement. These are reproducible even though the normal test suites pass.

The existing design should be retained. Repair specific boundary contracts and state transitions first; a broad rewrite would add risk without addressing these failures more directly. The companion [repair plan](ARCHITECTURE_REPAIR_PLAN_2026-09-28.md) gives dependencies and acceptance criteria. Production source, deployed assets, keys, and the server on port 5001 were left unchanged.

## Scope and evidence

The inventory covers 291 production modules, approximately 83,798 lines, 245 test/fixture modules, and six build/dependency files. SHA-256 fingerprints and heuristic import relationships are in `source-inventory.json` (removed raw artifact). Manual review followed subsystem boundaries and the paths listed below; this is not a claim that every line or every future market condition has been exhaustively proved correct.

| Subsystem | Review focus |
|---|---|
| Bootstrap and HTTP | Listener/readiness separation, dependency construction, middleware, routes, static compression, shutdown |
| Exchange and signing | Typed actions, wire numbers, asset IDs, mainnet/testnet domains, nonce/expiry, response handling, cancellation |
| Order service and bots | Protection legs, ambiguous responses, tracked order ownership, replacement, stop, persistence/restore |
| Market transport | Single-reader/single-writer discipline, subscription reference counts/caps, reconnect/wake, event loss, account stream |
| Candle store and warm coordinator | Snapshot restoration, bounded history, REST/live merge, range proofs, priority, rate accounting, CVD enrichment |
| Frontend state and chart | Selection/account ownership, canonical candles, closed-bar indicator sources, chart updates, overlays, workers, lifecycle |
| Scanner and research journals | Repaired logic replay, proof freshness, readiness, journaling cadence, units, outcome-label availability |
| External references | Bybit liquidation semantics, ICE/NYSE/JPX calendars, TypeSafe contract |
| Dependencies and build | Locked/vendored consistency, actual binary/toolchain, advisories, third-party patch, update checker |

The isolated server uses the original backend binary, a rebuilt copy of identical frontend source, a filtered candle snapshot, a separate browser profile, and no keys. It listens on port 5002. The frontend rebuild succeeds but produces different JavaScript hashes from the deployed build; source fingerprints match and CSS hashes match. Thus browser results are source-equivalent rebuild evidence, not byte-identical deployed JavaScript evidence. The reduced candle hydration budget of 200 weight/minute is a deliberate stress condition. TypeSafe is disabled in that instance; no paid model calls or funded orders were made.

## Architecture and working contracts

```mermaid
flowchart LR
  Browser[Frontend state and render modules] --> HTTP[HTTP handlers and middleware]
  Browser <--> Stream[Downstream market and account streams]
  HTTP --> Services[Order, account, bot and journal services]
  Services --> Ports[Domain ports]
  Ports --> Exchange[Hyperliquid exchange adapter]
  HTTP --> Proxy[Info proxy and request admission]
  Proxy --> Store[Candle store and range proofs]
  Warm[Warm coordinator and repairs] --> Store
  Warm --> Proxy
  Exchange --> HL[Hyperliquid REST]
  Proxy --> HL
  Upstream[Hyperliquid and Bybit WebSockets] --> Stream
  Upstream --> Store
  Stream --> Browser
```

Useful existing practices include loopback binding, disabled trusted proxies, WebSocket origin checks, typed signing actions, separate request lanes, bounded candle histories, snapshot restore, explicit readiness, subscription reference accounting, serialized WebSocket writes, wake/reconnect recovery, authoritative/live merge rules, and closed-candle indicator inputs. These reduce real failure modes and should survive the repair work.

The primary weaknesses are at contracts between components: USD versus coin quantities, observed versus confirmed orders, account identity versus generic caches, physical candle rows versus verified ranges, and external prices versus prices on the displayed market. Global frontend state and two heuristic import cycles involving 37 modules increase coupling; no initialization failure was observed, so this is a maintenance concern rather than a demonstrated runtime fault.

## Findings

P1 means a targeted correctness/security repair should precede reliance on the affected execution behavior. P2 means meaningful correctness, availability, or resource risk. P3 means supporting observability, tooling, or maintenance work. “Confirmed” below means source plus an offline reproducer or direct browser measurement; it does not imply a funded incident occurred.

### A01 — P1: significant integer zeros removed from order wire numbers

`internal/infrastructure/exchange/hyperliquid_execution_hip3.go:15` strips trailing `0` characters even when a formatted value has no decimal point. At zero size precision, quantities 10, 20, 100, and 1000 serialize as 1, 2, 1, and 1. Integer prices can be affected too. The helper serves HIP-3 placement/close and standard or HIP-3 modify, bulk modify, trigger, and TWAP paths. Standard ordinary placement uses a different formatter and is not implicated by this reproducer. The captured metadata contains 140 zero-decimal markets.

Evidence: `TestArchitectureAuditIntegerWireZeros`, `observations-all.log` (removed raw artifact), and `zero-decimal-markets.json` (removed raw artifact). Fix only fractional trailing zeros and preserve significant integer digits. Wire-format tests must cover every affected action and valid tick/lot constraints.

### A02 — P1: bot cancellation and stop can abandon owned orders

`internal/services/bot_service.go` continues replacement after cancellation fails, then replaces its tracked IDs. Cancellation cleanup discards unconfirmed IDs after a partial result. `Stop` clears the session while an in-flight placement may still be accepted; a reproduced late accepted order ID 999 is discarded without cancellation.

This is supported by three independent mock scenarios. There is also a real adapter path: `BulkCancelOrders` skips unresolved assets, and when every asset fails resolution it can return an empty successful cancellation result without sending an exchange action. The additional adapter fixture confirms that behavior. See `observations-all.log` (removed raw artifact) and `observations-cancel-asset.log` (removed raw artifact).

Repair must preserve owned IDs until cancellation is confirmed, fail closed on unresolved assets, stop replacement after failed cancellation, and drain/reconcile in-flight placement on stop. Persist client order IDs before dispatch so an ambiguous response or restart can be reconciled. Restore also needs an explicit account/network/key-role identity contract before adopting persisted orders; a stored account must not silently override the newly selected trading identity.

### A03 — P1: old account requests can commit after a session change

`web/src/services/account-service.js` uses shared pending/cooldown/cache state without an account identity epoch. A deferred response for account A can repopulate spot balances and open orders after `clearKey` empties the wallet. Fills and leverage caches need the same identity audit; leverage caching by coin alone is insufficient across accounts.

Evidence: the deferred-response fixture in the historical account-session observation fixture (removed October 7 after maintained regression coverage), with `observations-account.log` (removed raw artifact). All REST, WebSocket, cache, and `finally` commits should compare account/network/session epoch. Account A → B and A → cleared transitions must reject stale commits without suppressing B's request.

### A04 — P1: CORS does not reject untrusted mutation origins

`internal/middleware/security.go` omits CORS response headers for a disallowed origin but still calls the handler. With the default empty token, a simple `text/plain` POST containing JSON reaches a mutation handler. CORS response visibility is not server-side mutation authorization.

The offline Gin fixture confirms handler execution. Browser local-network protections may provide an additional gate; this audit did not demonstrate a funded browser exploit. Loopback binding and WebSocket origin enforcement are useful existing protections. Reject disallowed/null origins on state-changing HTTP requests before binding or side effects, using a shared method/route policy and an explicit policy for legitimate CLI requests without Origin.

### A05 — P2: key replacement is not validated atomically

`internal/keycache/keycache.go` accepts a 64-character non-hex key despite failed ECDSA parsing. A short invalid replacement can leave the old key cached while the set-key handler reports success by checking only a nonempty cache. This can separate the UI's expected identity from the active signer.

Evidence: `observations-key-liquidation.log` (removed raw artifact). Validate hex and scalar range first, then atomically commit key/account/stream identity. Reject invalid replacement explicitly and preserve the old session consistently. Do not log key material.

### A06 — P2: CVD enrichment can treat a partially verified closed bucket as complete

`internal/infrastructure/candlecache/cvd.go` constructs a source window without carrying its verified-through range. The snapshot path tests the destination bucket's opening time against physical source extent, rather than proving the whole closed interval. The single-bucket stream path can include an untrusted final source bar.

A closed 1h bucket with only 30 minutes of verified 5m source is nevertheless enriched: snapshot delta 50 versus stream delta 60. See `observations-cvd-coverage.log` (removed raw artifact). This is a fault-injection result, not an observed live corrupted bucket. Require complete verified interval coverage for closed-bucket enrichment and share the rule across snapshot/stream paths. Sparse legitimate market closures should use verified REST range coverage, not a fixed row count. Preserve the existing disclosure that this is an OHLCV estimate of CVD.

### A07 — P2: external liquidation price provenance is lost

The Bybit parser maps SPY → `xyz:SP500` and QQQ → `xyz:XYZ100` for notional context, but emits the proxy's price as if it were the displayed index's price. An actual parser fixture emits SPY price 600 under `xyz:SP500`; the frontend cluster fixture accepts that price while the displayed index is near 6000. The event lacks a price-compatibility marker.

Bybit's `p` is a **bankruptcy price**, not a fill price; `S` describes the liquidated position side. The existing forced-order direction conversion is correct. Add venue/source symbol/price-kind/comparability fields. Retain external estimated USD notional context, but exclude incompatible proxy prices from Hyperliquid chart levels unless a validated conversion exists. Evidence: `liquidation-proxy-event.json` (removed raw artifact) and `observations-liquidation-chart.log` (removed raw artifact).

### A08 — P2: Brent follows a CME-like session instead of ICE's product hours

`internal/services/market_hours.go:130` uses America/New_York 18:00–17:00 and a CME calendar for Brent. ICE's Brent product specifies London weekday 01:00–23:00, with Sunday reopening at 23:00. The fixture marks London 22:30 closed and 23:30 open, and sets the reference close one hour early.

Evidence: `observations-market-hours.log` (removed raw artifact). Use the product's Europe/London calendar, separate Sunday reopening, and ICE-specific exceptions. Test mismatched US/UK DST weeks. Sampled NYSE and JPX cash-calendar dates matched primary documentation; that is not a universal endorsement of all venue calendars or future holidays.

### A09 — P2: affected backend dependency versions and a fail-open update checker

Source `govulncheck` reports seven called advisories. Scanning the actual deployed binary reports eight advisories with linked symbols; those counts measure different things. The binary includes Go 1.26.5. The applicable standard-library fixes are in Go 1.26.6; `golang.org/x/net` 0.52.0 has a fix in 0.55.0, and quic-go 0.59.0 has a QPACK fix in 0.59.1. The current listener uses TCP HTTP, not HTTP/3, so the QPACK dependency finding is not proof of an active HTTP/3 exposure. The binary-only html/template finding is linked-symbol evidence, not a source-call exploit proof.

`scripts/deps-check.sh` suppresses query errors and can print an all-current success message when queries fail. A controlled failing-query probe confirms exit 0. Upgrade the affected versions in a targeted release, re-vendor, rebuild, and scan the **new binary**. Failed update queries must report unknown/error rather than current. npm audit reports zero known vulnerabilities for the current frontend lockfile; that does not prove every dependency behavior is correct.

Evidence: `go-vulnerabilities.log` (removed raw artifact), `go-binary-vulnerabilities.log` (removed raw artifact), `deps-check-failure.json` (removed raw artifact), and `npm-audit.json` (removed raw artifact).

### A10 — P2: execution journal mixes USD and coin units

Order requests journal `SzUSD`, but the summary multiplies the stored size by price as though it were a coin quantity. A $100 request at $50,000 reports $5 million volume. The slippage field also represents quoted limit versus pre-trade midpoint, not a measured realized fill slippage.

Evidence: `TestArchitectureAuditExecutionJournalUnits` in `observations-all.log` (removed raw artifact). Version the schema with explicit notional USD, quantity, quoted price, and accepted/fill phases. Separate quoted and realized slippage. Do not silently reinterpret ambiguous legacy rows. Add observable write failures and bounded retention; the execution journal currently lacks the scanner journal's hard size cap.

### A11 — P3: static encoding negotiation ignores token weights

`cmd/server/static_web.go:71` uses substring matches. `br;q=0, gzip;q=1` incorrectly chooses Brotli; `x-br-disabled` also matches. Identity responses omit Accept-Encoding from Vary, and assigning Vary can overwrite an existing Origin value.

Evidence: `TestArchitectureAuditCompressionNegotiation`. Parse token/quality values, respect identity/wildcard rules, and merge Vary on all variants. Include HEAD, conditional requests, and range handling in acceptance checks.

### A12 — P2: proxy cache retains expired keys without a size bound

`cmd/server/proxy_info.go` does not remove expired entries on lookup or insertion and has no entry/byte cap. Changing funding-history timestamps create new keys indefinitely. A fixture inserts 1,000 expired entries and confirms all remain resident.

Repair with bounded entries/bytes, expiration cleanup, request coalescing, and semantic keys where safe. Preserve account identity and request freshness when normalizing keys. This is confirmed unbounded retention; it is not an attribution of all observed server memory to this cache.

### A13 — P2: chart build patch disables a global library assertion

`web/build.mjs:49` patches a specific missing-bar style case, but also turns the library-wide throwing `ensureNotNull` helper into a no-op. That broadens the change beyond the documented render issue. Exact minified-text replacements have no version/hash/replacement-count assertion and can silently stop matching after a dependency change. The development filename is included by the filter but the replacement pattern is production-specific.

Keep a narrowly scoped missing-bar fallback, restore unrelated assertions, and make unexpected patch input fail the build. The browser runs observed no chart exceptions; this finding is a confirmed risky patch contract, not evidence that the patch caused a current crash.

### A14 — P3: worker factory conflicts with CSP and heavy callers remain synchronous

The worker pool creates blob workers. With no explicit worker-src, the current self-only script policy blocks that factory in the browser probe. Active candle overlays and monthly volume profiles currently call synchronous calculators; asynchronous variants are exported but not wired into these render paths. Zero worker jobs therefore does **not** prove that active calculations repeatedly fell back after CSP failures.

Evidence: `browser-probe.json` (removed raw artifact), `web/src/chart/candle-overlay.js`, and monthly profile render code. Fix the factory policy or use a static worker URL, then profile before moving expensive jobs. Async ownership/cancellation and mathematical parity must be tested. No causal link to the measured 858.7ms interaction has been established.

### A15 — P2: measured UI budgets and scanner stress availability fail

The required 20-minute UI run completed 23,630 actions, 30 iterations, and 147/147 static action variants. It recorded zero runtime/console errors and no malformed, duplicate, or out-of-order canonical candles. It nevertheless failed its declared performance budgets:

| Measurement | Result and interpretation |
|---|---|
| Warm symbol switches | 20/20 ready; p95 commit 33ms and ready 34.9ms |
| Fills panel | p95 63.3ms, above 50ms budget |
| Mobile trade panel | maximum 858.7ms, above 100ms budget |
| Long tasks | Six tasks, 52–73ms, during the initial interaction portion |
| Post-GC browser heap | 22,961,692 → 26,825,976 bytes, +16.83%, above 10% budget; not sufficient alone to prove a leak |
| DOM/listeners | DOM decreased; 129 listeners unchanged; one document |
| Cold charts | 1m and 5m failed to become ready within 10 seconds under this stress configuration |
| HTTP | 1 of 1,216 requests failed with a bounded-context 502; 994 chart requests, mostly 202 warming |
| Controller | 909 rejected updates; canonical integrity clean; the aggregate counter does not identify the rejection cause |

See `ui-performance.md` (removed raw artifact) and the accompanying raw JSON. The harness labels the aggregate rejection count a final-integrity failure; that label alone is not proof of canonical candle corruption. A supplementary replay captured 96 rejections, all ownership guards while the chart container was 0×0 at a 380×237 viewport. The mounted monthly series correctly rejected incoming 2h bars, and normal 1600×1000 geometry plus showing the chart restored the 2h series within the two-second observation window. This supports a hidden-layout harness explanation, not a visible stale-chart defect; it does not individually trace all 909 earlier events. See `rejection-performance/ui-performance.json` (removed raw artifact).

The original 20-minute run therefore did not establish sustained visible-chart rendering performance. A repeat with explicit desktop geometry, a visible-area assertion, and the complete known mutation guard completed at 15:41 PDT. It exercised 147/147 static variants and 23,514 soak actions with zero runtime/console errors and zero failed HTTP responses. The chart had 1143×660 visible area, correct BTC/2h mounted ownership, 56 full-data updates and 2,856 point updates. Canonical malformed/duplicate/out-of-order counts remained zero.

The visible run still missed the fills-panel p95 budget (57.5ms versus 50ms), cold 1m readiness (10 seconds), and main-thread long-task budget. Mobile-trade maximum was 59.2ms, so the earlier 858.7ms outlier was not reproduced. Post-GC heap decreased from 70,811,008 to 35,900,500 bytes; listeners stayed at 189 and document count at one. These runs do not establish a persistent heap leak. One cumulative rejected update triggered every later symbol integrity check and the final check despite clean canonical data; its reason was not individually traced in this visible run. The harness should distinguish expected ownership guards during transitions from malformed data, stale visible ownership, and failed reconciliation. See `ui-performance-visible/ui-performance.json` (removed raw artifact).

The long soak initially had 16/45 fresh scanner sources. Many proofs expired under the deliberately low hydration budget; scanner readiness fell to zero before individual sources later recovered. This is availability evidence under load, not a claim that the normal production configuration has the same behavior. Pending sources were labeled provisional rather than full-ready. Recent closed-tail verification should have a bounded, observable priority over deep historical work; simply increasing the budget risks shared-IP contention.

### A16 — P2/P3: queue latency and admission accounting are incomplete

`internal/infrastructure/candlecache/budget.go` serializes callers with a mutex before starting the recorded wait duration. The histogram excludes mutex queue residence and counts computed refill durations rather than complete admission latency. Cancellation while waiting for that mutex is not immediately interruptible. Two controlled fixtures confirm both behaviors in `observations-budget-queue.log` (removed raw artifact). The existing fairness intent is sound, but the reported metric cannot bound total request queue age.

Separately, the shared info limiter charges an already-cancelled request before transport rejects it. Candle request estimation uses interval distance and can undercount an inclusive returned-row boundary; the fixture demonstrates 59 intervals potentially containing 60 rows, with reserved weight 20 versus documented row weight 21. Actual endpoint inclusivity was not established by a signed/live fixture and no observed 429 is attributed to this boundary.

Record full queue age, cancellation/timeout outcomes, admission and transport separately; check context before charging; reconcile candle response weight with actual returned rows. Preserve global IP headroom and the existing foreground/background lanes.

### A17 — P3: test fixture race and incomplete browser mutation guard

The unmodified race suite fails in the warm coordinator test fake's unsynchronized order slice. A test-only mutex overlay makes 20 repeated coordinator runs and the full race suite pass. The production source was not changed. Report the original failure rather than calling the unmodified race suite clean.

The UI harness mutation guard omits `/api/update-isolated-margin`, `/api/cancel-by-cloid`, and `/api/bulk-modify-orders`. No keys or execution were used here. Generate a complete method-aware guard from the backend route policy before reusing a harness against a funded environment.

Audit observation fixtures intentionally assert the defective current behavior. Their passing status confirms reproduction; they are **not** release acceptance tests. Invert/replace those assertions when implementing repairs.

### A18 — P3: documentation and network support contracts drift

Some documents still state 2h default charts, all warming before listen, and a single 25-second client timeout. Runtime defaults to 4h, starts the listener before readiness, and separates an overall deadline from a post-admission request timeout. An unused testnet config URL is wrong; the actual execution adapter uses the correct testnet URL. Account/fill reads currently target mainnet regardless of the accepted Mainnet field. Either explicitly support only mainnet account reads or wire and test the network contract throughout.

Key clearing versus autonomous server bot continuation also needs an explicit product contract. A server bot retaining its own signing key does not by itself prove a logout bug; implementation should state whether key clearing revokes autonomous sessions and test that chosen behavior.

## Additional contracts to harden

Protection handling treats a missing per-leg result as success at the service boundary. A short-result fixture confirms this latent port-contract weakness, but the current Hyperliquid adapter pads missing statuses with errors. Preserve that adapter behavior and make the service require explicit success.

A signed request receiving an ambiguous transport/5xx result should enter an unknown state and reconcile by client order ID before retry. The official documentation does not promise that reusing a client order ID makes every action idempotent. This review identifies the retry contract risk; it does not demonstrate duplicate funded protection orders.

Bounded nonblocking account-event delivery can drop events under saturation. Expose drops and reconcile authoritative snapshots after overflow; do not attribute an observed missing order to this path without evidence.

## Verification completed

| Check | Result |
|---|---|
| `go test ./... -count=1` | Pass |
| `go vet ./...` | Pass |
| Original targeted race run | Fail: test fake race |
| Coordinator race run with test-only synchronization | Pass, 20 repetitions |
| Full race run with the same test-only overlay | Pass |
| Frontend tests | 1,446 passed; 163 test files |
| Python validation suites | 136 passed across scanner/CVD/JEV/liquidation/whale suites |
| `go mod verify` and fresh vendor comparison | Pass |
| Frontend and Go source builds in isolation | Pass |
| Official Python SDK signature comparison | 33 cases, zero mismatches, 11 typed actions across three domain/expiry configurations |
| Known frontend vulnerability audit | Zero reported |
| Backend source and deployed binary vulnerability scans | Findings described in A09 |
| Offline behavioral observations | 18 Go observations plus two frontend observations; latent protection contract distinguished from current adapter behavior |
| 20-minute UI performance | Two runs completed; explicit visible geometry in the repeat; declared budgets fail with qualifications described above |
| 4h20 isolated soak | Completed: 520 samples; no recorded exceptions, console errors, sampling failures, canonical violations, or forming-bar inclusion violations; actual 4h boundary observed |

The SDK comparison uses the official signing implementation frozen at SHA-256 `938ec0a1f9611874b423ca946696e19a71d32d14709f521ea5d526f4398c0b85`, a public throwaway key, and local signature computation only. Signature parity does not validate every exchange rejection, asset ID, amount, nonce lifecycle, or account permission.

Full artifacts were originally under `performance-results/architecture-audit-2026-09-28/` and were removed during September 29 cleanup. The concurrent UI page and short diagnostic pages shared same-origin primary-tab coordination with the soak; that qualification is retained in the soak interpretation. Headless timing on this laptop with concurrent warming is not a universal UI latency guarantee.

## Completed long-run result

The isolated soak ran from **14:10:56 to 18:30:57 PDT** (21:10:56–01:30:57 UTC), for **15,600,862ms**. It produced 520 samples, 519 with initialized chart diagnostics. The maximum sampling interval was 30,010ms and there were no sampling gaps above the harness's 60-second threshold. It performed 17 scheduled symbol/timeframe switches.

No recorded runtime exceptions, console errors, sampling failures, canonical malformed/duplicate/out-of-order candles, ready-session selection mismatches, forming bars in closed indicator sources, or false full-ready candle eligibility occurred. The latter checks are sampled diagnostics rather than proof of every sub-frame transition or lossless exchange-event capture.

At the actual **17:00 PDT / 00:00 UTC** boundary, the selected SOXL 4h chart's last closed bar advanced from the 16:00 UTC opening to the 20:00 UTC opening. Closed indicator source counts advanced from 319 to 320, and the new 00:00 UTC forming bar remained excluded. The first post-boundary sample was at 00:00:27 UTC. This validates the observed rollover; it does not repair the separate CVD fault-injection coverage issue in A06.

Scanner availability remained poor for much of this deliberately constrained run. The first fully hydrated universe was **45/45 at 17:46:57 PDT**, 216 minutes after the soak started; 68 of 519 scanner samples had complete universe hydration. The final universe was **44/44**, with all 44 evaluation diagnostics full-ready. The universe size changed with the live liquidity filter. Eventual recovery demonstrates progress and conservative freshness labeling; a 216-minute cold/stress recovery is not acceptable evidence of prompt production readiness. Production's earlier 38/38 recovery check used different settings and is reported separately.

Audit-server goroutines rose to 299 during background work and fell to 49 in the final sample; heap allocation peaked near 950MB and ended near 585MB. Sampled RSS peaked near 1.05GB. These measurements include cache growth and concurrent diagnostic/UI activity and do not by themselves identify a leak. Final browser collection reported one document, 6,174 nodes, 183 listeners, and approximately 37MB JS heap. The production server remained healthy in read-only before/after probes, with no subscription shedding observed in its recorded counter.

The original logger's `coreReady` field incorrectly treated the readiness string as an object; use the raw evaluations and corrected summarizer. The original metrics filter also misspelled the queue-drop counter. Separate final scrapes captured the correct counter names; queue-drop/rate-limit label series were absent rather than explicitly initialized to zero. Thus the report makes no lossless-delivery claim from those absent series.

See `soak-summary.json` (removed raw artifact), `soak-final.json` (removed raw artifact), and `final screenshot` (removed raw artifact). The final preservation check found **zero changes across 542 inventoried source/test/build files**; the production binary also matches its original staged copy byte for byte. Only audit scripts, observation fixtures, reports, and artifacts were added or updated.

## Scanner follow-up and optimization readiness

The earlier [scanner follow-up](SCANNER_FOLLOWUP_2026-09-28.md) remains valid: the frozen journal contained 1,829 entries, with 304 current-revision entries across eight time buckets and 38 markets. There were 152 full-ready and 108 full-ready directional observations. Replay compared 7,904 fields with zero mismatches. Fifteen expected buckets were absent during the background period; production hydration recovered to 38/38 when active.

This is enough for implementation replay and diagnosis. It is **not enough for defensible weight/threshold optimization**: quote-path labels are missing and the requested 12/24/48/72-hour outcome windows were not mature at the cutoff. Do not mistake correlated snapshots for independent labeled outcomes. The architecture audit does not change scanner weights.

## Primary documentation reviewed

Documentation was checked against the installed implementation and actual binary rather than using latest documentation as proof that older dependencies behave identically.

- Hyperliquid: [signing](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/signing), [tick and lot size](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/tick-and-lot-size), [rate/user limits](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/rate-limits-and-user-limits), [nonces and API wallets](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/nonces-and-api-wallets), [exchange endpoint](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/exchange-endpoint), [info endpoint](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint), [asset IDs](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/asset-ids), [WebSocket subscriptions](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/websocket/subscriptions), and [official Python SDK signing source](https://github.com/hyperliquid-dex/hyperliquid-python-sdk/blob/master/hyperliquid/utils/signing.py).
- Bybit: [all-liquidation event contract](https://bybit-exchange.github.io/docs/v5/websocket/public/all-liquidation) and [connection lifecycle](https://bybit-exchange.github.io/docs/v5/ws/connect).
- Libraries/build: [Gorilla WebSocket concurrency](https://pkg.go.dev/github.com/gorilla/websocket), [Gin trusted proxies](https://gin-gonic.com/en/docs/deployment/), [Go HTTP client](https://pkg.go.dev/net/http#Client), [Lightweight Charts](https://tradingview.github.io/lightweight-charts/docs), [esbuild plugins](https://esbuild.github.io/plugins/), and [TypeSafe documentation index](https://docs.typesafe.ai/llms.txt).
- Protocol/policy: [RFC 9110 Accept-Encoding](https://www.rfc-editor.org/rfc/rfc9110.html#section-12.5.3), [Vary](https://www.rfc-editor.org/rfc/rfc9110.html#section-12.5.5), and [CSP worker-src](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Security-Policy/worker-src).
- Market hours: [ICE Brent product](https://www.ice.com/products/219), [NYSE calendars](https://www.nyse.com/markets/hours-calendars), and [JPX calendar](https://www.jpx.co.jp/english/corporate/about-jpx/calendar/).
- Go advisories: [GO-2026-6218](https://pkg.go.dev/vuln/GO-2026-6218), [GO-2026-6090](https://pkg.go.dev/vuln/GO-2026-6090), [GO-2026-6089](https://pkg.go.dev/vuln/GO-2026-6089), [GO-2026-6088](https://pkg.go.dev/vuln/GO-2026-6088), [GO-2026-5972](https://pkg.go.dev/vuln/GO-2026-5972), [GO-2026-5026](https://pkg.go.dev/vuln/GO-2026-5026), [GO-2026-5676](https://pkg.go.dev/vuln/GO-2026-5676), and [GO-2026-6091](https://pkg.go.dev/vuln/GO-2026-6091).
