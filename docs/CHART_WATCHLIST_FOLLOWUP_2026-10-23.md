# Watchlist chart history follow-up — October 23, 2026

The operator reported a slow first HYPE 15m chart load despite HYPE being in the
watchlist. Background preparation was running, but historical depth did not
guarantee a current tail on that timeframe. This follow-up reviews the earlier
[chart loading audit](CHART_RENDERING_UX_AUDIT_2026-10-23.md).

## Findings and repairs

1. **Watchlist coverage outlived its recent data.** The startup log admitted
   61 markets at 4h and capped permanent candle feeds at 64. The coordinator's
   depth predicates then skipped already-covered series. In the snapshot saved
   immediately before the reported HYPE switch, HYPE 15m had 5,572 rows but its
   last row opened October 22 at 21:45 UTC (14:45 Vancouver), the previous day.
   HYPE's independent 4h indicator preparation did not refresh its 15m chart.
   The running server's metrics showed 342 hydration hits and 698 pending
   probes, confirming that preparation existed without establishing readiness
   for every display timeframe. These are aggregate observations, not a measured
   breakdown of the operator's exact click latency.

   Added a synchronous, budget-paced watchlist tail refresh for the timeframe(s)
   connected clients use. It runs after display warming and before reference,
   deep-interval, and retention-deepening work. It retains the admitted union's
   coin limit, deduplicates watchlist entries and active intervals, skips fresh
   tails, and avoids speculative outage refresh. Existing depth/gap paths still
   own missing histories. The store overlaps the uncertain recent suffix while
   preserving historical coverage and the honest unavailable-feed flag.

2. **Sparse histories caused redundant reads.** Cache eligibility insisted on a
   recent candle even when REST had just verified that no recent trades existed.
   The inline completion walk also ignored explicit backend coverage, forcing
   an extra older-history request for short listings and closed markets. Recent,
   gap-free backend evidence now satisfies freshness and covered display depth.
   Unknown evidence retains the existing row-based checks; expired evidence
   still requires refresh. An empty array never becomes a usable chart cache.

3. **Some blank-load failures required another click.** The service scheduled
   automatic recovery for startup, throttle, gateway, and several named network
   errors, but omitted HTTP 500 and other transport failures. A server deadline
   returning HTTP 504 with `request canceled` could also be mistaken for a user
   abort. Transient failures and deadlines still owned by the active selection
   now use the existing backoff. HTTP 400 rejection, actual aborts, and
   superseded selections do not start recovery traffic.

4. **Hover preparation fetched the wrong chart.** `hover-prefetch` called
   `requestChartCandles(coin, timeframe, {background: true})`, but that adapter
   forwarded three arguments to a service accepting one options object. The
   requested coin/timeframe and background flag were silently ignored, so it
   could reload the active chart instead of preparing HYPE. The adapter now
   normalizes positional calls into the service object and preserves existing
   selection-object calls, their cancellation signals, and request tokens.
   An integration regression checks the HYPE 15m prefetch lane, HYPE cache
   residency, and unchanged active BTC selection/candles.

5. **Fast revisits postponed CVD repair.** The expanded HYPE browser run exposed
   a cached 2h chart with 59 completed fallback buckets while its other
   timeframes had already acquired verified source deltas. Leaving a timeframe
   canceled its repair timer; revisiting started another 30-second grace period.
   Eligible cached revisits now schedule an immediate deferred upgrade after
   painting their candles, while retaining the per-series cooldown, bounded
   retry ladder, and selection cancellation. Initial cold source preparation
   keeps its existing grace period. This changes repair scheduling, not CVD
   calculations. Tests cover successful deferred enrichment, no initial
   blocking fetch, no repeat request after success, and selection cancellation.

## Operating limits

Readiness certifies the default 4h chart's history and CVD sources. Other display
timeframes and deeper retention are prepared after admission. The browser's
accepted-watchlist hydration separately prepares the 4h RVWAP source, not every
display chart. Permanent candle feeds remain capped at 64.

The coordinator reconciles every 60 seconds and uses the existing shared weight
budget. Refresh can take longer under contention; a new timeframe, a long idle
period, or rapid selection can still require visible REST. This change does not
promise that all watchlist charts are fresh at every instant. No candle rendering
or indicator formulas changed; the installed v5.2.1 typings were checked locally.

## Verification and release

The first expanded HYPE run passed 767 checks but failed CVD enrichment/parity
checks for the cached 2h series and recorded one HTTP 504. It preceded the final
hover/CVD scheduling fixes. A follow-up passed all 776 chart/HYPE checks but its
HTTP-error gate still rejected one 504. The harness already treated recovered
502 gateway failures separately from application errors; it now applies the
same recovery gate to 504 deadlines on the two upstream proxy endpoints. Final
chart health, valid candles, one chart root, clean runtime, and successful
settlement remain required. Application HTTP 500 and static-resource 504 errors
remain fatal. A policy regression enforces this distinction, and failing candle
responses now record coin, timeframe, urgency, and elapsed time for diagnosis.

Final release acceptance passed:

| Check | Result |
| --- | --- |
| Complete frontend suite | **1,945 tests / 199 files passed** |
| Latest targeted API/cache/ownership checks | **37 tests passed** |
| CVD/session/service regression checks | **91 tests passed** |
| Complete backend race suite | **Passed**, fresh `-count=1` run |
| Backend vet | **Passed** |
| Smoke harness | **14 tests passed** |
| Expanded live chart/HYPE run | **777 checks passed**, zero failures |
| Recovery fault injection | **8 gates passed** |
| Release consistency | Artifacts unchanged during both final live runs |
| Signature and compression | Signature valid; all **84** gzip/Brotli variants match source |

The final chart run covered every visible timeframe, five DPRs, history/zoom/
drag/resize and rapid selection, plus HYPE CVD captures and cross-timeframe
consistency. It ended with one chart root, zero rejected updates, no runtime or
HTTP failures, and no recovered gateway failures. Recovery separately verified
failed subscriptions, rapid selection, controlled upstream status changes,
delayed history merging, and downstream reconnect. Both used isolated state
without copied credentials; funded trading was not tested.

The sandbox initially prohibited `httptest` from binding temporary local ports;
the approved unrestricted race rerun passed. Production frontend build and the
Go 1.26.9 backend rebuild passed. The server was signed and verified. Current
frontend entry: `/dist/main-AMWOWWKU.js`.

Removed **96 obsolete hashed bundles (3,766,994 bytes)**, approximately **1.1 GiB**
of disposable review Go cache, generated test cache, Finder metadata, and
task-owned raw reports/logs after preserving compact evidence. The current
42-asset graph has no obsolete hashed outputs. Offline dependencies, saved
application data, and the operator's running process/PID were preserved.

Exact source/release hashes, compact gate details, and diagnostic observations
are retained in [the evidence file](CHART_WATCHLIST_FOLLOWUP_2026-10-23.json).
The workspace has no Git metadata; this was a source, persisted-data, regression,
and live behavior review against the earlier dated audit records.

Restart the normal launcher and refresh browser tabs to activate the rebuilt
backend and current asset graph. Preparation remains budgeted and best effort;
it does not guarantee instant loads for every coin/timeframe or suppress later
authoritative corrections and source enrichment.
