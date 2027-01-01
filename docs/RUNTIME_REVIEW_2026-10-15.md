# Runtime and codebase review — October 15, 2026

Fresh regression, build, data-integrity and public-feed checks found no
reproducible application regression or active fault on port 5001 in the checked
paths. The running backend and current served frontend agree with the current
source. No application code, release file, operator process or saved application
data was changed by this review. This report and its evidence are new.

## Scope

Reviewed the architecture/API contracts, dated repair and verification records,
remaining acceptance cases, and current implementations of execution/protection,
account revision ownership, market selection/resume recovery, candle residency
and persistence, news scheduling, scanner eligibility/ranking/cache invalidation,
DOM flash calibration and profile persistence. Fresh inventory covers all 53
registered API operations on 51 paths and 221 frontend production modules.
There are no unregistered literal frontend paths, unresolved handlers or
operations lacking literal frontend references. Literal scanning is a wiring
review aid rather than proof that every branch executes.

This workspace has no Git metadata. Earlier evidence fingerprints and current
source/build comparisons were used instead. Newer frontend changes mean the
dated release hashes in older reports are historical checkpoints. The current
entry is `main-LBZMGVZM.js`, with `styles-ANFKD7OH.css`.

## Fresh checks

| Check | Result |
| --- | --- |
| Frontend regression suite | 1,874 tests / 194 files pass |
| Complete Go race suite | 750 top-level tests / 22 tested packages pass |
| Go vet | Pass |
| Python validation | 166 tests pass |
| Smoke-harness tests | 12 tests pass |
| Scanner cache/fresh evaluation replay | 5,600 comparisons / 350 scenarios pass |
| Saved candles | 957 series / 5,076,459 candles; zero structural/arithmetic errors |
| Saved DOM profiles | 51 checkpoints / 186,170 levels / 7,566,805 recorded prints; zero checked integrity errors |
| Frontend build reproduction | All 126 current raw/compressed release files match byte for byte |
| Compression | All 84 gzip/Brotli files decode exactly to their raw assets |
| Backend | Offline production build and strict signature verification pass; normalized binary comparison passes |
| Vendored Go dependencies | Exact match to fresh checksum-verified module regeneration |
| Live release | All eight maintained live gates pass |
| Isolated profile restart | All seven gates pass; 9 checkpoint and 7 restart/archive/reset checks |

The opt-in signing-parity exporter is the only skipped Go test; packages with
no test files are not counted as tested packages. Signing golden/parity
regressions in the normal suite pass. Scanner replay reuses the preserved audit
probe, changes only its output path, and normalizes coin identity and empty
indicator wrappers while comparing populated evidence and decisions exactly.

Saved-candle validation observes **72 history gaps**. Missing intervals are not
automatically corruption: closures, sparse trading and unavailable history can
explain gaps. Neither this structural check nor the profile totals check proves
exchange completeness or agreement for every historical row.

The independent frontend build copies pinned dependencies into temporary
storage and leaves the operator's release untouched. The shipped directory also
retains 27 older raw hashed assets, about 1.15 MB; the dry-run pruner identifies
them, but they remain available to older open tabs. All 41 current JS/CSS assets
and the current HTML were also read directly from port 5001 and match disk.

The backend SHA-256 is
`6aea12f42f5a60526aaca60035d21363152a7e5d865670e252906244a45d24aa`.
The independent build differs only in its Go build ID marker, Mach-O UUID and
code signature. After normalizing those three metadata regions, every remaining
byte matches, including executable instructions and file-backed data. Both
original binaries are preserved. This is not a claim of identical whole-file
hashes. The running process maps the same executable inode checked on disk.

## Port 5001

The operator remains PID **77528**, started **October 14 at 08:56:33 PDT**.
The final full public-endpoint sample at **October 15, 08:20:28 PDT** reports:

- Healthy and ready; Hyperliquid API reachable and market websocket connected.
- One browser market client; **281/281** Bybit liquidation topics subscribed,
  zero rejected. Bybit remains restricted to liquidation records and context.
- All 12 configured news-source health entries have successful recent reads
  and no current error, including CryptoSlate and the Federal Reserve.
- Metadata, daily changes, movers, session-gap data and Jev status return HTTP
  200. Daily-change output contains 369 entries; Jev reports available. Jev
  status alone does not establish provider inference quality or an actual
  funded pre-trade audit.
- Current HTML and every current served JS/CSS asset match the checked release.

The health endpoint reports about 13.6 hours of monotonic uptime, while process
wall time is about 23.4 hours. These clocks have different sleep behavior on
this host; neither is a controlled sleep/wake acceptance test.

Three aggregate metric samples span approximately 348 seconds. No new
candle/proxy failures or recorded Hyperliquid proxy/passthrough 429s appear
between them. Historical counters include three candle passthrough errors,
one chart timeout and one proxy 502; their exact timing/cause cannot be recovered
from cumulative metrics alone. HTTP 202 history hydration and canceled requests
remain distinct from server errors.

One Federal Reserve poll returned **404** during observation. Its existing
retry recovered, and final health is successful. Its lifetime error count rose
from 47 to 48; other news error counters were unchanged. CryptoSlate finished
with 47 successful, 134 not-modified and one historical failed fetch; it had no
new failures during the observation. This is recovered publisher intermittency,
not an all-session zero-error claim.

The retained candle cache has a substantial memory footprint. Go heap allocation
ranges from about **1.12–1.34 GiB**, resident memory from about **0.61–2.09 GiB**,
and goroutines from **53–57** in these samples. There is no monotonic growth in
this short window. Resident pages, heap allocations and retained history measure
different things; these samples do not establish absence of a long-session leak.

## Live behavior and persistence

The exact shipped release passes harness, readiness, health, recovery, chart,
scanner, book and unchanged-artifact gates in an isolated, credentials-free
runtime on port 5002:

- Recovery: **8** checks, including delayed history, selection churn and socket
  replacement without reload.
- Chart: **363** checks; one chart root remains, worker jobs complete and
  source/history/overlay contracts pass. Two guarded stale updates are rejected
  during deliberate churn; the maintained acceptance checks pass.
- Scanner: **26** checks over six minutes, including a one-minute background
  interval. Final hydration is **40/40**, no pending sources or page exceptions.
  Candidate/WATCH ranking, source proof, CVD identity/order and wallet metadata
  checks pass. Optional evidence is still qualified by its actual coverage.
- Book: **42** checks. BTC receive-to-DOM p95 is **16.5 ms**, NEAR **16.1 ms**,
  over 30 seconds each, with no observed long tasks. These timings exclude
  upstream source age and exchange/network latency. The live left flash lane,
  buy/sell pulses and profile layout pass; the saved panel image was inspected.
- Shared frames: two sockets receive **243** identical shared events across
  mids, best quotes, depth, trades and candles, with zero mismatches/decode errors.

The separate maintained book/persistence run passes all seven gates, including
42 book checks, **9 checkpoint checks** and **7 restart/archive/reset checks** in
temporary data. Identities, exact-price totals and print counts survive restart;
the unobserved interval remains marked as interrupted. Reset archives the old
profile, and a stale reset returns 409 without overwriting the new generation.

The first isolated shutdown takes approximately **68 seconds** to write its
960-series candle checkpoint. It completes successfully. The 30-second HTTP
drain context does not bound the subsequent snapshot save. Allow for this
checkpoint time during a normal exit; this review does not change that behavior.

## Evidence and limits

[Compact evidence](RUNTIME_REVIEW_EVIDENCE_2026-10-15.json) retains source/release
hashes, exact test/build/live summaries, data-integrity results, aggregate
operator observations, intermediate setup failures and report fingerprints.
Raw output was retained under `/private/tmp/pez-review-20261015-*` until the
subsequent [startup-default cleanup](STARTUP_DEFAULTS_CLEANUP_2026-10-15.md).
That cleanup removes the disposable output; the compact evidence remains.

Initial Go socket tests were blocked by the sandbox; the full unrestricted
repeat passes. The first copied frontend build accidentally omitted a
dependency's own `dist` directory; correcting the staging filter produces an
exact build. Initial vendor regeneration lacked writable cached archives;
its isolated checksum-verified download and comparison passes. No acceptance
threshold, production implementation or maintained test was changed.

This review does not repeat funded order/trigger fills, actual protection
attachment at the exchange, OS sleep, overnight retention or real calendar
rollover. Existing documentation's portfolio-risk policy, future calendar
coverage, scanner predictive calibration, sampled-wallet representativeness
and frontend import-cycle limitations remain open. Current public-feed health
and passing fixtures do not turn those into completed acceptance claims.
