# Port 5001 verification — October 27, 2026

**Subsequent follow-up:** targeted renewal and collection tests found no repair
necessary; see [the follow-up results](PORT_5001_FOLLOWUP_2026-10-27.md). The
observations below retain the earlier review's final state.

The running application passes the sampled live history, chart and scanner
checks. No new application defect was reproduced. Two scanner sources awaited
renewed verification at the final sample, and BTC's persisted DOM profile
reports earlier collection gaps; this is not a blanket completeness certificate.

Reviewed the October 26 refresh repair/audit, viewport/fetch simplification,
recent-edits review, running-chart review, and October 25 DOM reset record,
alongside current status, chart contracts and the validation runbook.

## Running release

Port 5001 is still owned by **PID 21821**, started through the normal launcher
on **October 26 at 20:52:33 Vancouver**. Its loaded executable inode matches
the disk executable, **29190793**. The launcher rebuilds both frontend and
backend before starting; this process started after the documented repairs.
All **24 recorded implementation-source hashes** match the combined current
simplification/refresh evidence.

Current binary SHA-256:
`c9e552ec550380bf9ed877b6bebb9151cf54b554a9ea131e546af163a42c759a`.
It is 26,278,960 bytes and its signature verifies. This launcher rebuild has
a different binary hash from the earlier isolated acceptance build; it is not
being represented as that exact tested binary.

The served `/dist/main-PRAJBC6A.js` and index match disk. All **126 recorded
frontend files** match the accepted hashes, including **84 compressed variants**
which decode exactly. No rebuild or restart was needed for this review.

## Fresh verification

| Check | Result |
| --- | --- |
| Health, liveness and readiness | HTTP 200; API healthy; Hyperliquid connected |
| Bybit liquidation transport | 282/282 topics subscribed; zero rejected |
| Complete frontend suite | 1,964 tests / 200 files passed |
| Targeted backend race suites | Candle cache, shared rate limiter and DOM profile packages passed |
| Live history | 14/14 checks; 360 completed candles matched exchange OHLCV and trade counts |
| Current-week completed 4h CVD | BTC, ETH, HYPE, SILVER and SP500 fully enriched on first sample |
| Browser chart gate | 653 checks; one chart instance; 871 native updates; zero rejected updates |
| Scanner foreground/background repeat | 26/26 checks; 14 samples; background evaluation and resume passed |
| Final scanner verification | 30/32 ready; ZRO and xyz:CRCL explicitly pending because verification expired |
| Supplemental DOM observation | 25 ladder rows; live book/trade/candle frames; desktop screenshot inspected |

The chart gate covers all visible intervals, selection churn, zoom/pan, Fit,
resize, overlays, drawings and the new viewport regressions across five DPRs.
It reported no runtime errors, unhandled rejections, active recovery warnings,
failed native updates or application/static HTTP errors. Final BTC 2h history
contained 5,084 candles.

Between the saved metric snapshots there were no new market/Bybit upstream
reconnects, HTTP 429s or HTTP 5xx responses. Resident suffix revalidations
advanced 36. The chart harness intentionally generated seven retired-route
404s, and superseded chart reads generated client cancellations. Final health
retained the original single stream client after the test browsers closed.

## Retained initial results and limits

The first scanner run passed 25 checks and failed its background assertion:
the selected 20-second hidden window yielded only one hidden sample, whereas
the assertion requires at least two. It did reach 32/32 verified markets.
The 150-second repeat used a 45-second background window, captured four hidden
samples with advancing evaluation timestamps, and passed all 26 checks.
Its final two expired sources are retained in the evidence, not relabeled ready.

A supplemental observation first raced browser shutdown, then attached at the
scanner browser's default 380×266 size, where no native chart existed. Resizing
that test page to 1440×1000 produced a rendered chart and live DOM, but the
probe's strict zero-rejection assertion failed on two `ownerTransition` guards.
Follow-up diagnostics showed one chart instance, an empty initialization error,
and no invalid-input/fallback failure. These supplemental failures are retained;
they do not alter the independent 653-check chart gate's zero-rejection result.

The universal DOM reset setting remains **daily UTC, revision 4**. BTC and NEAR
profiles start at October 27 UTC midnight and contain collected volume. The BTC
snapshot reports **51 collection gaps**; NEAR reports none. Their causes were
not established by this bounded review. No profile reset or policy write was
performed.

The initial Go invocation needed the installed toolchain selected directly;
its sandboxed follow-up could not bind an `httptest` listener. The permitted
race run passed all three selected packages. This review did not repeat the
complete Go/Python suites, force an upstream disconnection, run the mutating
DOM reset gate, place a funded order, or perform an overnight soak.

Application source, release artifacts, credentials and operator process were
preserved. Only documentation was updated. The test browser listeners on
9267/9268 are closed. [Compact evidence](PORT_5001_VERIFICATION_2026-10-27.json)
retains results, initial failures, release fingerprints and metric deltas.
Raw logs and the screenshot remain in
`/private/tmp/pez-running-review-20261027/`.
