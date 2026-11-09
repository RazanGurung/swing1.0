# Realtime orderbook repair and verification — October 4, 2026

**Later cumulative DOM release:** [current verification](CURRENT_RELEASE_VERIFICATION_2026-10-04.md)
records cumulative depth per side, priority next-frame painting, fresh passing
offline tests and release checks. The approved current book smoke passes all
16 checks: receive-to-DOM p95 **16.5 ms BTC / 16.1 ms NEAR**, zero long tasks,
with 38 saved markets. Measurements below are earlier release results.

The reported ladder lag was reproduced. Before the repair, BTC and NEAR book
messages arrived roughly every 5.4 seconds; browser receipt-to-DOM updates were
already below 20 ms at p95. The largest delay was the upstream depth feed.

## Changes

Each shared book subscription now maintains best bid/offer (`bbo`), fast
five-level `l2Book`, and standard twenty-level `l2Book` feeds. These are the
exchange's documented public subscription types:
[Hyperliquid WebSocket subscriptions](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/websocket/subscriptions).
All three feeds reconnect and unsubscribe with the existing reference count.
Admission counts four slots per coin (three book feeds plus trades), within the
existing 900-subscription budget.

The browser merges complete snapshots using exchange timestamps. New covered
regions replace old levels, including removed prices; a late deep snapshot
cannot rewind newer quotes. Deep/fast/BBO sources expire from subsequent merge
calculations after 10/3/2 seconds without receipt. Caches are pruned with accepted
coin membership. The ladder tooltip exposes separate quote, near-depth and
deeper-depth ages.

Topbar/title/ticket price displays now flush the latest price on the next paint,
removing the fixed 100 ms display delay. Strategy state still updates on receipt.
Ladder rows skip unchanged style/attribute writes and avoid repeatedly forcing
layout. Connection status skips unchanged writes, and canceled HUD frames cannot
release a newer frame. Book traffic still avoids full chart overlay rebuilds.

## Live measurements

The final isolated Opera run used the operator's saved **38 public market
symbols**, with no copied keys or bot state. Both markets were measured for
30 seconds in the foreground. The backend accepted all 38, dropping none.

| Measurement | BTC | NEAR |
|---|---:|---:|
| Received book/quote messages | 166 | 224 |
| Median fast near-depth interval | 536.4 ms | 533.6 ms |
| Median changed best-quote interval | 185.4 ms | 94.0 ms |
| Receipt-to-DOM p95 | 19.2 ms | 19.7 ms |
| Receipt-to-DOM maximum | 20.4 ms | 31.6 ms |
| Long tasks during measurement | 0 | 0 |
| Median deeper-depth interval | 5.31 s | 5.35 s |

This measures browser receipt to a ladder DOM mutation, not exchange-to-screen
latency. Median exchange-timestamp age on receipt was 271 ms / 245 ms.
BBO sends on changed quotes, so its interval depends on market activity.
Deeper levels remain on the slower feed; this does not promise a 500 ms refresh
of the entire twenty-level book or unrelated polled metadata.

## Checks and retained evidence

- Full frontend: **173 files / 1,614 tests passed**.
- Complete `go test -race ./... -count=1`: **all 21 packages passed**.
- `go vet ./...`, production build and backend signature verification passed.
- Reachable release graph: 48 files, 470 import edges and 96 matching compressed
  variants; served entry is `main-Q3YDJSAD.js`.
- Repaired release live chart gate: **341 checks passed**.
- Live orderbook gate: **16 checks passed**, including fast/deep/BBO delivery,
  p95 DOM latency, foreground and zero runtime/HTTP errors.
- Rebuilt application restarted on `127.0.0.1:5001`; readiness and public feeds
  passed. The actual browser connected with 38 markets, 218 upstream
  subscriptions and zero shedding. No exchange mutation was submitted.

The following raw runs were recorded under `performance-results/` and subsequently
removed during generated-report cleanup; their documented outcomes remain:

- `live-smoke-20261004T145321Z`: pre-repair full regression; Go/health/readiness,
  chart 341 and scanner 13 passed. UI static checks 144/144 passed, but the
  performance gate failed: heap growth 26.29%, several tasks above 50 ms and
  foreground lost during the soak.
- `live-smoke-20261004T150915Z`: baseline slow book delivery; minimum sample gate
  failed because only five/six messages arrived per 30 seconds.
- `live-smoke-20261004T152412Z`: repaired book, smaller isolated watchlist, passed.
- `live-smoke-20261004T152835Z`: repaired chart, passed.
- `live-smoke-20261004T153107Z`: repaired book with 38 saved symbols, passed.

The October 3 deep-clean record supports functional verification. Its complete
UI performance gate was not successful, and this focused repair does not close
that broader memory/task acceptance gap. The complete UI soak and scanner gate
were not rerun after this repair. Funded order lifecycle acceptance remains
outside these public-feed/browser checks.
