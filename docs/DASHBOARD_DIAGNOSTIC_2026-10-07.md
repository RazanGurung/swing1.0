# Dashboard diagnostic — October 7, 2026

**Completed: all 16 isolated diagnostic gates passed.** Testing uses current
Stable Chrome **155.0.8059.39**, verified against the official manifest and
running DevTools endpoint. Performance and accessibility findings remain below.
This bounded diagnostic does not establish overnight or funded-trading acceptance.

The full run was approximately 22:51–23:17 PDT. Raw acceptance, DevTools,
CPU/timeline/heap, Lighthouse and earlier restricted-stage reports were removed
during the [October 8 compression cleanup](COMPRESSION_CLEANUP_2026-10-08.md).
The measurements below remain historical summaries. Follow-up repairs and final
results are recorded in [the repair report](DASHBOARD_REPAIR_2026-10-07.md).

## Chrome and testing changes

The setup-chrome script resolves latest Stable from Google's
[official manifest](https://googlechromelabs.github.io/chrome-for-testing/last-known-good-versions-with-downloads.json).
It downloads the official platform archive, compares the official storage MD5
checksum when supplied, records SHA-256 hashes and download provenance, and
checks the binary version. This download matched the official checksum.
The macOS testing distribution has an ad-hoc signature without sealed resources;
setup records that limitation rather than claiming Apple developer identity
verification. Chrome is managed in the workspace's ignored .tools directory.

The shared browser launcher prefers managed/installed Chrome before Opera.
Explicit missing binaries and expected-version mismatches fail. Diagnostic mode
requires exact current Chrome and cannot silently use Opera. Bounded CDP
request/event waits reject on disconnect; 12 harness regressions pass.

The new diagnostic mode combines full frontend and Go race suites, vet, Python
validators, saved-data checks, live chart/scanner/book and recovery checks, a
ten-minute DevTools baseline, multiple tabs, 4x CPU slowdown, network throttling
and controlled socket recovery. Separate profiling captures a timeline, CPU
profile, two heap snapshots, accessibility tree and screenshot. Lighthouse
**13.5.0** runs in the exact-version browser. Tool dependencies stay separate
from application dependencies.

Compatible test dependency updates repaired fresh npm audit findings:
**undici 8.11.2** and **source-map-js 1.2.2**. CVD reference tests are now included
in standard Python discovery. Saved-candle validation and four regressions were
added without modifying stored candles.

## Correctness and accuracy

| Check | Result |
|---|---|
| Frontend | **177 files / 1,639 tests passed**, 176.86 seconds |
| Complete Go race suite | **646 top-level tests passed**, 21 tested packages; no reported races |
| Optional SDK exporter | Skipped in full suite; separately exported and checked below |
| Python reference suites | **147 passed** after adding CVD discovery; parent run originally recorded 132 |
| Browser harness | **12 passed** |
| Go vet / Staticcheck 2026.2.1 | Passed |
| Release build | Frontend and backend passed using required Go 1.26.8 |
| Release/source/harness fingerprints | **1,144 recorded files match** after acceptance |
| Live chart / recovery | **341 checks / 8 gates passed** |
| Scanner / order book | **13 / 16 checks passed** |
| Saved candles | **918 series / 4,758,275 candles**, zero structural or arithmetic errors |
| Official SDK signing comparison | **33 fixtures matched**, public throwaway key, offline |
| Fresh npm audit | **Zero findings** after compatible transitive updates |
| Go source and rebuilt-binary vulnerability scans | No affected package or symbol findings |
| Go module verification / independent vendor regeneration | Passed; vendor matches exactly |

Recovery tests cover failed subscription retries without another click,
selection churn, stale socket intent rejection, downstream reconnect, delayed
history that must not overwrite a newer exchange candle, and controlled upstream
status injection. The latter injects status rather than causing an actual
exchange outage. Bybit acknowledged **280 topics**, with zero rejected.
Chart checks verify authoritative candle traffic, OHLC payload preservation,
ordering, scrollback retention, forming-price extrema and worker completion.

A separate mainnet CVD comparison (raw report removed during compression cleanup)
checked BTC and ETH over three completed-history days at 5m, 15m, 1h and 4h:
**2,469 exact matches, 11 upstream revisions, zero genuine mismatches,
zero stability differences and zero conservation violations**. The 15m
responses lacked the cache-ready marker despite matching CVD values; this does
not establish every request as a cache hit. The sampled window does not validate
every retained market or prove true trade-derived order-flow accuracy.

The snapshot has **68 observed history gaps**, listed in the saved-candle report.
They are not structural corruption. This audit did not establish the cause of
each gap or verify every historical candle against fresh exchange history.

Go scans retain the module-only
[GO-2026-5932 OpenPGP maintenance finding](https://pkg.go.dev/vuln/GO-2026-5932).
The affected OpenPGP packages are not imported by the application; do not describe
the entire module inventory as having no advisories.

## Speed and stability observations

The ten-minute baseline produced **61 visible-tab samples** with one chart root,
no invalid/duplicate/out-of-order canonical candles and no runtime or HTTP errors.
It received about **6,874 WebSocket frames** before fault scenarios, and
**7,698 overall**, across mids, BBO, order book, trades, candles and heartbeats.
Replacement socket IDs received actual market data after the controlled outage.
The throttled selection reached a ready ETH 4h chart.

| Observation | Measured result |
|---|---|
| Animation frame gaps | Median **16.7 ms**, p95 **17.6 ms**, maximum **132.4 ms** |
| Long tasks | **26**; p95 **124 ms**, maximum **146 ms** |
| Browser used JS heap | Initially **16.8 MiB**, finally **30.5 MiB**, peak **96.5 MiB** |
| Post-GC heap comparison | **37.82 → 37.53 MiB** shallow allocations; decrease of **297 KiB** |
| Profiled tab interactions | 3.83-second CPU capture, predominantly idle; traced RunTask maximum **34.9 ms** |
| Upstream subscriptions during baseline | **70**, zero recorded capacity shedding |
| Backend CPU, separate 330-second sample | Average **3.72% of one CPU core** |
| Backend resident memory, same sample | **1.76–1.84 GiB** |
| Lighthouse desktop lab | Performance **95**, accessibility **89**, best practices **100** |
| Lighthouse navigation | LCP **0.7 s**, TBT **170 ms**, interactive **2.8 s** |

Observers start at navigation, so buffered entries can precede the first ready
chart sample. Baseline excludes tracing, CPU sampling, forced GC and snapshots,
but CDP/observers and read-only backend sampling add overhead. Other applications
and the operator runtime were concurrently active on this host. The CVD mainnet
comparison began after the baseline, during the later diagnostic scenarios.
Post-GC shallow allocation comparison is not a dominator analysis or proof
against long-term leaks. Frame gaps are not feed latency; no baseline interaction
samples were recorded, so this is not a field INP assessment.

## Original follow-up findings

These describe the first diagnostic. See [the subsequent repair report](DASHBOARD_REPAIR_2026-10-07.md) for current disposition and rebuilt-release evidence.

1. **Startup candle transfer:** Lighthouse recorded 44 chart-candles requests
   totaling **15.05 MiB**, within a 15.75 MiB navigation. This is the largest
   transfer cost. Review prefetch scope, reuse and compression while preserving
   complete OHLCV/CVD history and selection recovery.
2. **Startup and occasional main-thread work:** navigation includes 3.5 seconds
   of main-thread work and 2.0 seconds of JS execution. Forced layout and baseline
   long tasks remain optimization candidates. Production source maps are disabled,
   limiting attribution of minified profile functions.
3. **Memory footprint:** the backend retains millions of candles and occupies
   roughly 1.8 GiB. The browser interaction comparison did not grow post-GC
   allocations, but an overnight soak is needed to assess long retention.
4. **Accessibility:** scanner tablist children lack the required tab role;
   13 contrast observations and 12 visible-label/accessibility-name mismatches
   were recorded; the page lacks a main landmark; the chart library's layout
   table is reported as a data table without headers. These original findings
   were subsequently repaired; see the follow-up report for final Lighthouse checks.
5. **Maintenance:** the inventory still reports a 37-module frontend cycle when
   dynamic imports are included. Passing tests do not remove coupling.
6. **Operator runtime — resolved:** the user confirmed manually stopping the
   server. The final port 5001 refusal was intentional and is not evidence of a
   crash. The isolated diagnostic did not restart the operator launcher.

Private authenticated feeds, funded-order lifecycle, real upstream outages,
system sleep/wake, UTC rollover, overnight retention and predictive calibration
remain outside this completed diagnostic. No credentials or bot state were
copied, and browser mutation routes were intercepted.

## Repeat the diagnostic

    make release
    bash scripts/live_smoke.sh diagnostic

The application/CDP defaults are isolated ports **5002/9223**; occupied ports
cause refusal. Override PEZ_SMOKE_PORT and PEZ_SMOKE_CDP_PORT if needed.
PEZ_DIAGNOSTIC_MS controls the baseline (minimum 60 seconds),
PEZ_LIVE_REPORT_DIR selects output, and PEZ_BROWSER_HEADLESS=1 enables headless
Chrome. Review both the parent acceptance summary and DevTools/Lighthouse files.
The diagnostic does not reinstate retired strict UI millisecond budgets.
