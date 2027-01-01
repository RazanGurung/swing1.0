# Scanner live review — September 27, 2026

## Assessment

The supplied session built successfully and recovered its connections. The scanner has remaining correctness defects in candle freshness and whale direction. Successful classification replay does not establish that its source data or trading descriptions are correct.

This follow-up reviews the supplied 18:42 screenshot and server console, current source, and the first 1,451 lines of `data/scanner-observations.jsonl`, ending at 18:45:30 PDT. All times below are PDT. Runtime code was not changed during this review. The earlier implementation audit and its test results are recorded separately in `SCANNER_AUDIT_2026-09-27.md`.

## 1. High: background candle snapshots age into closed bars without verified finalization

**Observed:** Twenty markets retain the same final candle timestamp and volume throughout their available current-revision observations. ZRO is a clear example:

| Capture | Final source bar opens | Volume | Journal state | 7D VWAP |
| --- | --- | --- | --- | --- |
| 16:00:33 | 13:00 | 2,217,468.5 | Forming estimate | 1.46394666 |
| 16:45:34 | 13:00 | 2,217,468.5 | Forming estimate | 1.46407902 |
| 17:00:31 | 13:00 | 2,217,468.5 | Closed | 1.46388192 |
| 18:45:30 | 13:00 | 2,217,468.5 | Closed | 1.46388192 |

During the forming period the scanner substitutes the current price for close, while volume remains frozen. After 17:00 it reuses the stored close of 1.6141 and marks the row closed solely because time elapsed. At 18:45 it still has no 17:00 bar, reports all five core inputs available, and ranks ZRO 79/A/BOTTOM REV. See journal line 1432. Its 30D VWAP also stays fixed at 1.2732097762 after 17:00.

**Relevant code:**

- `web/src/services/scanner-service.js:1761`: `getClosedCandles` checks the scheduled close time, without evidence that the final candle revision was received.
- `web/src/services/scanner-service.js:1797`: recent-candle eligibility allows eight hours after the scheduled close. The lookback check at line 1807 also allows an old tail.
- `web/src/services/rvwap-source-service.js:178`: successful hydration sets `complete: true`, `verifiedAt: Date.now()`, and `stale: false`. Receipt time alone cannot establish the upstream candle's freshness.
- `internal/infrastructure/candlecache/store.go:650`: hydration immediately returns a cache hit. The feed-shed freshness fallback at line 745 permits a tail up to two candle intervals old—eight hours for a 4h series.

These paths permit the observed stale input to remain eligible. The journal does not capture individual hydration responses, so it cannot isolate every missed refresh to a particular frontend request or backend cache response. The end-to-end readiness failure is observable independently of that attribution.

**Impact:** VWAP, volume profile, boundary classifications, and readiness can appear current while using an old partial bar. The earlier 15-minute browser revalidation change does not by itself establish end-to-end freshness.

**Recommended correction:** Track source verification separately from HTTP receipt; repair nonstreamed live tails on a bounded wall-clock schedule; verify the final bar after each boundary. Treat unverified finalization and missing expected live bars as provisional. Handle genuinely sparse markets through explicit upstream verification rather than assuming a recent open timestamp is sufficient.

Affected unchanged-tail set: AAVE, ENA, GRAM, LINK, LIT, LTC, NEAR, ONDO, SUI, VVV, XMR, ZRO, xyz:BRENTOIL, xyz:CRCL, xyz:DRAM, xyz:MSTR, xyz:SKHX, xyz:SKHY, xyz:SMSN, xyz:SNDK. An unchanged tail alone is not proof that every market traded during the gap; it identifies which sources require freshness verification.

## 2. High: a small opposing print inherits the aggregate whale score and reverses the label

`computeWhaleFlowScore` first derives intensity and direction from aggregate whale flow. At `web/src/services/scanner-service.js:452`, it retains the larger score but unconditionally replaces direction with the latest marker's side. The classifier at line 1366 then uses that mixed score/direction to choose accumulation or distribution.

Actual journal examples:

| Journal line / capture | Aggregate whale buys | Aggregate whale sells | Latest print | Result |
| --- | --- | --- | --- | --- |
| 1175 / 16:32:56, xyz:CL | $300,006 | $1,632,213 | ~$100,000 buy | WHALE ACCUMULATION, whale factor 73 |
| 1268 / 17:15:33, BTC | $32,810,785 | $9,991,569 | ~$107,534 sell | WHALE DISTRIBUTION, whale factor 77 |

In the CL example the imbalance is **68.95% toward sellers**. The buy marker earns only 55 on its own, below the 65 whale-classification threshold. It nevertheless inherits the selling-driven score of 73. The trigger says `Whale buy ($1.93M)`, using total two-sided whale volume as though it supported the buy label.

**Impact:** A recent opposing print can reverse the narrative and satisfy a threshold using intensity from the opposite side. This is more than a tooltip discrepancy.

**Recommended correction:** Keep aggregate flow and individual print direction/intensity separate. Resolve conflicting evidence explicitly. If a print drives the classification, use that print's own score and notional. Do not describe total two-sided volume as directional buying or selling.

The screenshot's simultaneous buyer-dominant flow and sell print are individually possible. The defect is how the classifier combines such conflicting inputs.

## 3. Medium: identically labeled chart and scanner VWAPs use different calculations

The screenshot shows:

| Horizon | Chart | Scanner tooltip | Difference |
| --- | --- | --- | --- |
| 7D | 84,476 | 84,800 | 324 (~0.38%) |
| 30D | 79,831 | 79,952 | 121 (~0.15%) |

`web/src/services/scanner-service.js:543` computes raw HLC3 volume-weighted averages. `web/src/chart/vwap-bands.js:90` defaults to smoothing gain 0.05; lines 231–243 smooth the raw average before plotting. The 7D/30D presets retain this smoothing. Both use the dedicated 4h source, so selecting a 2h display does not alone explain their disagreement.

The source proves a benchmark mismatch; the exact screenshot differences can also include timing and forming-bar effects. Consequently a scanner support/resistance decision need not correspond to the displayed line.

**Recommended correction:** Share the benchmark calculation, or explicitly label raw versus smoothed VWAP and make clear which drives scanner classifications.

## 4. Medium: observations omit the CVD timestamp needed to audit freshness

`getFreshCvdValue` uses `entry.barTime` to determine the closed 1h bar's eligibility (`web/src/services/scanner-service.js:112`). Observation capture instead reads only `timestamp` or `time` at line 2162.

All **407 current-revision observations with non-null CVD have `cvdTimestamp: null`**. The projected input preserves the scalar CVD value, so classification can replay while its ingestion-time freshness decision cannot be independently checked.

**Recommended correction:** Capture the source bar's open time, interval, close time, receipt/verification time, and eligibility result. Preserve these before projecting the input down to a scalar.

## What the screenshot, logs, and replay do establish

- Replayed **444 current-revision observations across 12 sample buckets**, comparing 21 score, classification, readiness, and factor fields: **9,324 comparisons, zero differences**. Excluded 1,007 legacy records without the current revision tag. This checks the pure classifier against captured inputs; it does not replay hydration or prove source accuracy.
- Recalculated the screenshot's BTC factor combination: **63**, matching the displayed score. A B-grade WATCH is allowed by the existing activity score and archetype rules.
- At the latest capture, **35/37 markets are labeled core-ready**. GRAM and xyz:SKHY lack the complete long-horizon VWAP set. Readiness counts are subject to finding 1.
- ZRO's initial missing sources became available by 16:00. Startup chart readiness and full scanner hydration are different milestones: the console reports 69/69 default charts at 15:38:52 and completion of the broader warm pass at 15:59:32.
- The console confirms successful production build/signing and accepted observation POSTs. The supplied excerpt contains no journal write rejection.
- WebSocket resets and heartbeat timeouts recover, with subscriptions restored. System-wake warnings report delayed ticks of 1m33s, 5m3s, and 3m46s. The missing 17:45/18:00 observation buckets and delayed 18:15-bucket capture at 18:27 are consistent with suspension/network interruption. These logs do not prove lossless data recovery.
- The 64 permanent candle-feed cap and later 65 candle subscriptions can coexist with an additional active chart subscription. The cap makes reliable background tail repair especially important.
- The live health check during review reported ready, market WebSocket connected, API healthy, and Bybit ready with 279/279 topics and zero rejected topics. A healthy connection does not establish scanner input freshness.
- The screenshot's chart CVD (~0.41) and scanner CVD (+0.362) use different timeframes/closed-bar conventions; the numerical difference alone is not a proven error.
- The repeated Treasury headline in the news panel is visible, but this review did not establish that it was double-counted in the exact screenshot's scanner score.

## Limits and next work

The supplied console is server output, not a captured browser developer console. No browser-exception inspection or new long-running sleep/wake experiment was completed. Existing test results from the earlier audit are not evidence that the newly observed defects are fixed.

Prioritize candle finalization/freshness and whale evidence separation, then align the VWAP benchmark and expand CVD provenance. Regression checks should cover a background market crossing a 4h boundary, repeated HTTP success with unchanged partial data, sleep/wake recovery, and opposing marker/aggregate flow. This review added documentation only; runtime fixes and a subsequent rebuild remain outstanding.
