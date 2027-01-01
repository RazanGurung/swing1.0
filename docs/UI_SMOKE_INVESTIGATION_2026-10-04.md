# UI smoke investigation — October 4, 2026

The investigation found smoke-harness defects and a cold-readiness target that
is shorter than the documented server request budget. No production source was
changed. Strict latency targets remain enforced; a functional recovery is not
silently converted into a ten-second pass.

## Confirmed harness issues

The UI harness enabled DevTools interception for every `/api/*` request, then
continued public reads through a Node callback. That adds driver scheduling to
chart transport and subscription measurements. Interception now comes directly
from the shared mutation-route inventory, with exact-route and escaped query
patterns. Public reads go directly to the application; the handler still checks
method and path before fulfilling mutation fixtures. A regression covers all
mutation routes, query strings, sibling routes, public reads and other origins.

A cold timeframe that missed ten seconds was immediately replaced by the next
selection, aborting its request. That verifies the strict target but cannot
verify eventual recovery. The harness now retains the original failed sample
and observes the same selection for up to the server's two-minute budget.
It records deadline state, recovered state, candle count, request duration,
response timing and store-hit headers. The report separates ten-second target
attainment from functional timeframe recovery. CPU and browser timeline traces
are opt-in; profiler runs remain diagnostic.

The frontend suite also exposed an unrelated test-fixture teardown race:
`app-runtime.test.js` loaded the real layout/chart module graph after jsdom
teardown when resize work ran. That orchestration test now mocks the layout
scheduler, whose behavior is covered by its own suites. The focused twelve
tests passed after the correction. The first full suite had all 1,629 tests
passing but exited 1 for the unhandled teardown rejection; it is not recorded
as a successful run.

## Measurements before the interception correction

A fresh-server diagnostic reproduced the BTC 1m ten-second miss. Holding the
selection showed automatic recovery at **19,636 ms**, with correct BTC/1m
ownership and **5,000 candles**, without another click. Its visible request
returned HTTP 200 after **19,058 ms**; DevTools reported about **370 ms** before
send and **19,056 ms** to response headers. It did not fail permanently or
produce a runtime/HTTP error. The request delay is mainly before response
headers, not frontend candle rendering. That measurement does not distinguish
server admission from upstream RTT, or prove that interception explains the
entire delay.

The server deliberately allows a two-minute parent budget and a 25-second
upstream RTT after rate-limit admission. Thus the smoke's ten-second target is
an aggressive performance objective, not the server's failure contract. See
[CANDLE_WARMUP_RATIONALE.md](CANDLE_WARMUP_RATIONALE.md).

The test's two-frame no-action control measured **33.3 ms median / 34.3 ms p95**.
The same run passed every local interaction budget (Movers **37.3 ms** p95,
Trade **40.2 ms**); the earlier profiled run measured Trade **52.8 ms** p95.
Two-frame wall time includes frame scheduling, chart redraw and layout work;
sub-millisecond synchronous handlers do not establish a slow panel handler.
CPU/timeline diagnostics show chart canvas drawing, scale lookup, layout and
indicator work around observed long tasks. The profiler itself adds overhead.
Observed long tasks are real measurements; they are not all dismissed as
harness artifacts. Practical responsiveness and strict zero-long-task acceptance
remain separate.

## Final verification

The rebuilt production release used **`main-5OTUPTHN.js`** and the unchanged
backend SHA-256
`f25b63b889d1863fafbfb0451f03fae0e16ce947c4455529e6b4a24a104a88a0`.
No application or chart algorithm source changed.

| Check | Result |
|---|---|
| Frontend after fixture repair | **175 files / 1,629 tests passed**, no unhandled errors |
| Complete Go race suite | **633 top-level tests / 21 packages passed**, one optional signing exporter skipped |
| Go vet | Passed using Go 1.26.8 and an ephemeral cache |
| Python validators | **143 passed**: scanner 66, CVD 15, Jev 40, whale 6, liquidation 16 |
| Release | `make release` passed; signature valid; **48 reachable files / 470 edges / 96 matching compressed variants** |
| Live chart / scanner | **341 / 13 checks passed** |
| UI correctness | **144/144 variants**, no runtime exceptions, failed HTTP responses, ownership or candle-integrity failures |
| UI readiness | Every measured target passed ten seconds in the full run; BTC 1m **4,166 ms** |
| Five-minute retention | Passed with **33/33** markets hydrated; heap **+0.38%**, nodes **+0.76%**, listeners/documents flat |
| Strict UI timing | Failed; full smoke exited **1** |

The unprofiled full run is `/private/tmp/pez-ui-investigation-final`.
Scanner hydration took **317,652 ms** before the heap baseline. Post-GC heap
was **40,863,688 → 41,018,628 bytes**; nodes **6,019 → 6,065**;
listeners **334 → 334**, documents **1 → 1**.

Remaining strict failures were Movers p95 **60.6 ms**, Watchlist picker
**61 ms**, mobile Chart **53.5 ms**, warm symbol commit **65.3 ms** (50 ms
limits), and observed long tasks above 50 ms. Warm symbol ready p95 was
**67.6 ms**, within its 250 ms budget. The no-action frame control itself had
p95 **43 ms** and maximum **52.5 ms**, demonstrating scheduler variability
without a UI action. Its latency is recorded, never subtracted from samples.
All 34 long-task observations occurred before the fully hydrated soak;
none began during the five-minute steady soak. Some occurred during exhaustive
control churn. These are stress/performance observations, not a reproduced
functional defect. The full runner's preceding chart warmup differs from a
fresh-server UI-only run, so the 4.17-second result does not erase the earlier
19.6-second cold result. Unit verification overlapped part of the full run's
initial actions; this shared-host run is not an isolated hardware benchmark.

A further attempt to separate limiter admission from upstream RTT used an
unpublished binary built through a temporary Go overlay. The sandbox denied
that binary DNS and the local listener (`bind: operation not permitted`), so
browser checks were **not run**. This blocked diagnostic supplies no application
latency evidence. Production source/binary were untouched, the temporary runner
change was restored, and the overlay/binary were removed. The exact split of
the earlier server wait remains unverified; no limiter defect is claimed.

## Cleanup and acceptance scope

Disposable smoke/profiler output, the temporary diagnostic binary/overlay,
verification cache, Vitest cache and generated Python reports/caches were
removed after preserving these results. Compact evidence remains at
`/private/tmp/pez-ui-investigation-evidence.json`; original harness backups
remain outside the project. Cleanup removed **445,620,457 bytes** of temporary verification artifacts;
**295 release/data files** were hash-checked unchanged, including production
data timestamps. The final packaging check found the server binary absent after
the smoke runs; its cause was not established. A final `make release` restored
it, signature verification passed, and all **145 current release hashes** match
the artifacts tested by the full live run. Dependencies and regression tests remain.

The evidence supports correcting the harness and treating cold recovery
separately from ambitious timing targets. It does **not** establish that every
historical timing miss was a test artifact. Application functional checks pass;
strict stress-timing acceptance remains open, with the original budgets intact.

