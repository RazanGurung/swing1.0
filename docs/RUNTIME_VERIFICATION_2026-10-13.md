# Runtime verification — October 13, 2026

Subsequent [compression cleanup](COMPACT_CLEANUP_2026-10-13.md) removes the raw
temporary reports while retaining compact evidence. It also removes one unused
Go helper and rebuilds a smaller debugger-free backend with fresh race/recovery
checks. The measurements below describe the earlier verification checkpoint.

The current source and release pass fresh correctness, wiring, efficiency and
bounded live stability checks. No production defect or performance regression
was found in the checked paths, and no production code changes were needed.

This workspace has no Git repository. All 643 source/support/test fingerprints
match the accepted October 12 incremental follow-up. The shipped backend and all
42 current frontend release assets also match that release's saved fingerprints.
The review covered scanner prefix invalidation and calendar/window ownership,
rejected candle handling, independent metadata completion, shared broadcast
frames, flow identity retention, and launcher/runtime isolation.

## Fresh checks

| Check | Result |
| --- | --- |
| Frontend regression suite | 1,829 tests across 191 files pass |
| Complete Go race suite | 746 top-level tests across 22 packages pass; only the opt-in signing-export test skips |
| Go vet | Pass |
| Python validation | 166 tests pass |
| Smoke-harness tests | 12 tests pass |
| API inventory | 53 operations on 51 paths; no unregistered frontend paths or unresolved handlers |
| Scanner differential replay | All 320 complete opportunity objects match the reconstructed baseline exactly |
| Saved-candle validation | 968 series / 5,011,946 candles; zero structural/arithmetic errors |

The baseline was reconstructed in temporary storage by reversing the saved
October 12 follow-up patch. All 220 baseline frontend production file hashes
match the preserved baseline fingerprints. Replay covers history correction,
tail changes, sparse/unordered/duplicate/malformed rows, calendar transitions,
and freshness expiry. Existing regression suites additionally exercise delayed
responses, account/selection ownership, cancellation, reconnect and backpressure.

Saved-data validation observed 112 gaps. Its existing policy distinguishes gaps
from corruption: market closures and unavailable history can explain missing
buckets. This check does not establish exchange agreement for every saved row.

## Builds and computation

An independent frontend build with copied pinned dependencies reproduces all
42 shipped assets byte for byte. All 84 gzip/Brotli variants decode exactly to
their raw assets. The backend builds offline with Go 1.26.9 and passes strict
signature verification. Its executable instructions and all other file-backed
sections match the shipped backend; the embedded Go build ID differs after
building from the renamed checkout with a different assembly trim-path flag.
The shipped release was preserved.

Three alternating-order scanner benchmark pairs ran after the test/build/live
work finished. Each uses 38 coins with 5,000 four-hour candles per coin and 15
warm samples. Median-of-medians results:

| Synthetic workload | Before follow-up | Current | Ratio |
| --- | ---: | ---: | ---: |
| Changing forming-candle evaluation | 187.823 ms | 35.408 ms | 5.30× faster |
| Unchanged-history evaluation | 24.238 ms | 21.882 ms | 1.11× |

All five scenario output hashes match in every pair. Unchanged-history timing
variation is not evidence of a new optimization. The unchanged candle-merge
helper was also measured; its timing variation is not attributed to this
follow-up. These are local computation measurements, not browser or exchange
latency; unrelated host activity was not controlled.

Three backend benchmark repeats retain shared-frame allocation behavior:
one allocation per broadcast at one/four tabs, two at eight tabs, and zero
reported allocations per flow-identity expiry operation. Allocations are
benchmark averages; the expiry benchmark still reports amortized bytes.

## Live behavior and restart

The exact shipped release passes all eight maintained live gates: harness,
readiness, health, recovery, chart, scanner, book and unchanged artifacts.
Recovery passes eight checks, chart 363, scanner 25 and book 42. Scanner
observation lasts six minutes plus one minute in the background, with no page
exceptions or pending source recovery at completion. Recovery covers controlled
subscription failures, delayed history, rapid selection changes and socket
replacement without a user reload.

A second isolated run passes all seven book/persistence gates, including nine
checkpoint checks and seven restart/archive/reset checks. Profile identities,
exact-price volume totals and accumulated print counts survive the restart;
the offline interval is explicitly marked unverified. Reset preserves the
previous archive and rejects a stale profile identity. The shared-frame probe
receives 217 identical events on two sockets across candles, trades, books,
best quotes and mids, with zero mismatches or decoding errors.

| Orderbook observation | BTC p95 / max | NEAR p95 / max | Long tasks |
| --- | ---: | ---: | --- |
| First run, 30 seconds per coin | 16.5 / 32.5 ms | 16.2 / 35.7 ms | One 68 ms task on NEAR |
| Extended run, 60 seconds per coin | 16.5 / 32.8 ms | 16.1 / 25.8 ms | Zero |

Both runs use a 37-market watchlist. Measurements are receive-to-DOM and exclude
exchange cadence, network latency and source age. The single initial long task
was not reproduced in the longer observation; its cause was not established.
A p95 pass does not imply every update paints within one frame.

## Evidence and limits

[Compact evidence](RUNTIME_VERIFICATION_EVIDENCE_2026-10-13.json) retains test
summaries, full production source hashes, paired samples/output hashes, build
comparisons, live checks, timing outliers and raw report hashes. Raw logs remain
in `/private/tmp/pez-verify-20261013`; temporary storage may be cleared by the OS.

Intermediate verification problems were environmental or harness setup issues:
the initial sandbox race run could not bind local test sockets; the full
permitted rerun passed. An auxiliary frame probe reached the first isolated
server after shutdown; its readiness-synchronized repeat passed. A symlinked
dependency directory altered temporary esbuild chunk identities; copying the
dependencies reproduced the release exactly. Compression verification uses
Node's built-in zlib after the Python helper found no installed Brotli module.
No production fix or acceptance-threshold change was made for these results.

The public-feed runs used isolated persistence without copied keys or bot state.
Funded execution, overnight memory behavior and OS sleep/wake remain outside
this verification. The operator's running server and saved data were preserved.
