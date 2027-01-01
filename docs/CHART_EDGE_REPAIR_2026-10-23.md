# Historical candle continuity and CVD recovery repair — October 23, 2026

Repairs the two issues observed in the [running-server review](CHART_RUNNING_REVIEW_2026-10-23.md): a BTC 15m completed candle and traded bucket were stale/missing despite fresh verification, and SILVER/SP500 5m gaps left their current-week 4h CVD on fallback.

## Changes

- **Preserve skipped REST seams.** Before merging a disjoint REST suffix, the store records the earliest unfinished resident bucket or unqueried verification boundary. A recent tail response, including an empty sparse response, cannot clear that marker unless its range actually covers it. Covering repair finalizes the old candle and inserts missing traded buckets. Ordinary overlapping sparse verification retains its existing fast path.
- **Bound the background HTTP backlog.** Budget-lane admission now stays held through the serialized HTTP attempt. At most one normal caller and one recent-repair caller can approach the HTTP slot; hundreds of normal jobs cannot reserve tokens and queue ahead of an urgent repair. The existing shared token accounting, one background HTTP request at a time, and bounded priority fairness remain. Cancellation releases admission and refunds an unsent request exactly once.
- **Repair sources when a visible chart needs them.** Store-served charts schedule coalesced targeted repairs for covered but gapped/degraded CVD sources. Those repairs use the recent-repair lane even while an unrelated retention warm occupies the normal lane. Missing source depth still uses normal budgeted warming. The chart response remains nonblocking and withholds unsupported composite deltas until repair completes.
- **Coalesce queued backfills.** A series has one queued/in-flight backfill. Subsequent ticks retain the gap without adding duplicate queue entries. Processing rechecks current evidence, skips work already repaired by another path, and shares the targeted verification flight.
- **Check content in live acceptance.** The new `chart-history` smoke gate waits for current-week 4h CVD enrichment on BTC, ETH, HYPE, SILVER, and SP500, then compares completed 15m/1h/4h OHLCV and trade counts with the exchange. It excludes the upstream's extra leading bucket and the two most recently closed buckets. Existing browser checks continue to cover rendering, navigation, and ownership.

No chart library, frontend behavior, indicator formula, trading execution, or credential handling changed. The installed library remains lightweight-charts 5.2.1 and the frontend entry remains `/dist/main-AMWOWWKU.js`.

## Regression evidence

Four characterization families failed on the previous implementation: skipped traded/empty suffixes, recent repair behind a normal HTTP backlog, source recovery blocked by normal admission, and duplicate backfill queue entries. After repair, all pass. Additional tests cover overlapping sparse proof, canceled HTTP-slot refunds/admission cleanup, and redundant queued work. The new regressions passed ten repeated race-enabled runs.

The first full isolated run passed frontend/backend tests, candle-content
checks, 776 rendering assertions, and order book, but failed initial health
preconditions and scanner source convergence. It exposed overly broad use of
the new priority source repair during background warming. Priority renewal is
now restricted to explicit visible consumers; a regression prevents broad
warming from renewing otherwise covered shed feeds. This preserves scanner
verification capacity. Recovery/chart startup now waits up to 45 seconds for
healthy, ready, connected status, covering the ten-second health cache;
persistent degradation still fails and is regression-tested.

The final full race rerun passed **1,061 test/subtest results / 765 top-level
tests across 22 packages**, with no failures or races. Backend vet and all
**19 harness tests** passed. The unchanged frontend suite passed **1,945 tests
across 199 files**. The final isolated `live` run passed every required gate
with unchanged release/harness hashes. The initial failed run is preserved
separately from the final passing run.

## Final acceptance

| Check | Result |
| --- | --- |
| Full frontend suite | 1,945 tests / 199 files passed; frontend sources unchanged afterward |
| Final complete backend race suite | 1,061 test/subtest results / 765 top-level tests / 22 packages passed |
| Backend vet | Passed |
| Smoke harness | 19 tests passed |
| History content and CVD recovery | 14 checks passed; 360 completed candles matched the exchange; all five markets reached complete current-week 4h CVD enrichment |
| Recovery fault injection | All 8 gates passed |
| Expanded chart/HYPE browser acceptance | 777 checks passed, zero failures |
| Scanner foreground/background soak | All 26 checks passed; peak 32/33 markets verified, SUI remained explicitly pending |
| Order book | 52 checks passed |
| Final live gate/integrity summary | All 9 gates passed; tested artifacts unchanged |
| Signed server and compressed frontend | Signature valid; all 84 gzip/Brotli variants match source |

The final live invocation used `scope: live`; the full frontend and final full
backend race/vet commands ran separately. This is not a claim that the initial
`all` invocation passed. [Compact machine-readable evidence](CHART_EDGE_REPAIR_2026-10-23.json)
retains both attempts, source/release fingerprints, source-recovery observations,
and final gate details.

Current binary SHA-256:
`007565210db66c40a93d7e738315001ee292fa3c3e841aeea51ce2d6c79d2e10`.

## Cleanup and activation

Removed **817,455,413 bytes** of disposable Go/test caches, source backup copies,
and review scratch files. The current import graph has **42 assets** and no
obsolete hashed bundles to remove. Dependencies, saved application data,
current release assets, validation logs, compact evidence, and the review patch
were retained. The isolated server/browser ports were closed by the runner.

The operator's **PID 47002 on port 5001 was preserved**. Restart the normal
launcher to activate the rebuilt backend. No production restart, credentials,
bot state, or funded trading was used for acceptance.

## Operating limits

Repair still shares the upstream budget and waits for an existing HTTP call to finish. Connectivity loss, rate limits, exchange retention, and insufficient source history can delay enrichment. This does not promise fixed cold-load latency, instantaneous preparation of every timeframe, or exhaustive historical exchange parity.

## Reproduction

```sh
PATH=/Users/kevinwestlund/go/pkg/mod/golang.org/toolchain@v0.0.1-go1.26.9.darwin-arm64/bin:$PATH \
GOTOOLCHAIN=local PEZ_BROWSER_HEADLESS=1 PEZ_RENDER_COIN=HYPE \
PEZ_SMOKE_PORT=5002 PEZ_SMOKE_CDP_PORT=9257 \
PEZ_LIVE_REPORT_DIR=/private/tmp/pez-chart-edge-repair-reproduction \
bash scripts/live_smoke.sh all
```

The runner copies only the candle snapshot into an isolated runtime, uses no copied credentials or bot state, and cleans up its server, browser, and temporary runtime. Port 5001 is reserved for the operator.
