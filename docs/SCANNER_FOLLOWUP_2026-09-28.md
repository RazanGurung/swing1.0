# Scanner follow-up — September 28, 2026

**Report cleanup (September 29, 2026):** Generated `performance-results/` reports were removed. The measurements below are historical summaries; named raw artifacts are no longer available in this workspace. Source tests and audit tools remain, and future runs may recreate the report folder. Production persistence in `data/` was retained.

## Assessment

**Current scope (September 29):** The scanner is used for informational monitoring, not trading decisions. The outcome/calibration discussion below is historical optional research, not a requirement for current use. See [implementation status](SCANNER_IMPLEMENTATION_STATUS.md) for the later correctness review and remaining implementation checks.

The repair revision passes focused regression checks and production-journal replay. Live server probes confirm recovery of verified candle history across all 38 recorded scanner markets. The supplied ZEC screenshot is consistent with the repaired scoring calculation. No runtime code, scanner weights, or trading settings were changed during this review.

The journal is already useful for debugging and replay, but is not sufficient for reliable scanner calibration. Most records belong to older logic; the repaired dataset covers eight sampling buckets, only four of which have complete core inputs. Forward outcome evidence is missing.

## Current health and screenshot

- The production server on port 5001 reports ready, API healthy, market WebSocket connected, and Bybit ready with 279 subscribed topics and zero rejected topics. The served frontend is `main-QKBNTOL3.js` with `styles-OECJ3B2E.css`, matching the repair release.
- All **38/38** production-market store hydration probes returned HTTP 200 with eligible REST verification, a range covering the preceding closed 4h bucket, and `gapFromMs: 0`. Probes used the same 600-day 4h request convention as scanner hydration. Their bounded provenance report is saved below. These requests can schedule ordinary cache repair on a miss; they did not submit observations, open a browser tab, or create synthetic scanner samples.
- The supplied console shows upstream reconnections and restored subscriptions, including wake-triggered socket cycling. This demonstrates recovery rather than uninterrupted capture. The saved budget metrics contain 1,380 recorded token-refill waits, all below the 51.2-second histogram boundary, with approximately 1.84 seconds average. The later [architecture audit](ARCHITECTURE_AUDIT_2026-09-28.md) confirmed that this histogram excludes serialized admission-mutex queue residence. It therefore does not establish that total request waits improved over the earlier 829.65-second stall, or guarantee latency after every wake.
- ZEC's displayed factors—Ext 69, Liqs 0, Vol 46, Fund 4, VWAP 87, VP 38, Pool 0, CVD 39, Whale 0—produce **73** through the current score function. Its price is approximately 13.1% below the available-history high while still in the upper part of that available range, consistent with the macro breakdown label. A positive CVD oscillator can coexist with that setup; the score combines several factors and is not a probability of success.
- The chart/scanner VWAP difference remains intentional and disclosed: the scanner uses raw HLC3 volume weighting, while the chart line is smoothed. The screenshot explicitly states this. The chart's 2h CVD and scanner's closed 1h reading also need not match.

These checks establish current backend proof and screenshot consistency. They do not establish live browser exception status, every displayed card's current full readiness, lossless trade recovery, or sustained performance across another real sleep cycle. Browser remote-debugging ports 9222/9223 were unavailable; the user's active browser was not reconfigured.

## Journal coverage

The frozen review cutoff is **13:30:32 PDT**, before later appends. Counts exclude isolated repair-smoke data from the previous validation session.

| Measure | Count |
| --- | ---: |
| Production observations, all revisions | 1,829 |
| All-revision sampling buckets / distinct coins | 49 / 46 |
| Older or legacy observations | 1,525 |
| Current `2026-09-28-repair` observations | 304 |
| Current sampling buckets / distinct coins | 8 / 38 |
| Current complete-core observations | 152 |
| Current explicit-direction observations | 168 |
| Current complete-core, explicit-direction observations | 108 |
| Duplicate bucket/coin records | 0 |
| Current records with reported input truncation | 0 |
| File size / configured capacity used | 8.83 MiB / 3.45% |

| Bucket, PDT | Observations | Complete core inputs | Eligible candles | Eligible CVD |
| --- | ---: | ---: | ---: | ---: |
| 08:00 | 38 | 0 | 1 | 0 |
| 08:15 | 38 | 38 | 38 | 38 |
| 08:30 | 38 | 38 | 38 | 38 |
| 08:45 | 38 | 38 | 38 | 38 |
| 09:00 | 38 | 0 | 0 | 38 |
| 09:15 | 38 | 38 | 38 | 38 |
| 13:15, captured at 13:28 | 38 | 0 | 0 | 13 |
| 13:30 | 38 | 0 | 0 | 38 |

The 09:00 boundary snapshot correctly excluded candles awaiting new-boundary verification; all 38 had complete core inputs at 09:15. No observations were captured for the **15 buckets from 09:30 through 13:00**. The resume captures retained candle proof approximately four hours old, marked it expired, omitted its VWAP/profile evidence, and reported provisional core coverage. They did not silently present those sources as verified. By this review's live probes, all 38 backend candle sources had recovered; the 13:36 screenshot separately shows ZEC's full core-input coverage.

The capture gap is consistent with the browser being backgrounded or suspended and the machine-wake events in the supplied console. The journal alone cannot distinguish those causes. Journaling is browser driven: accepted POSTs and a running backend do not ensure capture while the browser is suspended. Each bucket preserves its first accepted observation, so an early recovery snapshot remains provisional even if coverage improves later in that bucket.

## Validation

- Replayed **304/304** current production observations, checking **7,904 fields**, including **1,824 eligibility comparisons**: **zero mismatches**. All 1,525 older records were excluded from current-revision replay. The saved current-revision snapshot was replayed again successfully.
- Focused frontend tests: **5 files, 117 tests passed**, covering scanner classification, audit/repair cases, capture, and rendering.
- Python classifier parity, simulator, and quote-labeling tests: **60 passed**.
- `go test ./internal/services ./internal/handlers/http ./internal/infrastructure/candlecache` and `go test ./cmd/server`: passed.

Replay checks captured classification and eligibility decisions. The journal retains only a bounded candle tail, so it does not reconstruct the full history used to derive 90-day VWAP/profile indicators.

## Optional optimization research — historical assessment

The 304 repaired observations are highly dependent: 38 markets sampled at eight times, with all 152 complete-core observations clustered within roughly one hour. Only 108 complete-core rows have explicit direction. Among complete rows, there are 49 absorption-long observations, nine top-breakdown observations, and just one bottom reversal or liquidation-sweep reversal. Repeated observations of the same setup are not independent trades. Combining legacy records with the current revision would mix materially different evidence and freshness policies.

At review time, none of the repaired observations had reached the labeler's shortest **12-hour** horizon; its other horizons are 24/48/72 hours. No persistent bid/ask quote or labeled-outcome dataset was found in the repository's data and saved scanner artifacts. The existing labeler requires external JSONL quotes with `{coin,timeMs,bid,ask}` and optionally funding events. More observation rows alone do not supply those executable entry/exit quotes. Future journal mid prices can support a clearly labeled proxy analysis, but they cannot establish spread-aware execution outcomes or fill the missing periods.

Recommended next research step: gather continuous current-revision observations over multiple market conditions, with synchronized bid/ask and funding evidence; separate fully ready inputs from recovery states; evaluate explicit directions with costs and nonoverlapping event sampling; then compare candidate rules against the frozen current model and simple baselines using a chronological holdout with overlap purging. A few weeks is a sensible initial collection period, not a guaranteed sufficiency threshold. Coverage and independent outcomes per setup matter more than total row count. Production weights should remain unchanged until that evidence exists.

## Artifacts

- `Journal summary` (removed raw artifact): revision counts, readiness, bucket coverage, and source-file hash at cutoff.
- `Frozen repaired observations` (removed raw artifact): production records only; analysis snapshot, not a new capture journal.
- `Replay result` (removed raw artifact).
- `Live candle provenance` (removed raw artifact).
- `Metrics snapshot` (removed raw artifact).
