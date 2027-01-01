# Scanner accuracy and stability repair plan — September 28, 2026

## Implementation status

**Current scope (September 29):** The scanner is used for informational monitoring, not trading decisions. Outcome labeling and predictive calibration in this historical plan are optional research, outside current acceptance. Remaining implementation verification is recorded in [scanner implementation status](SCANNER_IMPLEMENTATION_STATUS.md).

The user subsequently authorized implementation, tests, rebuild, live smoke, cleanup, and documentation. Source verification, wall-clock recovery, evidence attribution, indicator validation, CVD provenance, eligibility replay, and an executable-quote outcome-labeling tool are implemented. See [the validation record](SCANNER_REPAIR_VALIDATION_2026-09-28.md) for measured coverage and remaining acceptance limits. The assessment below preserves the pre-implementation investigation; its “current” findings describe that baseline.

Production score weights and grade thresholds were not fit or retuned. Full-history journal reconstruction, a real 4h-boundary/machine-sleep soak, collection of forward executable quotes, and walk-forward promotion remain follow-up validation/research work.

## Assessment

Finish the source-verification and recovery work before tuning scanner weights. The implementation contains partial fixes made after the September 27 live review, but its newest recorded run has almost no verified candle coverage. Passing classifier replay and unit tests has not established a working end-to-end scanner.

This document is an implementation plan based on source inspection, local regression runs, deterministic probes, and the existing observation journal. Runtime code was not changed, the app was not rebuilt, and no running server was restarted during this assessment.

Background:

- [September 27 implementation audit](SCANNER_AUDIT_2026-09-27.md).
- [September 27 live review](SCANNER_LIVE_REVIEW_2026-09-27.md).
- [Scanner specification and validation limits](../scripts/scanner_validation/README.md).
- [Exploratory historical results](../scripts/scanner_validation/BACKTEST_REPORT.md).

Treat the dated reviews as records of their respective versions. Several recommendations in the live review already have partial implementations in current source.

## Current implementation and completed work

The browser's `render/scanner.js` selects qualified markets, requests shared 4h hydration, evaluates the universe, renders cards, and captures observations. `services/scanner-service.js` resolves input eligibility, derives indicators, applies the pure classifier, and sorts results. Go owns candle history, budget-paced tail repairs, flow samples, and CVD calculation. The observation journal preserves projected classifier inputs rather than the full ingestion lifecycle. Python mirrors classifier scenarios; its universe adapter and candle-only backtest do not reproduce the live pipeline.

Retain the existing useful corrections: bounded 131-source cache, 80-market scanner hydration limit, three concurrent background requests, retry backoff, full-window indicator signatures, timed expiry of flow/Jev/snapshots, measured-zero CVD, liquidation-event versus resting-pool distinction, and one-second automatic render coalescing.

Current source also includes:

- Go `HydrateVerifiedInfoRequest` and a verification response header on the **hydrate** route.
- Frontend extraction of that header, post-boundary verification requirements, and suppression of unverified candle-derived factors.
- Separate aggregate and marker whale scores, conflict metadata, and directional notional.
- Raw scanner VWAP labels and an explicit tooltip distinction from smoothed chart lines.
- CVD bar/close/receipt timestamps and eligibility in observations.

These changes should be completed and tested, not reimplemented from the older review.

## Evidence and remaining defects

| Priority | Finding | Evidence and implication |
| --- | --- | --- |
| P0 | Candle verification is inconsistent across request paths. | `cmd/server/chart_candles.go` supplies `X-PEZ-Candle-Verified-Through` for hydrate hits, but `writeCandleSnapshotResponse` omits it for visible store hits and passthrough responses. `ensureRvwapSource` commits those arrays as complete/ready with `verifiedAt: 0`. A local mocked visible response reproduced that state; hydration rejects the same unverified response. An interactive refresh can therefore erase scanner verification metadata. |
| P0 | The newest journal shows failed coverage recovery. | Of 1,525 records, 74 carry `2026-09-27-live-fix`, in two 37-market buckets. Only 1/74 has `candleSourceFresh: true`; 0/74 is core-ready. The later bucket has 0/37 verified candle sources. The journal lacks response/error events, so it cannot identify every failure's cause. |
| P0 | Successful hydration has no autonomous expiry/boundary refresh timer. | `syncScannerHydration` runs from `renderScanner`. Success clears retry timers. A quiet, disconnected, or suspended browser depends on another event/render to expire displayed evidence and queue repair. Existing revalidation tests explicitly call `syncScannerHydration` after advancing time, so they do not establish autonomous recovery. |
| P1 | Freshness policies differ across layers. | Go requires REST evidence within two minutes; frontend eligibility and revalidation use fifteen minutes. Both also require verification after the current 4h boundary. These are different promises, and a boundary can invalidate all scanner sources together. Distinguish closed-history verification from the age of a forming estimate. |
| P1 | General taker flow can be described as institutional whale buying. | A deterministic classifier probe with ALL buys $20M, sells $1M, and no whale flow or marker emits `WHALE ACCUMULATION`, score 81 for the whale factor, and “Heavy block buy volume.” Its `totalWhale` is zero. |
| P1 | Winning whale evidence and explanations can disagree. | With $100K aggregate buys plus a same-side $2M print, the print raises the factor from 52 to 85, but `evidenceSource` remains `flow` and the trigger describes $100K. The opposing-marker overwrite is fixed; same-side provenance is unfinished. |
| P1 | Trigger text is selected independently of classification evidence. | A sell-print proximity/price case produces `ABSORPTION LONG` and `CVD absorb` with no CVD input. `isWhaleAbsorption` requires price above a sell print and positive 24h change; this alone does not establish passive institutional absorption. |
| P1 | Valid time coverage can hide invalid calculation coverage. | `hasCandleLookback` checks timestamps, while VWAP/VP calculations skip malformed OHLCV. A 550-row series with one invalid interior row still reports all five core inputs ready. Sparse or invalid history needs explicit usable-coverage semantics. |
| P2 | CVD eligibility does not prove finalized source data or delta quality. | The closed reading is selected by elapsed time; the oscillator falls back to `sign(close-open) × volume` when enriched delta is unavailable. The browser freezes the first value for each closed bar. A provisional source can become immutable without its quality being recorded. Audit this path before calling it confirmed flow evidence. |
| P2 | Indicator and score semantics still overstate measurement. | The fallback “24h VWAP” is `(implied previous-day price + 2 × current price)/3`, not a volume-weighted measurement. Macro extremes can be available-history extrema. Confluence counts factor magnitudes, including correlated price factors and potentially opposing evidence. |

The current built frontend contains the live-fix revision and verification-header reader. This rules out assuming that all missing coverage is simply an old frontend bundle. A new runtime check must still establish the actual server build and browser configuration.

## Implementation sequence

### 1. Complete the candle verification contract and restore coverage

Primary files: `cmd/server/chart_candles.go`, `internal/infrastructure/candlecache/store.go`, `web/src/services/api.js`, `web/src/services/rvwap-source-service.js`, `web/src/services/scanner-service.js`.

1. Give every candle response an explicit provenance contract: requested/verified range, REST fetch completion time, server clock, source revision/generation, interval, and gaps. Preserve the array API if useful, but document header semantics. A REST receipt must not finalize data outside its requested range.
2. Carry verification through visible store hits, visible passthrough, and hydrate hits. Obtain payload and verification consistently under the store's locking rules. Unknown verification stays unknown; never manufacture it from response time.
3. Prevent an unverified interactive refresh from presenting a source as verified or destroying usable provenance for unchanged rows. If rows change, invalidate verification for the affected suffix. Separate history-loaded, verification-pending, verified, stale, and failed states.
4. Expose provenance headers through CORS for supported separate frontend/API origins. Middleware currently does not expose the custom verification header; same-origin operation is unaffected.
5. Reproduce the journal's missing coverage on an isolated backend/browser and record why each request is pending or rejected: missing header, old verification, boundary crossed, history gap, transport failure, or budget delay. Confirm the deployed build before diagnosing.

Acceptance: header/metadata survives all three paths; selecting or refreshing a market cannot erase valid coverage; repeated HTTP 200 with old evidence cannot renew eligibility; warmed liquid markets recover verified indicators without manual chart selection. Record explicit reasons for sparse/new markets rather than requiring every market to satisfy 90D history.

### 2. Make refresh and finalization independent of market activity

Primary files: `rvwap-source-service.js`, `render/scanner.js`, candle-store repair/budget code, existing wake/connection lifecycle hooks.

1. Add one cancellable scanner maintenance scheduler driven by wall clock. Schedule each source's next verification, the 4h boundary, and relevant evidence expiry. Coalesce reevaluation with existing rendering; do not run full scoring per tick.
2. Preserve the current fifteen-minute frontend ceiling for the first contract repair. Then measure partial-bar staleness and budget cost before adopting a tighter live-tail cadence. Expose the policy from one backend contract/configuration rather than duplicating unexplained constants.
3. Track finalized closed history separately from forming OHLCV age. A live-price substitution must not imply fresh volume. Expired partial volume makes the live estimate unavailable; verified closed history may remain useful with explicit freshness state.
4. At a boundary, verify an overlapping suffix that includes the previously forming bar. A new WS bar is not proof that the old bar's final OHLCV arrived. Sleep/wake and reconnect immediately reevaluate eligibility and queue bounded repair.
5. Spread routine refreshes with jitter; retain per-series single-flight, three browser background slots, budget pacing, visible-chart priority, bounded retries, and cancellation when a source leaves the desired set. Account for scanner, watchlist, and CVD work together.
6. Accept a genuinely absent live bar only when upstream range verification establishes no trades. Distinguish that condition from an unresolved gap and a closed venue session. Do not invent volume or silently fill missing bars.

Acceptance: with market events stopped, evidence still expires and maintenance still runs; boundary and wake recovery cannot turn an old partial into finalized data; refresh work remains bounded across 80 sources and cannot starve the visible chart. Measure recovery latency, 202 retries, rate limits, queue depth, and memory over a full boundary and sleep/wake cycle.

### 3. Make direction, classification, and explanations use the same evidence

Primary files: `scanner-service.js`, `render/scanner.js`, `scanner_model.py`, shared parity fixtures.

1. Resolve an evidence record for each directional candidate: source kind, side, own score, own notional, source time/window, conflict state, and confirmation state. Choose the archetype and generate its trigger/guidance from that record.
2. Keep ALL flow, WHALE flow, and individual prints distinct. ALL-only flow can support order-flow context, but cannot claim block whale activity. When a same-side print drives the threshold, report its score and notional. Preserve the opposing-marker correction and expose conflicts without changing direction silently.
3. Replace unsupported “absorption detected” language with an explicitly described candidate unless price-sequence and flow evidence confirm it. Never emit a CVD trigger without eligible CVD. Proximity to a sell print and a positive daily move do not prove the causal sequence.
4. Emit explicit `setupDirection`, reason IDs, and evidence fields in output/observations, including ambiguous archetypes. Reuse that direction for Jev alignment, news adjustment, and later outcome labels.
5. Validate finite nonnegative flow notionals, accepted sides, bounded oscillator/conviction values, and marker eligibility at the input boundary. Pure-function compatibility fixtures must not define the live source contract.
6. Update the Python classifier and compare factor details, selected evidence, direction, triggers, and guidance as well as score/grade. Retain recorded CL/BTC conflict cases from the live review as fixtures.

Acceptance: ALL-only activity never claims whale accumulation/distribution; scores never borrow opposing evidence; trigger, notional, direction, and guidance identify the same source. Inputs near each archetype threshold and conflicting combinations have deterministic outcomes.

### 4. Report calculation quality and enable source-level replay

Primary files: candle/indicator readiness helpers, CVD scan endpoint/monitor, observation projection, validation scripts.

1. Require usable OHLCV coverage for each VWAP/profile horizon. Report valid/invalid/zero-volume rows, window bounds, verified gaps/no-trade ranges, finalization, and forming-estimate age. Sparse verified markets may use a clearly specified time-window calculation; do not silently describe fewer valid bars as complete contiguous history.
2. Keep the raw scanner versus smoothed chart VWAP distinction already implemented. Label all scanner horizons, including 90D. Share input validation and raw calculation where appropriate; changing chart smoothing is a separate product/math change.
3. Label the 24h fallback as an estimated price baseline and distinguish available-history extrema from lifetime extrema. Remove “favorable risk/reward” assertions where no entry, stop, target, or measured outcome establishes them.
4. Add CVD source revision, verification, enrichment coverage, and delta method. Verify whether oscillator polarity actually supports the current bullish/bearish claims. Require finalized eligible readings before freezing them; permit a controlled revision when an earlier reading was explicitly provisional.
5. Journal failed/stale source metadata and the raw latest rows even when excluded from scoring. Current observations use `scannerCandleRows`, which is empty when verification fails and therefore hides the rejected tail. Record source ages, eligibility/rejection reasons, flow sample count/capacity/span and connection epoch, selected evidence, backend/frontend versions, and capture errors.
6. Add an offline command that replays both ingestion eligibility and classification for the recorded version. Separate exact, legacy, truncated, and incomplete cases. Use source manifests/deduplicated history fixtures for derived-indicator replay instead of inflating every journal record with full history. Preserve the 256 KiB record and 256 MiB journal bounds.

Acceptance: invalid interior candles cannot produce full usable coverage; fresh versus finalized CVD and approximate versus enriched delta are distinguishable; a missing-source observation explains why; every exact replay case reproduces eligibility as well as classifier output.

Maintain the existing numeric badges and tooltip coverage preference. Do not reintroduce question-mark scores or provisional card badges. Missing or invalid evidence is excluded by the source contract, with reasons in tooltip/journal metadata.

### 5. Validate stability, then evaluate scoring changes

First run focused contract/regression suites, then the full frontend suite, Go race checks on shared candle/observation state, Python parity, and production build. Validate on an isolated port and observation path; preserve the user's live session and data.

Run a browser soak across at least one 4h boundary and a disconnect/sleep/wake cycle. Include 80 scanner markets, a full watchlist, active-coin switching, a shed candle feed, repeated unchanged responses, sparse history, malformed rows, and 429/5xx recovery. Verify source age/readiness transitions, no unhandled browser errors, bounded caches/queues, and no refresh burst after wake. Test same-origin and supported separate-origin header access.

After source correctness is established, collect point-in-time observations for outcome analysis. Keep current weights/grade thresholds as the baseline. Evaluate separate activity intensity, directional evidence, and data coverage; investigate grouped confluence for correlated factors and explicit conflict treatment as candidates rather than silently retuning production.

Build forward labels at 12h/24h/48h/72h using a defined tradable price after capture, explicit direction, realistic costs/funding where available, and MFE/MAE. Use chronological development, walk-forward, and untouched holdout periods with purge gaps for overlapping horizons. Compare simple baselines, readiness strata, archetypes, assets, and regimes; report sample sizes and uncertainty. The existing reduced backtest's higher-score holdout bands do not show monotonic improvement, so it cannot justify interpreting A/A+ as probabilities or tuning thresholds now.

Promote scoring changes only after repeatable out-of-sample improvement and sensitivity checks. Version the formula, eligibility contract, explanations, and dataset. Retain reproducible prior artifacts for rollback; never roll back a performance experiment by restoring a known freshness defect.

## Validation completed for this assessment

- Focused frontend: **5 files / 157 tests passed** (scanner service/audit/observations, market service, scanner renderer).
- Python scanner/backtest unit and parity suite: **54 tests passed**.
- Go: candlecache, services, HTTP handlers, and server packages passed (cached results).
- Latest-revision journal replay: **74 records × 15 fields = 1,110 comparisons, zero differences**. Fields include score, grade, archetype, trigger, ten factor scores, and readiness. This is classifier replay only.
- Local probes reproduced unverified visible-source commits, ALL-only whale labeling, print-driven score/flow-driven explanation disagreement, unsupported CVD trigger text, and invalid-row readiness.

No new browser soak, upstream trace, race run, full frontend suite, or release build was performed for this planning task. The cause of each missing live-fix source remains to be established in step 1.

Recommended first implementation batch: finish the verification response contract, instrument missing coverage, and add autonomous boundary/expiry maintenance with focused end-to-end regressions. Complete that batch before changing scoring semantics or weights.
