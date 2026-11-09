# Smoke completion — October 5, 2026

**Status: complete.** The operator reports no issues on port 5001 and accepts
practical operation and personal long-soak verification. The unreliable strict
UI stress harness has been retired at the operator's explicit request.
Historical failures below remain recorded as measured; they are not relabeled
as automated passes. Maintained backend/chart/scanner gates passed.

The sequence previously described as running in
[the strict UI smoke repair](STRICT_UI_SMOKE_REPAIR_2026-10-04.md) finished in
`pez_HL291` at 00:02 PDT. Its final result was **failed**, solely for four
main-thread tasks above 50 ms. Backend, readiness, health, chart, scanner,
interaction latency, chart readiness, static coverage and hydrated retention
passed. The full measurements are now recorded in that repair document.

The inherited summary's `exitCode: 0` conflicts with its failed UI gate and
`status: failed`; it does not establish a pass. A disposable local runner
check forced one gate to fail and confirmed process exit **1**, summary exit
**1** and `status: failed`. The shell runner source required no change.

## Current workspace verification

Because the current backend and HTML hashes differ from the inherited report,
a fresh default `bash scripts/live_smoke.sh` was started at **06:43 PDT** in
`pez_HL292`, run `live-smoke-20261005T134330Z`. It uses isolated application
port **5002**, browser port **9223**, copied public candle history, no copied
keys or bot state, **30 interaction iterations**, and the default **300,000 ms**
retention soak. Trading mutations are intercepted fixtures; funded order/fill
acceptance is outside this smoke's results.

| Gate | Result |
|---|---|
| Complete Go race suite | 633 tests / 21 packages passed |
| Readiness / health | Passed; 60/60 startup markets ready |
| Live chart | 341 checks passed |
| UI / retention | Failed during report construction: missing `slowChartPhases` field; no final retention report |
| Scanner | 13 checks passed; 41/41 markets hydrated |
| Full smoke | Failed; process and summary both exit 1 |

Startup restored **935** cached series in **11.862 s** and populated the
current 60-market default chart admit set in **1m57s**. No production source
or release build was changed for this completion.

## UI report repair and operator verification

The fresh UI gate collected its interaction checkpoint but failed when building
long-task context: `TypeError: pageState.slowChartPhases is not iterable`.
The final page snapshot omitted the slow-phase array that the report expected.
The harness now captures `window.__PEZ_CHART_SLOW_PHASES__ || []` alongside
normal chart phases. Syntax validation passes. This changes diagnostics only;
production source, release artifacts and strict timing limits are unchanged.

The operator elected to verify the long soak personally. A final targeted UI
run `live-smoke-20261005T140212Z` uses `PEZ_SMOKE_SOAK_MS=0`; it cannot establish
retention acceptance. The short run finished with **exit 1**, readiness/health passed, and a
successfully written UI report. The report contains **500** normal chart phases,
**29** slow phases and **7** long-task context records, confirming the missing
field repair. All **144/144** static controls were exercised, with zero runtime,
console or failed read responses and zero invalid, duplicate, out-of-order or
harmful rejected chart updates. One owner-transition rejection was harmless.

Strict timing failures remain:

| Check | Measured | Limit |
|---|---|---|
| Movers p95 | 58.3 ms | 50 ms |
| Trades tab p95 | 50.7 ms | 50 ms |
| Warm symbol commit p95 | 54.6 ms | 50 ms |
| BTC 1m cold readiness | Missed 10 s; recovered automatically at 15,993.1 ms | 10 s |
| Main-thread long tasks | 7 tasks, 51–69 ms | No task above 50 ms |

Warm symbol-ready p95 was **57 ms**, within its 250 ms budget. All cold
timeframes eventually recovered. No slow sample or original deadline miss was
removed. The short report has `soak: null`; long-soak verification was handled by the operator, who reports no issues.
The previous full automated smoke remains historically **failed**.
No further latency tuning or long automated soak was performed after the
operator's direction.

The tested entry is `/dist/main-S6ISXVU3.js`. All **427** backend/release-file
fingerprints matched both fresh summaries after testing. Backend SHA-256:
`f4852c6b51f1638eca85e96cb53b5f5b46759c67d5b43fcf0b635f8c83189543`.

At **06:58 PDT**, the existing operator server at `http://127.0.0.1:5001/`
returned **HTTP 200**. `/health` reported **ok**, API healthy, market WebSocket
connected and **1,594** cached prices. `/readyz` reported ready, with all **280**
Bybit liquidation topics subscribed and no rejected topics. It remains running. The supplied operator console records **69/69** saved-list
startup markets ready, a connected market feed, **38** restored watchlist feeds,
and **280** accepted liquidation topics. It also records feed disconnects
followed by reconnection and resubscription; the operator reports no issues.

## Retired smoke tests

Removed the strict UI stress harness, its timing/interception helpers, its
harness-only timing test and two obsolete staged audit wrappers (**6 files**).
Removed the helper-only interception test while retaining production action
and signed-route inventory coverage (**3 tests passed**). Removed `perf:ui`,
`web-perf` and `web-perf-soak`, plus `ui`, `ui-profile` and `ui-cpu-profile`
runner modes. The maintained runner's `all` scope now covers Go race,
readiness, health, chart and scanner; `book` remains separately available.
This scope change is explicit and does not convert prior UI failures to passes.
Shell syntax and disposable passing/failing-gate runner checks pass.

## Cleanup

Removed **72 generated files / 45,935,813 bytes (45.94 MB)**:
inherited and current smoke/profiler reports, test caches, project Finder
metadata, obsolete temporary diagnostic scripts and abandoned crash-metadata
browser profiles. Also removed **6** retired harness/helper/test files
(**58,064 bytes**). The empty root
`node_modules` folder was removed; `web/node_modules` remains.

Fingerprint verification retained **3,984** files unchanged. The only planned
source/configuration edits are the runner, npm/Make commands, retained action
contract test and audit documentation; the six retired files are the only
source removals. The live app refreshed its candle snapshot during verification;
that production snapshot was preserved. Saved settings, trade journal, vendor,
frontend dependencies, backend binary and all published assets remain.
All **427** release fingerprints matched both fresh smoke summaries before
report removal. No isolated smoke runtime remains, and port 5001 remains
healthy. Future maintained smoke runs recreate their disposable reports.
