# Candle refresh repair — October 26, 2026

Implements all three findings in the [refresh workload audit](CANDLE_REFRESH_AUDIT_2026-10-26.md).
The repair owner now accumulates required ranges and checks existing proof at
one shared dispatch checkpoint. Closed-history consumers retain responsibility
for requesting closed-bar finalization.

## Implementation

- `store.go` excludes closed reads from implicit forming-tail renewal. The CVD
  scanner's existing explicit new-hour hydration remains. Polling cadence,
  versioned enrichment updates and strict/visible freshness rules are retained.
- `repair.go` owns per-series repair flights and their accumulated earliest
  requested start. A typed checkpoint compares the queued goal, coverage,
  verified start/end, live freshness and gap generation after local budget
  admission and serialized HTTP-slot acquisition. A satisfied operation returns
  an explicit reuse status, without merging an empty response or advancing proof.
- Changed requirements release/refund the unused reservation before replanning.
  Expanded ranges reserve their own weight and keep the 4,500-candle chunk cap.
  Once the first chunk succeeds, response bounds and gap ownership remain fixed
  for that range; new demand is handled after the merge. A caller arriving at
  completion waits for ownership release and retries. Visible promotion retains
  cancellation and absorbs pending earlier bounds during the handoff.

This adds no timer, queue, dependency or context flag. The existing local
800-weight/minute allowance, shared IP accounting, retry ownership, serialized
background HTTP and bounded priority fairness stay in place. The checkpoint is
at the local dispatch boundary; it does not atomically lock independent writers
through later governor/transport admission or network I/O. Generation checks
still protect a gap discovered after the checkpoint.

The implementation follows the documented
[Hyperliquid response-weight contract](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/rate-limits-and-user-limits),
[Go map ownership semantics](https://pkg.go.dev/sync#Map.LoadOrStore) and
[cancellation contract](https://pkg.go.dev/context#CancelFunc). Map insertion
alone does not merge a changing range or synchronize the flight's fields;
those operations are protected by the flight mutex. Cancellation is followed
by completion notification before promoted/retrying callers take ownership.

## Controlled before/after evidence

| Reproduction | Baseline | Repaired |
| --- | --- | --- |
| Three reads with already-finalized closed history | 3 upstream requests | 0 requests |
| Queued repair independently satisfied before admission | 1 redundant request | 0 requests; unchanged proof/revision |
| Same-priority six-hour demand joins queued two-hour repair | Starts four hours too late; retains gap | One covering request; gap repaired |

The original three characterization expectations fail against a Go overlay of
this task's saved baseline. All three repaired comparisons pass in ten repeated
race runs. These are controlled results, not a measured percentage improvement
in production traffic.

Maintained regressions additionally cover admission and HTTP-slot waits,
exact unused-weight refunds, expanded reservations across response-weight
thresholds, ranges exceeding one chunk, changing gap generations, earlier
consumer demand without a new gap, in-flight follow-up, completion handoff,
cancellation, missing/narrow/old/future proof, and explicit new-hour hydration.
Twenty repeated concurrency runs pass **500 test/subtest results**, including
the existing visible-promotion regression.

## Verification and rebuilt release

| Check | Result |
| --- | --- |
| Complete frontend suite | 1,964 tests / 200 files passed |
| Complete Go race suite | 1,123 test/subtest results; 800 top-level tests / 22 packages passed |
| Go vet | Passed |
| Python validation | 166 tests passed |
| Smoke harness | 19 tests passed |
| Repeated concurrency regressions | 500 test/subtest results over 20 runs passed |

The optional `TestExportSigningParity` fixture skips without its explicit
export-path environment variable; it is unrelated to these changes. No repair
regression was skipped. The stripped server rebuilt successfully and its ad-hoc
signature verifies. Frontend output is unchanged: `/dist/main-PRAJBC6A.js`.
The rebuilt server is **26,278,960 bytes**; SHA-256:
`6de9a748d8b4af90f201dec7e57f2bf4d589dafb47b21a407b3e69cdf2d6db10`.

All **nine required live gates passed** on the rebuilt release, including
readiness, health and unchanged release/harness fingerprints. The full unit,
race, vet and Python checks above ran separately from the `live` scope.

| Live check | Result |
| --- | --- |
| Exchange history and CVD | 14 checks; 360 completed candles matched exchange OHLCV/trade counts |
| Recovery fault injection | All 8 gates passed |
| Browser chart | 653 checks; one chart instance; 632 native updates; zero rejected updates |
| Scanner foreground/background soak | 26 checks; 32/32 markets verified, zero pending at the final sample |
| Order book | 57 checks; screenshot inspected, including weekly UTC reset summary |

The smoke used port 5002 and an isolated runtime/browser without copied
credentials, bot state or DOM profiles. The task's application/browser listeners
are closed. Funded execution and an overnight soak were outside this check.

## Cleanup and activation

Removed **29 disposable files / 716,420 bytes** through the existing cleanup
targets. The import graph retains **42 assets** and has **zero obsolete bundles**;
this rebuild produced the same frontend hashes, so pruning removed none. All
**84 gzip/Brotli variants** decode exactly. Retained release/harness fingerprints
match the accepted live run after cleanup, and the signature still verifies.
Saved application data, settings, regression tests and offline dependencies remain.

The existing operator, **PID 17937 on port 5001**, was preserved throughout.
Final health/readiness pass, Hyperliquid is connected, and Bybit reports 282/282
liquidation topics with none rejected. It is still running the previous backend.
**Restart the normal launcher to activate the rebuilt backend.** This report's
controlled fetch reductions do not establish an overall production latency or
traffic improvement; shared budgets, upstream/network waits and inactive-source
preparation still apply.

[Compact machine-readable evidence](CANDLE_REFRESH_REPAIR_2026-10-26.json)
records tests, before/after counts, source/release hashes, live results, cleanup
and operator state. Raw logs, baseline overlays and the source diff are outside
the workspace in `/private/tmp/pez-refresh-repair-20261026/`.

Reproduce with `npm --prefix web run test:run`, `go test -race ./... -count=1`,
`go vet ./...`, Python and harness checks, then `make release` and:

```sh
PEZ_BROWSER_HEADLESS=1 PEZ_SMOKE_PORT=5002 PEZ_SMOKE_CDP_PORT=9264 \
PEZ_LIVE_REPORT_DIR=/tmp/pez-candle-refresh-reproduction \
bash scripts/live_smoke.sh live
```

After acceptance, run `node scripts/prune_dist.mjs --write` and
`make clean-generated-data` to remove only disposable build/test leftovers.
