# Running chart review — October 26, 2026

Port 5001 passed the current history and real-browser chart checks. No new
chart defect was observed. Reviewed the October 23 lightweight-charts audit,
chart repairs, continuity/CVD and watchlist follow-ups, October 24 delay repair,
and October 25 viewport recovery review and subsequent release notes.

## Running release

The operator remains **PID 90470**, started October 25 at 11:09 Vancouver,
with approximately **21 hours of wall-clock lifetime**. Checks ran around
08:12–08:15 Vancouver / 15:12–15:15 UTC. Reported application uptime was about
14.7 hours; wall-clock process lifetime does not prove uninterrupted awake
streaming.

`/healthz`, `/readyz` and `/health` returned HTTP 200 before and after testing.
The API was healthy, Hyperliquid connected, and Bybit ready with **282/282**
topics subscribed and zero rejected. The original single stream client was
still present after the test browser closed.

The loaded executable inode matches the current disk executable. Its SHA-256
is `f6c52a6a51165d5a4fabf21e480c6553df1ae20515c1c18ac61328823cd2db5d`.
The served frontend entry is `/dist/main-SQXEH2NN.js`; fetched entry/CSS bytes
match disk. Installed library and local typings are **lightweight-charts
5.2.1**. All **42 current assets** resolve and all **84 gzip/Brotli variants**
decode exactly. Older raw bundles remain available for existing tabs.

## Current verification

| Check | Result |
| --- | --- |
| History gate | **14/14 passed** |
| Exchange content | **360** completed BTC/ETH/HYPE candles across 15m, 1h and 4h matched OHLCV and trade counts |
| Completed current-week 4h CVD | BTC, ETH, HYPE, SILVER and SP500 were fully enriched on the first sample; three completed buckets each |
| Browser chart gate | **578 checks passed**, zero failures |
| Latest viewport regression | Head-trimming recovery preserved timestamps, fractional ranges and native/canonical equality at DPR 1, 1.25, 1.5, 2 and 3 |
| Browser ownership and updates | One chart instance; **901** native updates; zero rejected updates |
| Browser errors | No runtime errors, unhandled rejections, active candle recovery warnings, failed native updates or application/static HTTP errors |

The browser gate exercised all visible intervals, chart selection churn,
zoom/pan, history, Fit/live-edge navigation, resize, overlays and drawings.
The final BTC 2h chart had **5,085** candles. An intermediate screenshot was
also inspected; it captures the harness exercising overlays, rather than a
fixed default presentation.

Between metric snapshots, successful resident-suffix revalidation advanced
**25**, and store serves advanced **29**. No HTTP 429/5xx response, candle
passthrough error, or upstream reconnect counter increased. Expected harness
probes generated seven 404s for retired routes; superseded chart requests
generated 19 client cancellations (499). Permanent candle-feed shedding
advanced 25 during chart selection churn, consistent with the bounded feed
policy; visible chart checks still passed.

## Scope and evidence

The existing server and operator browser were preserved. The test browser used
an isolated profile on port 9261 and closed afterward. No application source
change, rebuild, restart, trading action or DOM reset-policy write was made.

This is a bounded check of the running release, not continuous monitoring of
its preceding uptime or a new full unit/race suite. Lifetime metrics already
contained reconnects and startup readiness failures; their historical causes
were not available from the operator terminal. No memory-leak conclusion is
drawn from this short observation. Shared upstream budgets, network faults,
sleep and exchange retention remain the documented operating limits.

[Compact evidence](CHART_RUNNING_REVIEW_2026-10-26.json) retains release details,
history results, browser summary and metric deltas. Raw browser output,
screenshot, health and metrics are in
`/private/tmp/pez-running-review-20261026/`.
