# Final verification and cleanup — October 3, 2026

The deep clean and subsequent live testing are complete. The corrected release
passed 1,603 frontend tests, all 630 Go race tests, 341 selected live chart checks
and 13 full-run scanner checks. **Full UI performance acceptance remains failed.**
These are historical verification results; the generated reports have now been
removed at the user's request to reduce workspace size.

## Work completed

- The [deep clean audit](DEEP_CLEAN_AUDIT_2026-10-03.md) removed 569 net lines
  across 46 files: unused imports, retired liquidation-panel wiring, dormant
  cache/model declarations and uncalled methods. Identical candle, Heikin Ashi,
  CVD and trigger-price helpers were consolidated while preserving behavior.
- Fixed a pre-existing production worker minification defect, bundled all five
  worker jobs and moved both projection models to the worker. Stale results are
  rejected and failed calculations remain retryable.
- Removed duplicate chart sizing/resize work and unchanged DOM updates. Preserved
  exact whale outputs, cached tick formatters and replaced rolling-array shifts
  with bounded cursor eviction.
- Canceled superseded prefetch work during idle, admission, transport and history
  extension. Late aborted responses cannot populate the cache; scanner hydration
  retains separate ownership. Four ownership regression cases were added.
- Corrected obsolete controls, rollover bookkeeping, prepend-aware coordinates
  and receipt-clock comparisons in the smoke harness. Performance limits were
  unchanged; at least 20 ready warm-switch samples are required.
- Rebuilt and verified the release, exercised isolated live market connections,
  and updated the project documentation. The runner cleans up its owned server,
  runtime and browser profile. Funded UI mutations were intercepted.

## Recorded verification

| Check | Result |
|---|---|
| Full frontend | 171 files / 1,603 tests passed |
| Prefetch/service follow-up | 65 tests passed |
| Complete Go race suite | 630 top-level tests / 21 packages passed, including listener tests |
| Go vet / staticcheck / Python references | Passed during deep clean; 143 Python checks |
| Import audit / helper parity | Zero unused imports across 210 production modules; 189 helper comparisons |
| Production worker / whale / rolling sums | All five worker outputs matched; 73 exact whale and 192,000 arithmetic comparisons passed |
| Release graph / compression / signing | 48 reachable assets, 470 imports, 96 identical compressed variants; backend signature valid when checked |
| Corrected live chart retest | 341 passed on the same release as the complete run |
| Full live scanner | 13 passed, including actual background/resume |
| Full live UI | 144/144 static variants; readiness and interaction/warm-switch budgets passed; heap/task/upstream-response gates failed |

The final complete run started at 03:36 UTC on October 4 (October 3 locally).
Its chart receipt-clock assertion failed despite identical derived values; the
corrected selected retest passed without changing the release. The complete
run's failed status was preserved.

The five-minute UI soak performed 5,878 actions. Heap grew 30.17%, exceeding
its 10% limit; two tasks took 52ms and 67ms, exceeding the 50ms limit. One
Hyperliquid request returned HTTP 502 with a context-deadline response.
Readiness passed, with 20 warm samples: commit p95 42.3ms and ready p95 43.2ms.
No runtime/console exceptions or candle-integrity failures occurred, and no
prefetch request started after the soak baseline. Independent scanner cache
hydration continued; the heap change alone does not establish a leak.

The read-only BTC CVD check recorded 864 exact 5m comparisons, zero mismatches
and zero fixed-window stability changes. All 72 requested 1h buckets were
not ready, so complete 1h readiness/conservation acceptance remains unverified.
Actual order placement, TP/SL firing and exhaustive funded execution remain
outside these smoke checks.

## Storage cleanup

Removed the optional `performance-results/` directory: **278 generated files,
27,276,302 logical bytes**. This includes raw logs, telemetry, CPU profiles,
report-only helpers, patches and the audit rollback snapshot. Five additional
Finder metadata files were removed. Markdown retains the work and outcomes;
the deleted raw evidence and rollback snapshot are no longer available.

Before/after SHA-256 checks confirmed **7,035 files unchanged**, including
application source, regression tests, fixtures, dependencies, vendored packages,
all frontend release assets and production data. Workspace disk use fell from
about **289 MB to 262 MB** (MiB, rounded). No application code changed during
this storage cleanup, and no new application test run was needed.
The current frontend's 48 referenced assets and 96 compressed variants also
passed integrity checks; all 238 checked local Markdown links resolve.

Earlier cleanups removed approximately 0.91 GB of disposable files and verified
904 release/data fingerprints at that stage. Previous hashed frontend assets
remain for already open pages. The server binary was already absent before this
storage cleanup; the normal release command recreates it.

New validation runs recreate report directories as needed. To rebuild and rerun:

```sh
make release
bash scripts/live_smoke.sh          # Complete gates and five-minute soak
bash scripts/live_smoke.sh chart    # Selected chart scope only
```
