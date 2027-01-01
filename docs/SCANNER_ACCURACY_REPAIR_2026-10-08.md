# Scanner accuracy audit and repair — October 8, 2026

Three reproduced edge cases are repaired. Architecture, settings, qualification
floors, factor weights, ranking rules and freshness thresholds are unchanged.
Revision: `2026-10-08-source-accuracy`.

## Reproduced defects and changes

| Defect | Repair | Regression evidence |
|---|---|---|
| Repeated HTTP responses renewed the apparent age of cached asset metadata. Fresh native reads could carry old xyz rows indefinitely. The exchange adapter also returned its cached contexts without an error when upstream reads failed. | Stamp contexts at a successful upstream observation, preserve that stamp through adapter and service fallbacks, expose `asOfMs`, and use it for browser freshness. Service fallback rows expire individually after the existing ten-minute limit; scanner eligibility retains its existing five-minute limit. | Native and xyz failed reads, repeated partial/full failures, expired xyz rows, successful recovery, invalid/future timestamps, and browser exclusion/re-entry. |
| Monthly-only anchored VWAP support fell through to the raw 7D label. With missing 7D history, formatting a null distance threw and aborted the universe evaluation. | Add explicit monthly trigger and guidance branches to JavaScript and the Python reference. | Monthly support with both unrelated and absent 7D VWAP; a verified sparse source that reaches the universe classifier; cross-language output parity. |
| Derived-indicator cache signatures ignored `cvdDelta` and candles older than the last 540 rows, although cached weekly CVD and anchored VWAP consumed them. | Compare the full canonical candle history, including delta enrichment, to invalidate the existing cache immediately after corrections. | Delta-only correction changes weekly CVD/direction immediately; an in-place older-history correction updates yearly anchored VWAP. |

`asOfMs` is the backend's time of a successful upstream context observation,
not an exchange trade timestamp or the browser's HTTP receipt time. Invalid
explicit stamps remain unknown (`0`). Older rich payloads without the field
retain receipt-time compatibility; string-only updates retain their previous
metadata age. The production exchange adapter now always supplies the stamp
for valid contexts, including its cached failure returns.

Before the fixes, the new frontend cases produced 12 failures. After the fixes,
all 71 tests in the two affected frontend files passed. Maintained regressions
are added to existing suites; the temporary reproduction files are removed.

## Verification

| Check | Result |
|---|---|
| Full frontend suite | 1,680 tests passed in 180 files |
| Full Python discovery | 166 tests passed, including the 85-test scanner suite and seeded JavaScript/Python comparisons |
| Targeted Go race regressions | Exchange-context and asset-snapshot tests passed |
| Initial restricted Go race run | 622 top-level test functions passed across all 21 test packages; 860 passing test events including subtests, three existing skips. Excluded 48 local-listener functions before permissions changed. |
| Full Go race acceptance after permission update | Passed across all 21 test packages, including the previously excluded TCP tests, with `go test -race ./... -count=1`. |
| `go vet ./...` | Passed |
| `make release` | Passed; frontend and backend rebuilt offline from installed/vendored dependencies |
| `codesign --verify --strict --verbose=2 hyperliquid-server` | Passed |
| Live asset-snapshot API | All 367 returned snapshots carried valid source observation timestamps; sampled native/xyz ages were 41 ms / 3.55 s at the read. |
| Live smoke harness | All 12 harness tests passed |
| Final live readiness/browser smoke | Passed: readiness, health, all eight recovery checks, 341 chart checks, all 20 scanner checks and all 16 book checks. The scanner's four-minute run included a real one-minute background/resume cycle; all 40 final candle sources were verified. |
| Live wallet detail | Final BTC sample: seven of eight wallets verified, LONG net-growth direction, three signed changes; detail and coverage checks passed. These numbers describe the selected sample at capture time. |
| Live book timing | BTC / NEAR receive-to-DOM p95: 16.0 / 16.1 ms, from 216 / 253 received updates |
| Final smoke summary and release integrity | Passed all eight overall gates, exit code 0; backend, frontend and smoke-artifact fingerprints unchanged during the run |

The isolated smoke copied candle persistence into its own temporary runtime and
cleaned that runtime on exit. It did not restart the operator launcher.
Current entry assets are `main-AWPY4JIS.js` and `styles-RSU76QPI.css`.

After the user changed permissions, the complete race suite passed. The first
unrestricted live run passed 341 chart checks and 17 of 20 scanner checks, but
timed out on book recovery, lacked an eligible wallet comparison in its final
scanner sample, and lost foreground during the BTC book measurement. An earlier
sample in that run had eligible BTC wallet metadata. The unchanged second full
run passed recovery, chart, all 20 scanner checks and all 16 book checks. No
acceptance criteria, source data, settings or product code were changed between
the two unrestricted live runs.

The earlier sandbox attempt could not bind port 5002 or resolve Hyperliquid;
automatic approval review rejected its unrestricted Go rerun while escalation
was disabled. Those permission limits are resolved by the successful runs above.

Repeat acceptance with local TCP and upstream access:

```sh
go test -race ./... -count=1
bash scripts/live_smoke.sh live
```

Restart the normal launcher and refresh the page to activate the rebuilt
backend and frontend. The final live checks apply to this rebuilt release;
earlier dated browser results apply to their earlier releases.

## Cost and accuracy limits

A synthetic 40-market universe with 3,600 closed 4h candles per market measured
12.7 ms median / 18.3 ms p95 before the correction and 33.0 ms median / 43.3 ms
p95 with the complete signature, over 20 warm-cache passes. Evaluation keeps
its existing one-second cadence. This is a synthetic local CPU measurement.
The subsequent live chart, scanner background/resume and book timing checks
passed; the book measurements are not a measurement of scanner CPU cost.

The audit establishes these implementation corrections, not predictive
calibration. OHLCV-derived CVD and volume profiles remain proxies, sampled
wallet growth remains sample-scoped, and intensity remains distinct from a
success probability. Historical outcome studies and earlier live evidence are
unchanged.

## Cleanup

Removed disposable Vitest/local-storage caches, owned audit/reproduction and
benchmark files, isolated smoke output/runtime, and the temporary Go build/test
cache after recording results. Retained the new regression coverage, active
saved data, dependencies, the signed backend and hashed frontend releases.
Cleanup removed 762,168,681 bytes (approximately 727 MiB). SHA-256 checks before
and after cleanup matched for the backend, frontend entry and all saved data files.
The incomplete tail-only cache-signature logic was replaced; no additional
unused production code was confirmed in the reviewed scanner path.

The permission follow-up also removed 6,156,398 bytes of owned smoke reports
and the temporary browser-observation script after recording the final 8/8 result.
Backend, frontend-entry and static saved-data hashes matched the follow-up
cleanup baseline. The original operator server (started at 18:25 PDT, before
these tests) refreshed its candle snapshot on the normal 30-minute save loop
during that window; cleanup excluded active persistence. Both isolated smoke
servers exited, and the original operator instance remained running.
