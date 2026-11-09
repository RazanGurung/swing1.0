# Source and archive cleanup — October 13, 2026

The project is cleaned and rebuilt for compression while retaining a runnable
release, offline dependencies, active regression coverage and saved application
data. No ZIP was created.

## Removed and reduced

| Item | Result |
| --- | --- |
| Previous frontend release outputs | 770 obsolete hashed files / 28,208,780 bytes removed |
| Production server debugger data | Executable reduced from 38,893,536 to 26,196,768 bytes, saving 12,696,768 bytes |
| Project caches and Finder metadata | Two files / 26,586 bytes removed |
| Unreachable Go helper | Removed `protectionRequest.hasIncomplete`; no callers or tests referenced it |
| Unreferenced profiling script | Removed `scripts/architecture_audit/profile_ui.mjs`; maintained DevTools diagnostics cover this role |
| Temporary verification output | Previous verification's 13,348 files / 1,304,199,575 bytes, plus this cleanup's scratch files, removed after retaining compact evidence |

Immediately before/after `make compact`, project contents declined from
304,432,330 to 263,500,196 file bytes: **40,932,134 bytes saved** (about 41 MB).
Allocated disk usage declined from 329,969,664 to 286,863,360 bytes. These
measurements precede the small cleanup documentation/evidence additions and
describe uncompressed files, not an estimated ZIP size. Saved history continues
to change as the running application checkpoints it.

All 42 current release assets remain; `web/dist` is now 2,032,781 bytes rather
than 30,241,561. Only hashed outputs outside the current HTML/import graph were
pruned. Refresh older open browser tabs after this explicit cleanup.

## Reusable cleanup

Run `make compact` before compressing the project. It completes the production
release first, prunes previous hashed frontend outputs, then clears generated
caches/reports/backtest downloads. Ordinary `make release` still preserves older
lazy-loaded assets for open tabs. `make clean` retains its existing build-output
removal behavior; `make compact` leaves the application runnable.

`scripts/prune_dist.mjs` defaults to a dry run. It resolves the entire current
module graph before deletion, follows lazy imports, rejects missing/computed or
escaping imports, and preserves unrelated files. `make prune-dist` performs the
explicit deletion. Four meaningful checks were added to the existing build
publication test file; no new test file was added.

The production Go build uses `-ldflags="-s -w"` to omit debugger symbols/DWARF.
For native debugger work, rebuild without those flags. The smaller linked binary
has different section layout and is verified through compilation, signature
checking, regression tests and live startup/recovery; binary identity with the
previous debugger-enabled build is not asserted.

`clean-generated-data` now uses the common `clean-caches` target, including
Python bytecode caches. Cleanup no longer deletes pending production candle
snapshot temporary files, which can belong to an active atomic save.

## Reachability and validation

- Parsed all 410 frontend JavaScript files, including 219 production modules.
  Import/identifier review found no unused import bindings or uncalled local
  function candidates. Application, worker and maintained script roots reach
  every production frontend module. All ten web assets are referenced.
- Go reachability with test roots reported the removed helper before cleanup
  and zero unreachable functions afterward. Runtime-only reports also contain
  test adapters, documented reference helpers and compatibility entry points;
  these remain supported consumers rather than automatic deletion candidates.
- Reviewed 314 test files; no exact duplicate test files were found. Existing
  regression coverage remains enabled. Four new pruning assertions cover dry
  run/idempotence/lazy imports, missing imports, escaping imports and computed
  imports in the existing build-output suite.
- Complete Go race repeat: **746 top-level tests / 22 packages pass**; the
  opt-in signing exporter skips. Go vet passes.
- Build publication/pruning suite: **8 tests pass**. Application frontend source
  is unchanged, so the earlier complete **1,829-test** run remains the application
  baseline; the whole frontend suite was not rerun for this tooling cleanup.
- Offline `make compact` passes. Strict backend signature verification passes.
  All **42 frontend release asset hashes** still match the earlier verified
  release; all **84 gzip/Brotli variants** decode exactly. Final pruning dry run
  finds zero obsolete hashed outputs.
- Fresh rebuilt-release recovery smoke passes all **five gates**, including
  eight recovery checks. It verifies readiness, public-feed health, delayed
  history, rapid selection changes, socket replacement and browser recovery.
  Release fingerprints stay unchanged during the run.

The user-facing frontend compression settings remain Brotli quality 9 and gzip
level 9. Current hashes match, so this cleanup preserves their verified encoded
payloads while eliminating historical duplicates. Dependencies, licenses,
lockfiles, current assets, fonts, credentials, candle history, profile history,
settings and execution records are preserved.

[Compact cleanup evidence](COMPACT_CLEANUP_EVIDENCE_2026-10-13.json) retains
size/count measurements, reachability/test summaries, release hashes and live
results. Previous [runtime verification evidence](RUNTIME_VERIFICATION_EVIDENCE_2026-10-13.json)
also remains; its raw temporary reports were removed at the user's request.
Public-feed checks do not establish funded execution or overnight stability.
