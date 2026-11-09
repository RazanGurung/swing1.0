# Final cleanup and release verification — October 27, 2026

Completed the remaining safe consolidation, full regression tests, rebuilt-release
live acceptance and final compaction. All nine final isolated live gates pass.
See [machine-readable evidence](FINAL_CLEANUP_2026-10-27.json) for hashes and counts.

## Completed work

- **Shared desktop startup:** both launchers use `scripts/launch.mjs`, default
  to port 5001, build both components, refuse unrelated listeners and wait for
  `/readyz`. macOS restarts only a proven checkout-owned process and gives it
  time to save. Windows requires stopping an existing launcher with Ctrl+C;
  it no longer force-kills listeners found on a port.
- **Shared offline build policy:** Make and desktop startup use
  `scripts/go-task.mjs`. The required toolchain is resolved before vendor-only
  mode. Stripped, path-scrubbed output is staged and signed before publication;
  a failed build preserves the previous executable. Caches are disposable by
  default. `PEZ_GO_CACHE=shared` retains `.cache/gocache` for development, and
  compaction clears that project cache. Explicit external paths remain under
  the caller's control.
- **Static dependency cycles removed:** the old heuristic 38-module component
  included lazy imports. Parsed static ESM analysis found a 31-module component;
  the final 230-module static graph has **zero cycles**. The inventory and
  regression gate now share the same parser and report lazy imports separately.
  Ticket intents and chart-label commands use specific synchronous bindings;
  read-only TWAP status, account counts and reference-market display have
  independent modules. Existing facade exports remain available. No generic
  event bus or new package dependency was introduced.
- **Live-discovered reset-control race fixed:** the existing selector read its
  mutable value after an asynchronous import. An intervening profile update
  could restore the old selection, so the wrong mode was submitted. Capture
  the choice synchronously before importing. Both daily/manual regressions fail
  against the old handler and pass after the fix. The original live failure is
  retained; the targeted book/persistence repeat passes.

The earlier [calculation/helper cleanup](SIMPLIFICATION_2026-10-27.md) and
[broader consolidation](CODEBASE_CLEANUP_2026-10-27.md) remain implemented.
Indicator formulas, order wire/signing formats, scanner thresholds, account
ownership and request budgets were preserved. The moved TWAP-status and account
count renderer bodies are byte-identical; command dispatch remains synchronous
through account/session capture.

## Regression and build checks

| Check | Result |
| --- | --- |
| Full frontend after the reset fix | **202 suites / 1,969 tests passed** |
| Full unrestricted Go race suite | **800 top-level / 1,123 test/subtest results passed**, across 29 packages; seven packages have no tests, and the optional signing-export test skipped normally |
| Python validation | **166 tests passed** |
| Node harness/build/launcher/import-graph checks | **24 passed** |
| Go vet / staticcheck | Passed |
| Focused reset-control/service regressions | **9 passed**, including two failing-before/passing-after selector cases |
| Shared launcher | Readiness, paths with spaces, occupied-port refusal, graceful child shutdown, executable ownership classification and failed-build preservation pass on macOS |
| Windows amd64 backend cross-build | Passed; native Windows console acceptance was not run on this Mac |
| Cache experiment | One local cold/warm pair: **60.8s → 3.7s (16.6×)**, with byte-identical signed output |
| Real-browser primitive raster comparison | **23 cases passed with zero pixel difference**, including HA/Renko, pan/zoom, log/inverted scale, live updates, shared timeline slots, projection and Retina |
| Native order-book/profile repeat | **57 browser checks + 13 checkpoint + 10 restart checks passed** |

The cache result measures local build time under that run's workload, not
application throughput. Native Windows still needs an interactive acceptance
run before Windows distribution. Its stop policy follows the official
[Node signal documentation](https://nodejs.org/api/process.html#signal-events)
and [Go console-signal contract](https://pkg.go.dev/os/signal#hdr-Windows):
console Ctrl+C is retained instead of emulated process termination.

## Live acceptance

The first isolated run passed readiness, health, history, recovery, 653 browser
chart checks and all 26 scanner checks. Scanner reached 31/31 ready markets
through a six-minute observation and a real background-tab interval. Its book
stage exposed the reset-control race described above. That failed run is kept
in `live/summary.json`; it is not presented as a passing release gate.

The repaired bundle passes the separate `book-final` run, including 13 checkpoint
and 10 restart-persistence checks. The final complete `live-final` repeat passes
**all nine gates**: harness, readiness, health, history, recovery, chart, scanner,
book and unchanged artifacts. It passes **14 history checks with 360 matching
closed exchange candles, 653 chart checks, 26 scanner checks and 57 book checks**.
Scanner finishes **31/31 ready** over 34 samples, six minutes of observation and
a real 60-second background-tab interval. The initial failed run remains retained.

All runtimes use separate persistence and browser profiles without copied
credentials or bot state. No funded order acceptance is claimed.

## Release and compaction

The final `make compact` rebuild reproduces **all 237 live-run fingerprints**.
The Go executable is ad-hoc signed and its strict signature verification passes.
The release contains **70 reachable assets / 210 files / 2,093,312 logical bytes**;
all **140 gzip/Brotli variants** decode exactly. Zero obsolete bundles remain.
Across this final pass, pruning removed **138 obsolete files / 4,392,036 bytes**,
plus disposable reports and caches. The final workspace occupies about **266 MiB**
on disk, including offline dependencies and saved data. Snapshot autosaves changed
data size independently; no overall footprint reduction is inferred from that.

Current entry: `/dist/main-CK6B226R.js`; CSS: `/dist/styles-YBKAV3S4.css`.
Backend: 26,278,960 bytes; SHA-256
`00f77993706f2fe6da4f9eacfc92e2ec8895d7ab86aa58d33d132b100525bb05`.
Saved snapshot validation passes **1,009 series / 2,852,192 candles / zero errors**.
Its 24 observed gaps are observations, not classified as corruption or proof of
current exchange completeness.

Tests, source, offline npm/Go dependencies, fonts, settings, saved history and current
release assets remain. Refresh old tabs after compaction.

`PEZ_GO_CACHE=shared make build` or `PEZ_GO_CACHE=shared make test` opts into the
reusable development cache. The normal launchers retain the disposable-cache
default. Windows needs npm dependencies installed for Windows rather than
macOS-native packages copied from this folder.

Port 5001 was healthy at the start and stopped during verification. It was not
restarted by the cleanup task. The operator subsequently launched the rebuilt
release from `pez_HL321`; see the [running-release and retention follow-up](RUNNING_RELEASE_FOLLOWUP_2026-10-27.md)
for healthy feeds, fresh content/timing probes and the saved-history cap review.
The JSON evidence above retains the earlier cleanup completion checkpoint.

Raw logs, the before-source archive, source patch and comparison programs are
in `/private/tmp/pez-final-release-20261027/`. The final compact evidence records
source/release hashes, test counts, live results and cleanup totals. Earlier
failed attempts and their scope remain documented rather than overwritten.
