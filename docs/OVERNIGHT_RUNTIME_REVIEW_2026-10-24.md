# Port-5001 overnight runtime review — October 24, 2026

**Follow-up:** the diagnosed delays are repaired and the accepted release is
active on port 5001. See [the October 24 repair and validation](CHART_DELAY_REPAIR_2026-10-24.md).
The observations below describe the preceding overnight release.

**Current result: core health, candle accuracy, and chart updates passed; on-demand preparation still has visible delays.** The server was inspected around 08:48–08:55 Vancouver after the operator restarted it at 23:11 the previous night. No source changes, rebuild, restart, or trading actions were performed.

## Running release and connectivity

- PID **57781** has run since October 23 at 23:11:46, approximately 9 hours 37 minutes at the first observation. Its mapped executable matches the current file's inode.
- The server signature is valid. Its SHA-256 exactly matches the accepted repair release: `007565210db66c40a93d7e738315001ee292fa3c3e841aeea51ce2d6c79d2e10`. Recorded repair source fingerprints have no drift. The browser loaded `/dist/main-AMWOWWKU.js`.
- Initial and final health/readiness were good: upstream API healthy, market websocket connected, and all **282 Bybit topics subscribed**, zero rejected.
- The supplied reconnect log aligns repeatedly with macOS `pmset` sleep/dark-wake events, often to the same second. Examples include 04:08:25, 04:20:22, 04:37:39, 04:55:53, 05:12:17, 05:38:26, and 05:54:33. macOS also records lid sleep at 08:16:49 and wake at 08:23:52. The process stayed alive, but the laptop was not continuously awake and streaming through the night.
- During this awake observation, market reconnect counters stayed at **32 reads / 1 dial**, and Bybit reconnects stayed at **24**. No application HTTP 429/500/502/504 counters were present. Resident memory moved from approximately **1.33 GB to 1.32 GB**; this brief observation does not establish a long-term leak profile.

## Data and browser checks

The existing history-content gate was run directly against the live server using candle reads only. All **14 checks passed**. **360 sampled completed candles** across BTC/ETH/HYPE 15m, 1h, and 4h matched the exchange in OHLCV and trade count. All five checked markets—BTC, ETH, HYPE, SILVER, and SP500—eventually had full current-week completed 4h CVD enrichment.

An isolated browser checked the initial chart, GRAM 1h, BTC 15m, SILVER 4h, and BTC 1h. All settled with valid, ordered, unique canonical rows, one retained chart, zero rejected updates, and no runtime or HTTP errors. Over a final ten-second observation, native updates increased from **60 to 177**, while row count, viewport, and `setData` count stayed fixed.

The server and the operator's browser session were preserved. The additional browser profile and debugger were closed after inspection.

## Remaining preparation delays

**SILVER source recovery was slow.** Before any active read, the 08:45 checkpoint still had a SILVER 5m unverified gap beginning at 23:15 the previous evening, with old REST proof. Initial visible 4h responses had **33/33 completed current-week buckets using fallback CVD**. Repeated ordinary visible reads eventually reached **0/33 fallback buckets** after approximately **155 seconds** (2 minutes 35 seconds). Thus the source gap cleared through the on-demand path, but it had not cleared in background preparation before this review. The final source probe reported `gapFromMs: 0`; a 202 response at the next 5m boundary represented pending tail verification, not the previous gap.

**Inactive timeframe tails are still best effort.** The checkpoint's BTC 15m tail was from the previous evening despite deep resident history; the operator's recent selection was 1h/2h. Current 15m reads subsequently matched the exchange. Readiness for the default 4h history does not certify fresh tails on every interval.

**Visible load latency was mixed.** Observed selection-to-ready times were approximately **7.4 seconds for GRAM 1h**, **0.21 seconds for BTC 15m**, **2.47 seconds for SILVER 4h**, and **0.21 seconds for BTC 1h**. Earlier API checks had already warmed some of these series; these are spot checks, not cold-load benchmarks or population percentiles.

**Scanner preparation was incomplete in the fresh browser.** Its brief final snapshot had **21/32 verified markets and 11 pending**. Pending markets remained identified as missing verification. This was not a full scanner soak and does not establish eventual convergence or a new scanner regression.

The connectivity messages are largely explained by sleep/wake behavior, and no recurrence of the earlier false verified BTC candle was found in the sampled data. A blanket claim that all watchlist histories and indicators stay prepared overnight would still be inaccurate. Continuous overnight streaming requires the host to remain awake; source recovery and cache freshness remain important after waking.

Exact observations are retained in [the evidence file](OVERNIGHT_RUNTIME_REVIEW_2026-10-24.json).
