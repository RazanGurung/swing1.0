# Running chart history review — October 23, 2026

**Repair follow-up: resolved and validated.** The findings below are the original
runtime observations. Continuity and CVD scheduling repairs passed regressions,
complete backend race/frontend tests, and all final isolated live gates. See
[the repair report](CHART_EDGE_REPAIR_2026-10-23.md). The operator's port-5001
process was preserved; restart the launcher to activate the rebuilt backend.

**Original review result, before repair: the server is healthy and chart loading works,
but two remaining correctness/recovery issues prevent a clean acceptance.**
One BTC 15m response was incomplete despite being labeled verified; it was
corrected later. SILVER and SP500 still served fallback CVD for every completed
bar in the current week. The earlier checkpoint findings below are preserved
with their original observation times.

## Live findings, 22:08–22:19 Vancouver

### P1 — Incomplete BTC 15m history was served and cached as verified

Two comparisons with the exchange found the same completed-bar discrepancy.
The aligned six-hour comparison at **22:12:17** was a memory-store hit
(`X-PEZ-Candle-Store: 1`) with `gapFromMs: 0` and fresh verification evidence:

| BTC 15m candle | Resident result | Exchange result |
| --- | --- | --- |
| October 23, 17:00 Vancouver low | 81,056 | 80,922 |
| Same candle close | 81,100 | 80,924 |
| Same candle volume | 217.36629 | 405.00897 |
| Same candle trade count | 2,478 | 4,021 |
| October 23, 17:15 Vancouver candle | Missing | Present, 5,255 trades |

These were completed candles, far behind the quote-projected forming bar.
The comparison filters by aligned requested opens, excluding the upstream's
extra boundary candle. ETH and HYPE matched all 24 completed candles in the
same aligned six-hour check. Another 90 completed candles across BTC/ETH/HYPE
1h and 4h matched the exchange.

The browser's first BTC 15m visit and cached revisit both used a 4,999-row
series labeled `verified`. Ordering, valid OHLC, current tails, and zero native
rejections therefore do not establish complete/correct historical content.

The narrow proof began around **17:41**, after both faulty buckets, while the
coverage marker extended back into August. The relevant boundary is
`applyRange`/`serveVerifiedInfoRequest` in `store.go`, the live-edge guard in
`cmd/server/chart_candles.go`, and `candleProofStatus` in the browser: recent
tail verification plus a clear gap flag can leave older resident content
unchanged and still yield `verified` status. This identifies the trust boundary;
the exact request sequence that first introduced the hole was not captured.

A later isolated browser load contained the correct 17:00 candle and the
previously missing 17:15 candle. A final resident read at **22:17:59** confirmed
both corrections. Recovery is working eventually, but the earlier false
verification is a real defect. No forced repair or code change was made here.

Recommended repair: preserve an unresolved continuity/finalization boundary
when a limited suffix fetch extends older resident data, and require covering
exchange evidence before treating that boundary as repaired. Add a regression
using this stale completed bucket plus a missing traded bucket; the current
passing structural checks did not catch it.

### P2 — Two watchlist CVD sources remained unrepaired

BTC, ETH, and HYPE 5m sources were already gap-free on the first live reads,
which were store hits. Their current-week completed composite CVD had no
fallback buckets. CL and GOLD probes also showed cleared gap markers.

**SILVER and SP500** still returned `202` with the same 5m gap boundary
(21:15 Vancouver) at both **22:11:22** and **22:17:05**. Their verification
timestamps did not advance between those probes. The boundary was over an
hour behind the second probe; persistence was directly observed for about
six minutes, rather than inferred solely from the boundary's age.

At **22:18:39**, ordinary visible 4h requests for both markets returned HTTP
200 and **31 completed current-week candles, all 31 without `cvdDelta`**.
Thus fallback is confirmed in current responses, not merely inferred from
the checkpoint. The source gate correctly withholds unsupported composite
values, but the earlier CVD recovery work has not made these charts fully
enriched during this run.

The budget histogram showed substantial ongoing contention: during the
captured interval, 168 additional blocked waits completed, and 77 exceeded
102.4 seconds. These are aggregate background operations; they do not measure
a particular repair's queue time or establish its root cause. No additional
market websocket reconnects or chart HTTP 504s occurred during that interval.
Investigate source-repair scheduling/budget progress and its interaction with
background warming before changing the CVD calculations.

## Live behavior that passed

- `/health` and `/readyz` were healthy/ready at the beginning and end; the
  upstream market websocket was connected. PID 47002 remained the listener.
- The isolated browser loaded the expected `/dist/main-AMWOWWKU.js`.
- All **eleven visible HYPE timeframe tabs** loaded, kept the current bar
  visible, retained one chart instance, and had zero rejected updates or
  invalid/duplicate/out-of-order canonical rows.
- First observed HYPE 15m and 1m selections reached a ready frame in **6.0s**
  and **6.6s**. The corresponding candle responses took about **5.8s** and
  **6.5s**, so network/data loading dominated those samples. Cached revisits
  and other prepared selections in the first pass took **22–79ms**; the
  HYPE 15m revisit took **47ms**. These are instrumented samples with warming
  during the run, not population percentiles or precise click-to-pixel timings.
- HYPE 4h remained at the same history revision, row count, `setData` count,
  and overview range for **60 seconds**, while native live updates increased.
  No delayed history expansion was observed in that settled overview.
- Manual left-edge scrolling loaded **678 retained older HYPE 15m candles**,
  growing the chart from **5,000 to 5,678 rows**. Two historical requests
  occurred across three pan gestures; the older boundary then settled.
- Wheel zoom and drag worked. Resize to 1200×900 at DPR 1.5 preserved the
  exact manually selected fractional logical range, including after scrollback.
- All **104 browser assertions** across the three isolated runs passed, with
  no runtime exceptions, console errors, or observed candle HTTP failures.
  Those assertions cover loading/rendering behavior; exchange comparison
  independently exposed the BTC defect above.

The 1m chart intentionally does not use composite CVD; missing deltas on 1m
are not included in the CVD-source findings. Older 15m bars before available
composite-source coverage can also legitimately use fallback.

## Scope and access

Read the October 23 integrity audit/repairs, rendering UX audit, watchlist
follow-up, chart runtime contract, warm-up rationale, and earlier stability
review. Inspected the associated frontend service/cache/history/render paths,
backend serve guards, warm coordinator, persistence, and CVD source gating.
Checked installed lightweight-charts 5.2.1 and its local public API typings.

`lsof` confirms PID **47002** listens on **127.0.0.1:5001**, runs from this
workspace, and maps the same executable inode as the current server binary
(27846158). The PID file agrees. The binary and PID file were created around
17:03 Vancouver time, after the latest follow-up release evidence. The normal
Mac launcher rebuilds the release before starting the server.

Localhost access was initially restricted; after access was enabled, the live
checks above superseded that limitation. Three temporary browser profiles on
a separate debugger port were used and cleaned up, without controlling the
operator's browser window.
Server stdout/stderr point to its existing terminal, without a readable log file.
No server restart, release rebuild, trading action, or production source change
was performed. This review adds documentation and evidence only.

## Earlier checkpoint observations

### 1. Investigate pending 5m CVD-source gaps

The latest saved checkpoint began at **21:59:35 Vancouver / 04:59:35 UTC on
October 24** and finished writing approximately five seconds later. Seven of
the 22 watchlist markets had `unverifiedGapFromMs` on their 5m source:

| Market | Gap boundary, Vancouver | Absent 5m bucket opens after boundary |
| --- | --- | --- |
| BTC | 21:20 | 2 |
| ETH | 21:15 | 6 |
| HYPE | 21:40 | 2 |
| xyz:CL | 21:15 | 6 |
| xyz:SILVER | 21:15 | 6 |
| xyz:GOLD | 21:20 | 5 |
| xyz:SP500 | 21:15 | 6 |

Each retained 6,000 rows. The gaps reach approximately 20–45 minutes back from
the checkpoint; this is the age of the boundary, not a measurement of how long
a repair job has waited. Missing buckets require exchange verification: their
absence alone does not prove that traded candles were lost.

`snapshotSourceWindow` in `internal/infrastructure/candlecache/cvd.go` rejects
any source with an unverified gap. `ComputeCvdDeltas` returns without enrichment
when the recent 5m source is rejected. Consequently, **if this state remains
at serve time, affected snapshots lack verified composite CVD and the browser
can use its directional fallback**. That guard protects accuracy, but pending
recovery is a material concern after the earlier cached-CVD repairs.

The checkpoint does not identify the cause or establish persistence. Live
follow-up should check upstream connectivity, backfill errors/queue progress,
budget waits, and whether these markers clear while CVD upgrades settle. The
backfill worker and broad warming share a serialized background HTTP lane;
contention is a hypothesis, not a confirmed root cause.

### 2. Historical depth still does not guarantee a fast timeframe switch

At the checkpoint:

| Series | Rows | Last candle open, Vancouver | Tail age |
| --- | --- | --- | --- |
| BTC 15m | 5,657 | 17:00 | about 5 hours |
| HYPE 15m | 5,657 | 17:00 | about 5 hours |
| ETH 15m | 5,628 | 09:45 | about 12 hours |
| BTC / ETH / HYPE 4h | 5,043 / 5,043 / 4,128 | 21:00 | current 4h bucket |

All 22 watchlist markets had resident 15m history, but none had REST proof
within two minutes of the checkpoint. These observations are compatible with
the documented active-timeframe warming policy; current client selections
were inaccessible. They are not proof that the coordinator failed.

They do establish that not every timeframe was prepared for an immediate
resident read. `serveStoredChartCandles` rejects live-edge resident reads
whose proof is older than two minutes, so an ordinary live-edge request for
these saved states needs foreground REST. The broad historical claim of
universal 2–5ms loads does not describe this case. Fresh browser caches can
still avoid a server request; that was not measured here.

### 3. Release fingerprint evidence has one qualification

All **12 recorded source fingerprints** and **126 frontend asset fingerprints**
match `CHART_WATCHLIST_FOLLOWUP_2026-10-23.json`. The current frontend entry is
`/dist/main-AMWOWWKU.js`.

The running binary is the current file and passes `codesign --verify --strict`,
but its SHA-256 differs from the previously accepted binary:

- Recorded: `b0316831893db84c5ac732910771ee0f63cad36bc8e85376fc2ef1f9dd4fe86d`.
- Current: `d63ce299c86c0a38eb34ce04224d70a9c4b06bc86ad71774e80362e20e9e231f`.

The launcher rebuild and creation times offer a plausible explanation, but
byte-for-byte identity with the earlier validated server is not established.
This mismatch alone is not evidence of a functional regression. The 12 source
hashes cover the recorded follow-up files, not the entire source tree.

## Verification performed now

- **129 frontend tests across 16 files passed:** history/cache eligibility,
  single-pass loading, selection ownership, prefetch/hover, verification and
  retry, gap repair, proof retention, history prepends, rendering, and projection.
- **52 distinct backend test/subtest results passed under `-race -count=1`**
  across candlecache, warmcoordinator, and chartrequirements (43 top-level
  tests). These are selected candlecache tests plus the complete coordinator
  and requirements package tests; they are not a fresh full backend suite.
- Decoded the saved checkpoint: **981 series / 2,927,539 candles**. No duplicate
  or descending timestamps, column-length mismatches, invalid OHLC bounds, or
  negative volumes were found. Structural validation does not establish
  exchange parity, continuous coverage, current tails, or indicator accuracy.
- Verified the current server signature and release/source fingerprints above.
- Previous isolated acceptance recorded 777 chart checks and eight recovery
  gates; those remain historical evidence and were not rerun against port 5001.

Compact checkpoint metadata and exact gap observations are retained in
[the review evidence](CHART_RUNNING_REVIEW_2026-10-23.json).

The requested live review identified the acceptance requirements subsequently
addressed by [the completed repair](CHART_EDGE_REPAIR_2026-10-23.md): regression
coverage for false historical verification and live CVD-source convergence.
The production listener, trading state, and operator browser were preserved.
