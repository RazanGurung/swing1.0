# Current release verification — October 4, 2026

**October 5 status: complete.** [Fresh smoke, operator acceptance and cleanup](SMOKE_COMPLETION_2026-10-05.md) supersede the open UI gate below. The operator reports no issues on port 5001; the strict UI stress harness is retired. Measurements below remain historical.

**Later harness investigation:** [UI smoke review](UI_SMOKE_INVESTIGATION_2026-10-04.md)
records the latest 1,629-test frontend pass, 633 Go race tests, 143 Python
validators, vet and rebuilt identical release. Chart/scanner pass 341/13.
Latest hydrated UI retention passes (heap +0.38%, nodes +0.76%); every measured
chart meets ten seconds in the full run. Strict stress timings still fail and
full smoke exits 1. Public reads no longer pass through mutation interception;
a separate fresh-server miss recovered at 19.6s within the documented server
budget. No production source changed. The earlier measurements below remain
historical and were not relabeled as passing.

The current source passes the full frontend, complete Go race and Python suites.
Both release artifacts were rebuilt and checked. With refreshed Ask permissions,
the isolated live orderbook smoke passes all 16 checks and chart smoke passes
341. Scanner passes all 13 checks. The full smoke has a failed strict UI
performance gate; full live acceptance remains open. The corrected fully hydrated
UI soak passes retention budgets, but timing/readiness failures remain.

## Changes checked

- The DOM displays cumulative resting size independently for bids and asks,
  adding from the best price outward after price grouping. Totals carry across
  known gaps and stop at the deepest supplied level. Better prices outside the
  viewport still contribute after recentering or resizing.
- Live book handling queues the ladder before price-display and preview work.
  The shared frame paints the newest merged book before the flow header;
  burst integration tests verify the first scheduled frame uses the latest
  snapshot. Existing fast/deep/BBO timestamp merging remains intact.
- The build-publication test fixture now includes the worker build helper and
  asserts the intended compiler syntax error. Previously a missing helper
  could make the failure-preservation test pass for the wrong reason.

## Fresh checks

| Check | Result |
|---|---|
| Full frontend | **175 files / 1,628 tests passed** |
| Complete Go race suite | **633 top-level tests / 21 packages passed**; no listener exclusions; one optional signing exporter skipped |
| Go vet | Passed |
| Python validators | **143 passed**: scanner 66, CVD 15, Jev 40, whale 6, liquidation 16 |
| `make release` | Passed; frontend and signed backend rebuilt |
| Current import graph | **48 reachable files / 470 import edges**, no missing assets |
| Compression | **96 Brotli/gzip variants** decode exactly to their original assets |
| Backend signature | `codesign --verify --strict` passed; binary reports Go 1.26.8 |
| Fresh isolated book smoke | **16 checks passed**; readiness and health passed; 38 saved markets |
| Live chart | **341 checks passed** |
| Live UI | **144/144 static actions exercised**; runtime/HTTP/integrity checks passed; fully hydrated retention budgets passed; strict timing/readiness gate failed (details below) |
| Live scanner | **13 checks passed**; 33/33 markets hydrated; foreground/background lifecycle verified |
| Full live smoke | **Failed (exit 1): UI performance only**; Go/readiness/health/chart/scanner passed |

Current entry: **`/dist/main-5OTUPTHN.js`**.
Backend SHA-256:
`f25b63b889d1863fafbfb0451f03fae0e16ce947c4455529e6b4a24a104a88a0`.

The initial restricted Go race attempt panicked at `httptest.NewServer` in six
packages with `bind: operation not permitted`. A restricted run passed 591 tests
with 42 listener-dependent tests excluded. After the user enabled Ask and
refreshed the session, the approved full run passed all 633 tests, including
those 42 fixtures. No exclusions were used in the approved run.

Initial book attempts `live-smoke-20261005T043048Z` and
`live-smoke-20261005T043530Z` (UTC) could not bind the local port; browser checks
were not run. Refreshed permissions resolved that restriction. The approved
`live-smoke-20261005T044059Z` passed readiness, health and all 16 book checks.
With 38 saved markets, BTC received 302 book/quote messages in 30 seconds and
NEAR received 271. Receive-to-DOM p95 was **16.5 ms BTC / 16.1 ms NEAR**, with
median **8.1 / 9.3 ms**, maximum **25.7 / 19.0 ms** and zero observed long tasks.
Fast depth median intervals were **526 / 538 ms**; best quotes **90 / 93 ms**.
There were no runtime exceptions or failed HTTP responses. These measurements
cover browser receipt to DOM mutation, not exchange-to-screen latency; upstream
cadence still bounds freshness.

The approved full run is `live-smoke-20261005T044312Z`. Its complete Go race,
readiness, health, all 341 chart checks and all 13 scanner checks passed. Scanner
reached 33/33 hydrated markets and continued evaluating in a background tab.
The UI performance gate failed; full smoke exited 1 and is recorded as failed.
Trading mutations were intercepted; funded execution was not tested. Smoke
artifact fingerprints match all 145 current release hashes.

## Strict UI performance result

The normal five-minute soak retained its existing budgets. All 144 static action
variants were exercised, with no runtime exceptions, failed non-mutation HTTP
responses, harmful chart rejects, invalid candles, duplicate candles or ordering
failures. Twenty warm-switch samples passed: commit p95 **33.7 ms**, ready p95
**34.7 ms**. The three failures were:

- Post-GC heap **28,631,636 → 36,209,144 bytes**, **26.47%** growth (10% limit).
- Trade-panel maximum **111.5 ms** (100 ms limit).
- Four long tasks of **58, 51, 57 and 51 ms** (50 ms limit).

Nodes grew **0.64%**; listeners and documents were unchanged. Scanner hydration
advanced from **4/33 to 23/33** ready, while its array cache increased from
**6 entries / 19,721 rows to 24 / 56,384**. The chart selection, candle count,
indicator sources, performance-mark count and recorded-action count were stable.
This shows expected cache filling during the measurement, but does not establish
or rule out a steady-state leak. The initial full smoke remains a failed run; the successful book/chart checks
do not replace it. No threshold was relaxed. The retention interpretation was
subsequently corrected as described below.

### Harness review after the UI result

The original retention baseline was not fully hydrated: scanner history was
still loading. The harness now waits for all current scanner markets to finish
hydration before the post-GC heap baseline, with a bounded 12-minute timeout.
It records the pre-warmup hydration state and wait duration. The five-minute soak,
10% growth budget, action budgets and all observed long-task checks remain intact.
A focused approved UI rerun, `live-smoke-20261005T045940Z`, completed with
readiness/health passed and UI failed (exit 1). Its retention budgets passed.

The 111.5 ms trade-panel sample includes a deliberate two-frame wait; synchronous
click work was **0.6 ms**, also the largest synchronous trade-panel sample.
Trade-panel p95 was **44.1 ms**, within budget. This proves a delayed frame in
that measurement, not that the panel handler caused the delay. The four long
tasks are actual browser observations, two during initial actions and two during
the soak. Their source has not been attributed. These results must not be
presented as confirmed panel defects or proof of a memory leak.

The corrected run waited **360,724 ms** for hydration to reach **33/33** before
its baseline. During the same five-minute soak:

| Retention measure | Fully hydrated baseline → final | Result |
|---|---|---|
| Post-GC heap | 42,374,248 → 41,213,008 bytes (**−2.74%**) | Passed |
| Nodes | 5,985 → 5,993 (**+0.13%**) | Passed |
| Listeners | 322 → 322 | Passed |
| Documents | 1 → 1 | Passed |
| Scanner history cache | 34 entries / 89,728 rows → unchanged | Stable |

Both baseline and final scanner hydration were 33/33. This confirms that the
initial 26.47% result did not measure steady-state retention. It does not prove
that every allocation was scanner history or that no longer-term leak exists.

The corrected run still failed six strict checks: Movers p95 **68.9 ms**,
trade-panel p95 **67.6 ms**, orders-tab p95 **51.1 ms** (50 ms limits), warm-symbol
commit p95 **57.9 ms** (50 ms limit), a cold BTC 1m chart still loading after
**10,012.6 ms** (10-second limit), and observed long tasks above 50 ms. Thirteen
long tasks were recorded; three began during the fully hydrated soak (**56, 73,
52 ms**). The Movers/trade-panel/orders maximum synchronous click work was
**0.5 / 0.9 / 0.8 ms**. Frame timings include the deliberate two-frame wait and
do not isolate the responsible code. No latency threshold or failed sample was
removed. This focused UI scope starts a fresh server without the full runner's
preceding chart warmup, so its cold readiness result has a different cache
condition from the full run. Causes of the timing/readiness observations remain
unattributed; they are not confirmed application defects or harness artifacts.

The corrected run exercised all 144 static variants and had no runtime
exceptions, failed HTTP responses, chart ownership failures, invalid candles,
duplicates, ordering violations or harmful update rejections. Its release
fingerprints match the same 145 current assets. Full acceptance remains open for
the strict timing/readiness checks, while the repaired retention check passes.

## Cleanup and build growth

The size audit found about **2.5 MB** of test sources, no identical test files,
and no missing import/mock targets across all 175 frontend suites. No clearly
obsolete test suite was identified for removal.

Most build growth came from retaining hashed output after each rebuild. The
current release uses **144 files / 1,952,679 bytes**, including HTML and compressed
variants. Cleanup moved **1,236 older files / 23,620,389 bytes** out of the project,
keeping **282 files / 4,875,112 bytes** for the current release and the two recent
entry graphs `main-YHVVPRJ5.js` and `main-3EDYEMHD.js`. Current release hashes are
verified unchanged after cleanup. Pages using other historical builds should reload.

The moved assets remain recoverable at
`/private/tmp/pez-final-verification-w97eyz05/old-release-assets/`.
This reduces project size; it does not reclaim the archive's disk space.
Disposable report/cache cleanup uses `make clean-generated-data`; fresh reports
are removed after recording their outcomes here. Compact live evidence remains
outside the project with the rollback archive. Production
candle snapshots, settings, credentials, journals, dependencies, source tests,
and the server binary remain. Temporary Go verification cache is removed after
the checks finish. Compact Markdown results preserve gate outcomes when raw
reports are removed.

To repeat maintained checks, run `bash scripts/live_smoke.sh`, followed by
`bash scripts/live_smoke.sh book`. Since October 5, the default scope covers
Go race, readiness, health, chart and scanner. The retired strict UI stress
measurements above remain historical; practical UI and long-soak verification
are handled by the operator.
