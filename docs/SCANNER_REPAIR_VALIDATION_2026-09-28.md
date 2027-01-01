# Scanner repair and validation — September 28, 2026

**Report cleanup (September 29, 2026):** Generated `performance-results/` reports were removed. The measurements below are historical summaries; named raw artifacts are no longer available in this workspace. Source tests and audit tools remain, and future runs may recreate the report folder. Production persistence in `data/` was retained.

## Result

**Current scope (September 29):** The scanner is used for informational monitoring, not trading decisions. Trade outcomes and predictive calibration are outside current acceptance. The later [implementation review](SCANNER_IMPLEMENTATION_STATUS.md) records passing checks and remaining full-history/recovery verification gaps.

Implemented the September 28 scanner repair work and rebuilt the production frontend/server. Validation uses isolated port 5002 with copied market data. The principal live failure was candle-budget starvation: one-call passthroughs charged the entire requested history span beyond the upstream 5,000-row cap, and charged canceled requests before admission. A goroutine dump showed repairs waiting behind an 829.65-second refill sleep. The estimate is now capped and charged after semaphore/lane admission; chunked background history retains per-chunk accounting. A restart probe also exposed repeated full-history CVD passthroughs on shed feeds; closed cache reads now avoid that pressure.

See [the plan](SCANNER_REPAIR_PLAN_2026-09-28.md), [original audit](SCANNER_AUDIT_2026-09-27.md), and [live review](SCANNER_LIVE_REVIEW_2026-09-27.md). Historical reports describe the prior implementation.

## Implemented behavior

- **Candle proof:** Visible store/passthrough and hydrate hits expose REST verified range, fetch time, retained coverage, unresolved gap, server clock, and revision. Store rows/proof are captured under the same lock; snapshots retain proof. CORS exposes the headers. Changed unverified interactive rows invalidate proof; unchanged rows retain existing proof without renewing it.
- **Separate ages:** Verified closed scanner history expires after 15 minutes; forming OHLCV estimates after two minutes. Verification must cross the current UTC 4h boundary, and a known range must include the preceding bucket. WS ticks and receipts cannot finalize a preceding partial. Hydration can supply closed history from a shed feed while the client excludes stale forming volume; visible charts keep the stricter tail policy.
- **Recovery:** One wall-clock timer checks expiry/boundaries without market messages and resumes on pageshow/online/visibility. Three browser background requests, retry backoff capped at one minute, deterministic refresh offsets, fourteen-minute backend renewal, a thirty-second unchanged-response attempt cooldown, single-flight, cancellation, and the 80-market/131-source limits remain. Pending responses expose coverage/gap/tail reasons and stored proof without renewing it. Stale probes avoid enriching discarded full-history payloads.
- **Evidence:** ALL flow cannot create a whale score. Winning qualifying prints use their own notional/direction/explanation. Opposing evidence stays explicit. Possible sell-print absorption requires observed buyer flow. Setup direction/evidence is explicit; neutral or ambiguous setups receive no guessed Jev direction. Compression/spike evidence is labeled volume activity.
- **Indicator quality:** Lookbacks require finite valid OHLCV and usable volume. Missing buckets require upstream requested-range proof. Short/sparse sources cannot claim 90D coverage from timestamps alone. Tooltips identify raw scanner VWAP, the estimated 24h price baseline, available-history extrema, and OHLCV profile approximations.
- **CVD:** Closed cache reads exclude the forming 1h bucket and carry existing proof independently of live-tail age, avoiding repeated 91-day REST refetches on shed feeds. Unverified closed readings remain provisional while suffix repair runs. Readings expose finalization, verified range, source revision, OHLCV delta method, and enrichment coverage. Provisional same-bar readings can be replaced; finalized readings are immutable. Provisional readings cannot fire confirmed-bar alerts. The oscillator estimates OHLCV delta, not signed taker flow.
- **Replay/outcomes:** Observations retain rejected raw tails, eligibility/rejection reasons, raw market/flow context, sample metadata, and selected evidence. Replay checks classifier output plus candle/CVD/flow eligibility. An offline bid/ask labeler computes explicit-direction 12/24/48/72h outcomes, costs/funding, MFE/MAE, and chronological development/holdout summaries with overlap purging.

Score weights and grade thresholds were not retuned. Scores can change when unsupported/stale/malformed evidence is excluded.

## Validation

- Full frontend: **163 files, 1,446 tests passed**.
- Python reference, cross-language fixtures, backtest and quote labeling: **60 tests passed**, including 38 classifier parity scenarios.
- `go test ./...`, `go vet ./...`, and race checks for candlecache, services, server, and middleware passed. Regression cases include capped passthrough debt, canceled-before-admission requests, persisted proof, prior-bar range coverage, and renewal before expiry.
- `make release` completed with bundled frontend and signed server binary.
- Final ten-minute active-tab scanner smoke: **10/10 checks**, **58 samples**, final bundle `main-QKBNTOL3.js`, and no page exceptions. Verified sources improved **1 → 45 of 45** in **350.8 seconds** from the first sample. Complete core-input readiness reached **45 of 45** after **536.6 seconds**. All 45 cards were present in the final DOM capture. Resume handlers reevaluated the scanner; visible BTC history returned 540 rows with separate 900,000/120,000 ms policies. `Summary` (removed raw artifact), `full browser report` (removed raw artifact), `rendered cards/state` (removed raw artifact).
- Earlier recovery probe: **9/9 checks**, **30 → 44 of 45** sources, final **25 of 45** complete core inputs. That target was activated near the end. Its remaining SOXL source recovered during the final run after the CVD/cache and retry corrections. `Earlier report` (removed raw artifact), `SOXL 200/proof` (removed raw artifact).
- Five recorded buckets: **225 observations**, **5,850 comparisons**, including **1,350 eligibility checks**, with **zero replay mismatches**. These preserve warm-up states rather than replacing earlier missing-input records with final ready results. The earlier recovered bucket contained 44 verified sources and 24 fully ready evaluations at capture time. `Replay` (removed raw artifact), `isolated journal` (removed raw artifact).
- Live CVD proof: BTC reported finalized composite OHLCV with enrichment coverage 1; ETH reported finalized directional OHLCV with coverage 0; SOXL reported finalized composite OHLCV with coverage approximately 0.988. All retained verified time and source revision. This demonstrates method disclosure rather than treating fallback as enriched flow. `Proof` (removed raw artifact).
- During final scanner recovery, 486 CVD series reads used the store; 277 recorded background budget waits were below the 6.4-second histogram boundary. The pre-fix dump showed an active 829.65-second refill wait. `Metrics` (removed raw artifact), `diagnosis` (removed raw artifact).

- Final chart browser smoke: **337/337 checks passed** against the same rebuilt server, covering chart lifecycle/interactions, scanner DOM, resources, and metrics. `Chart report` (removed raw artifact).

Build hashes and saved reports were listed in the generated artifact index, removed during September 29 cleanup. This document retains the measured summary.

## Limits

The short browser smoke uses live feeds, warm-up, actual resume handlers, proof, and numeric rendering. Unit tests simulate quiet expiry and 4h finalization, including 80-market hydration and malformed/sparse history. A real multi-hour boundary/machine-sleep soak and long-run memory/queue monitoring were not completed in this session.

The journal's two candle rows and manifest do not reconstruct full 90-day history. Classifier/eligibility replay is checked for complete repair-revision records; indicator derivation needs dedicated full-history fixtures. Older revisions and truncated/incomplete records are explicitly skipped.

No new executable-quote outcome dataset or predictive calibration is claimed. The labeler is fixture-tested; MFE/MAE summarize supplied quote samples rather than unseen path extrema; cost assumptions, absent funding, sparse groups, and overlapping observations remain explicit. Walk-forward comparison, untouched holdout evaluation, and weight promotion/rollback remain research work. Capture transport errors retain quiet retries; a complete capture-health dashboard/build-version ledger is not part of this change.

## Isolation and cleanup

The smoke server used copied candle/watchlist/extrema data and a temporary journal. Smoke browser targets used isolated profiles. Production data, signing keys, execution history, dependencies, and final build artifacts were preserved. Task-owned processes, profiles, temporary snapshots/logs, the test cache, and Finder metadata were removed after saving bounded reports. The saved journal replay and final build hashes were verified after cleanup. `Cleanup record` (removed raw artifact).
