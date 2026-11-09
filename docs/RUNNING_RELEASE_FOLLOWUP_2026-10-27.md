# Running release and candle retention follow-up — October 27, 2026

The operator launched the rebuilt release from `pez_HL321` on port 5001 after
[final cleanup and isolated acceptance](FINAL_CLEANUP_2026-10-27.md).
Read-only health/metrics checks and small candle-content probes found no new
regressions in the sampled behavior. No source, settings or execution state was
changed, and the operator process was not restarted during these checks.

## Startup and running health

The supplied startup log shows the backend initializing at 13:23:02 PDT,
restoring **1,006 saved series in 5.692 seconds**, and admitting **63/63 default
4h chart markets** at 13:23:11. Thus default chart readiness took about nine
seconds from backend initialization; launcher compilation time is separate.
The frontend entry is `/dist/main-CK6B226R.js`, matching the accepted release.

Direct `/health` and `/readyz` checks pass. Hyperliquid's market WebSocket is
connected; Bybit reports **282/282 liquidation topics**, with zero rejected
topics. At a later health check around nine minutes uptime, the server remains
healthy and ready with one browser stream client. Port 5001 is running; the
stopped state in the earlier cleanup record describes its completion checkpoint.

## Measured chart speed and content

At 13:27 PDT, direct probes against the running operator server compared local
history with independent Hyperliquid candle reads. Two most recently closed
buckets were excluded to avoid cross-request exchange-finalization races.

| Market / timeframe | Closed candles compared | Local request time | Differences |
| --- | ---: | ---: | ---: |
| BTC / 4h | 4 | 43.68 ms | 0 |
| ETH / 4h | 4 | 4.20 ms | 0 |
| HYPE / 4h | 4 | 4.61 ms | 0 |
| BTC / 1h | 22 | 124.86 ms | 0 |
| BTC / 15m | 94 | 127.66 ms | 0 |

All **128 completed candles** match exchange OHLCV/trade counts. The 4h
responses are store hits; BTC 1h/15m reads renew their proof through fresh
fetches. The cached 4h provenance was about 17–55 seconds old at comparison,
within the visible live-tail freshness policy. Three additional warm BTC 4h
reads take **3.35, 1.43 and 2.66 ms**, all store hits. These are small sequential
HTTP samples, not browser paint timings or a throughput benchmark.

## Warmup interpretation

The repeated `slow candle fetch attempt` log entries mostly show **budget
waiting**, not upstream request duration: many enrichment reads wait tens of
seconds while the actual fetch completes in roughly 120–140 ms. Background
and enrichment preparation continues after default chart readiness. Metrics
show continued completed background fetch attempts and increasing store-served
CVD results during observation; no non-readiness HTTP 5xx responses are present.
The earlier `/readyz` 503 responses occur while startup is pending and stop
increasing after readiness opens.

This confirms progress, not a measured time to complete every background series.
The current operator tab's visual rendering and complete scanner-market readiness
were not directly inspected. The earlier isolated acceptance separately reached
31/31 scanner markets over six minutes; that is not a fresh all-market claim for
this operator session. The permanent 64-candle-feed cap is expected: cached
series beyond that cap refresh on demand.

## Persistence and pruning

Checked the implementation in
[`persist.go`](../internal/infrastructure/candlecache/persist.go),
[`store.go`](../internal/infrastructure/candlecache/store.go),
[`preloader.go`](../internal/infrastructure/candlecache/preloader.go) and
[`shutdown.go`](../cmd/server/shutdown.go):

- `data/candle-snapshot.json.gz` is a compressed columnar snapshot. Saves are
  serialized and published atomically by replacing the previous file; they do
  not append historical snapshot generations.
- Default checkpoints run every **30 minutes**. Graceful shutdown saves the
  latest state after feeds stop; startup admission also schedules a save.
- The **hourly pruning pass** trims each series to its registered lookback plus
  **seven days of slack**, then keeps at most **6,000 candles**. Snapshot saving
  independently applies the same 6,000-candle cap, including before an hourly
  prune has run.
- Whole series unneeded for **seven days** are evicted and excluded from saved
  snapshots. Active warm/watchlist requirements keep their needed history;
  5m/30m CVD source series inherit their coin's freshest usage stamp. Live
  WebSocket ticks alone do not prevent idle eviction.
- Startup restores saved history and repairs missing/stale portions. Snapshots
  older than seven days are ignored. Ctrl+C through the normal launcher allows
  the latest tail to be saved cleanly.

The inspected snapshot is **68,968,611 bytes (65.77 MiB)** with **1,006 series /
2,842,237 candles**. Its largest series contains **6,000 candles**, and **zero
series exceed that cap**. This is the 13:23 checkpoint observed later, not a
forced save of the running process.

There is **no fixed total byte budget**. More concurrently needed markets can
increase file size, and compressed bytes vary with data. Per-series depth caps,
idle expiry and replacement saves prevent unlimited accumulation of old candle
history for a stable active market set. This finding concerns the candle
snapshot; it does not establish retention for other journals or profile files.

## Confidence and remaining limits

The final cleanup already passed 1,969 frontend tests, 1,123 Go race test/subtest
results, 166 Python tests, 24 harness tests, vet/staticcheck, all nine isolated
live gates, profile restart persistence and 23 exact raster comparisons. Those
results were not rerun for this documentation-only follow-up. The fresh operator
checks above add sampled content, latency, health and on-disk cap evidence.

No regression was found in these checks. This is strong scoped evidence rather
than a guarantee of zero defects. Native Windows console acceptance remains
outstanding, and no funded execution acceptance is claimed. Further structural
work should follow a concrete defect or measured bottleneck.

Raw probe evidence remains outside the workspace in
`/private/tmp/pez-warmup-check-20261027.json`, with its probe program and the
`pez-warmup-metrics-a.txt` / `pez-warmup-metrics-b.txt` samples alongside it.
Snapshot counts above were obtained by streaming one open snapshot inode, so a
concurrent atomic save could not mix two file versions.
