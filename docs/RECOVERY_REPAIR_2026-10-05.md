# Recovery repairs — October 5, 2026

The six reproduced [audit defects](EDGE_CASE_AUDIT_2026-10-05.md) are repaired,
along with upstream candle renewal and the warm/budget dependencies exposed by
live testing. The production release is rebuilt and signed. Full frontend and
Go race tests, vet, and the finished isolated live suite pass. The final suite
records eight required gates passed, exit 0, and unchanged release/harness files.

## Resulting behavior

| Audit finding | Repair and regression coverage |
|---|---|
| E01: delayed history rolls back live candles | Initial and background history commits merge current cache/canonical state. In-flight live rows survive unless response trade/volume counters prove newer data. Four tests cover a new bucket, same-bucket OHLCV/CVD, a newer snapshot and background extension. Older completed rows still accept authoritative repair. |
| E02: subscription failure sticks behind healthy heartbeats | Exhausted POST ladders retain current intent and schedule bounded retries at 1/2/5/10 seconds. New selection/socket ownership cancels obsolete timers. Three tests cover recovery without focus/reload, epoch cancellation and newer selection. |
| E03: old POST overwrites newer selection | Per-socket session IDs and monotonic generations are validated atomically by the backend, with canceled contexts rejected. Older sessions/generations and different intent under the same generation return 409; identical retries remain idempotent, including shed membership. |
| E04: teardown reacquires orphan references | Closure precedes final reference cleanup. Serialized application revalidates closed state and cannot reacquire references for a captured dead client. |
| E05: capacity miscounts shared feeds or exceeds 900 | Admission projects global membership after the proposed replacement, including shared refs and final releases. Dormant permanent candles yield first; an impossible active request returns 429 without committing client intent. Five-client tests retain the hard budget. |
| E06: brief OPEN sessions defeat backoff | First reconnect stays fast. Subsequent attempts retain pacing until useful live data or a 30-second session proves stability. |
| Upstream-only recovery coverage gap | A downstream upstream-status down/up transition forces one authoritative active-candle repair within the same display bucket, while preserving the browser socket. |

The permitted live run also exposed a seventh defect: coverage-ready restored
series with expired/degraded tails entered full-lookback warms, holding the same
per-series flight required by scanner suffix verification. A warm now verifies
only the uncertain suffix when existing coverage and a verification boundary
are known. It overlaps the previous closed bucket and any older gap, and preserves
the retained history. Missing history or
unknown verification still requires a full fetch. A four-case regression and
the complete candle-cache race suite pass. Final scanner acceptance passes with
the original four-minute/90% threshold.

A further accounting defect was confirmed by regression: interactive candle
passthroughs reserved estimated response weight but did not refund unused weight
for sparse/empty responses, while background fetches and the process transport
already reconciled actual size. The candle budget now settles each response
exactly once, pays oversized replies fully, and retains conservative reservation
when the outcome/body is unknown. An HTTP integration test proves an empty
600-day request no longer delays the next real repair. Race checks for server
and candle cache plus vet and final live acceptance pass.

Live runs also exposed competition inside the priority admission lane: broad
startup/display warms with short suffixes could precede scanner verification.
Those warms now use normal admission even when short. Targeted verification
and recent gap repairs retain bounded priority and use the same shared tokens.
A regression proves scanner fetching proceeds while broad warm admission is
occupied. A further trace showed startup readiness itself enqueued speculative
tail repairs across the dependency universe. Covered gap-free histories now
return ready without that burst; reads and hydrate probes still repair tails,
and missing history/gaps still block admission. A regression pins both history
readiness and demand-triggered proof renewal. The candle-cache race suite passes.

The final queue review reproduced a separate dependency case: cached scanner
history was sufficient for its requested 600 days, while a larger retention
warm owned the same series flight. One coalesced targeted tail verification
may now accompany that depth warm, using the same tokens and serialized HTTP
semaphore. A race regression proves fresh proof arrives while the depth lane
remains occupied; concurrent probes still issue only one verification fetch.
A tail repair that owns the primary flight still honors later deepen requests.
The complete Go race suite and vet pass after this change.

A final live chart failure exposed a harness quantization error, not a moved
viewport: logical `from` stayed at 3307 versus 3306.9999999999995, with unchanged
history, but Lightweight Charts 5.2.1 floors that bound and reported the prior
candle timestamp. The installed typings and development source confirm this
behavior. A pure helper now accepts only epsilon-size logical movement that
explains a single adjacent timestamp with unchanged history. Two regressions
pin the observed case and reject real pan, zoom, changed history and unexplained
time jumps. Existing 0.5-bar logical and exact-time checks otherwise remain.

Production changes are in the candle store, chart candle service, market stream/subscription
modules and backend WebSocket lifecycle/admission manager. No trading rules or
funded order actions were changed or exercised.

## Verification

| Check | Current result |
|---|---|
| Full frontend, `npm run test:run` | **177 files / 1,637 tests passed**, fresh final run 138.18 seconds |
| New backend regressions | **13 passed**: seven WebSocket and six candle-cache/proxy tests, including race checks |
| Complete Go race suite | **646 top-level tests / 21 packages passed**; no listener exclusions; one optional signing exporter skipped |
| Initial restricted Go run | Historical 597 passes; 42 listener-dependent tests excluded and two skips; superseded by the complete pass |
| `go vet ./...` | Passed |
| Recovery smoke harness self-tests | **6 passed**: resize rounding versus actual viewport movement; omitted/duplicate/failed gates and late errors cannot pass, URL isolation, method-aware mutation interception, candle timestamp/counter comparison |
| Smoke JS/shell syntax | Passed |
| `make release` | Passed; frontend bundled and backend rebuilt/signed |
| Backend signature | `codesign --verify --strict hyperliquid-server` passed |
| Isolated readiness / health | Passed on port 5002 |
| Live recovery | **All 8 required gates passed**, zero unexpected runtime/HTTP/mutation errors |
| Live chart | **341 checks passed** |
| Live scanner | **13 checks passed**; 42/42 qualified sources verified, 90% reached after 165.16 seconds |
| Live book | **16 checks passed**, saved 38-market watchlist; receive-to-DOM p95 BTC 16.2 ms / NEAR 15.4 ms |
| Final runner | **All eight required live/harness/integrity gates passed**, exit 0; scope `live` |
| Summary integrity self-checks | Three passed: unchanged fingerprints, changed fingerprints and missing gates |
| Funded execution / actual sleep / UTC rollover | Not tested in this repair |

The original full Go command compiled successfully but local listener creation
was denied in `cmd/server`, `internal/handlers/http`,
`internal/handlers/websocket`, `internal/infrastructure/candlecache`,
`internal/infrastructure/typesafe` and `internal/services`. A temporary skip
list was derived from listener-creating tests and their helper callers; no
source test was disabled. Updated permissions then enabled the complete race
suite with no exclusions. That fresh 646-test pass supersedes the restricted run.

The full Go command passed again after the final retention-flight change. The
647-test inventory includes 646 passes and one optional signing-exporter skip.
Frontend source remained unchanged after its 177-file/1,637-test pass. The final
`live` invocation does not repeat unit commands; default `all` runs both full
unit suites plus every live gate. Results above combine those explicit scopes.

The frontend run emits an existing jsdom `Window.confirm` not-implemented
warning; it has no failed tests. Staticcheck, Python validators and dependency
security checks were not rerun for these targeted repairs.

## Rebuilt artifacts

- Entry: `/dist/main-QGH3B346.js`.
- Stylesheet: `/dist/styles-OR5GP74Q.css`.
- Backend SHA-256: `0fcf8530c4b44a0e4e5519416dc981b382132b9d0b8047e624b733793114c850`.
- Entry SHA-256: `391207b86d63e197b72d9b96c10f58a162ad974eda368ebed091b97cc1796de7`.

The server serves `web/dist`. The rebuilt files are ready for the normal
launcher; no restart or health claim is made for an existing operator process.
Previous hashed assets remain available to already-open pages.

## New live recovery suite

```sh
make release
node --test scripts/lib/recovery-smoke.test.mjs scripts/lib/chart-smoke.test.mjs
bash scripts/live_smoke.sh recovery
# Complete frontend + Go race + all live checks:
bash scripts/live_smoke.sh all
# All live checks after unit checks and rebuild:
bash scripts/live_smoke.sh live
```

The new `scripts/recovery_live_smoke.mjs` requires eight gates: rebuilt backend
readiness; ordered intent/session replacement/teardown/capacity; recovery after
three deliberately failed subscription attempts; rapid selection churn;
upstream-status candle repair; a held historical response racing a newer real
BTC 1m candle; downstream reconnect restoring selection/book; and absence of
unexpected runtime, HTTP or mutation errors. Missing, duplicate or failed gates
cannot produce a pass; late errors also fail the summary. The enclosing runner
also requires readiness/health, six harness tests, chart, scanner, book, and
unchanged release/harness fingerprints. Its direct summary checks prove a
changed fingerprint or omitted gate produces a failed result even if the
provided process status was zero.

The runner uses a separate port, temporary persistence and browser profile,
and copies no keys or bot state. Port 5001 and remote targets are refused.
Mutation interception reads the canonical method-aware API policy, preserving
GET reads. Artificial 503s and upstream status messages are explicit controlled
stimuli, not real exchange disconnections. Subsequent data is live. Actual
sleep/quiet-market rollover and funded execution require separate acceptance.
Cleanup closes only resources created by the suite. Required gates that cannot
run are marked `not-run`, and startup/prerequisite failure exits nonzero.

### Earlier failures and final permitted verification

The initial default-sandbox attempt could not bind port 5002 or resolve the
exchange. After the user changed permissions, complete listener tests and live
checks became available. No browser acceptance is claimed for the blocked run.

Early permitted runs passed recovery/chart but missed scanner readiness at
27/43, 28/43, 31/43 and 32/43. Those failures exposed restored suffix warming,
response-weight settlement, broad repair admission and the startup tail burst.
After those fixes, scanner passed with all 42 qualified markets verified. The
qualified count is market-data dependent; liquidity floors and acceptance
thresholds were retained. A further regression repaired proof renewal while a
deeper retention warm is queued. The final scanner reached 90% at **165.16s**
and **42/42** by its last sample, within the unchanged four-minute test.

An earlier invocation printed a shell footer error after the runner was edited
while executing, although cleanup later recorded exit 0. That invocation is
excluded from final acceptance. Pre/post fingerprints now invalidate acceptance
when tested artifacts or harness files change during execution. A subsequent
chart run failed only resize endpoint quantization; the pinned-library helper
and two regression tests correct that false failure while rejecting real
viewport movement. The final finished-source run passes all **341** chart checks.

Final run: **`live-smoke-20261006T013712Z`**, scope **`live`**, exit **0**.
All eight required gates, including artifact integrity, passed on the rebuilt
backend and bundled frontend. The unit suites ran separately as stated above.

Recovery used three injected POST failures, four attempts and one browser
socket before healing. Stale intent returned 409; probe references returned to
baseline **66**. The browser settled on **BTC 1m / 5,000 candles** with ordered,
duplicate-free canonical data. Upstream-status repair kept its browser socket
and requested real history. A newer real candle with **116 trades / 2.4087
volume** survived the delayed response with zero sampled regressions.
Downstream replacement restored BTC 1m and a live book. Unexpected recovery
runtime, HTTP and mutation errors: **zero**. Scanner page exceptions: **zero**.

The book test used the saved **38-market** watchlist and passed all **16**
checks, including live fast depth, best quotes, deeper snapshots and foreground
rendering. Receive-to-DOM p95: **16.2 ms BTC / 15.4 ms NEAR**.

## Cleanup and documentation

The obsolete `scripts/edgecase_audit` adverse-result fixtures were removed
after conversion to normal regression tests. Task-specific Go caches, temporary
probe/source staging, Vitest caches/local-storage files and generated failed
smoke reports were removed after their outcomes were recorded here.
Cleanup removed approximately **1.56 GB** of disposable files. Normal
regression tests and the new smoke suite are retained. Production persistence,
credentials, dependencies, vendor files and current/recent release graphs are
preserved. The final cleanup removed an additional **99 files / 19,448,635 bytes**
from eight task report directories and the Vitest cache. All captured release
and harness fingerprints remain unchanged after deletion. The smoke runner
cleaned its temporary runtime and owned browser resources on exit.

README, project status/history, docs index, API, architecture, chart runtime,
live runbook and audit notes now describe the new behavior and distinguish the
previous release's passes and the initial environment block from current live
verification. Future smoke runs recreate their reports under `performance-results/live-smoke-<timestamp>/`;
review them before `make clean-reports`.
