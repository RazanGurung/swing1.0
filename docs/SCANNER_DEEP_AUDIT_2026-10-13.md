# Scanner correctness, data meaning and scoring audit — October 13, 2026

The scanner has strong source-age, candle-finalization, ranking and recovery
guards. Its current tests pass. This deeper audit nevertheless reproduced six
data/ranking edge cases and identified several scoring assumptions that those
tests do not validate. The most important distinction is between correctly
computing an indicator and correctly interpreting it as directional evidence.

This document preserves the **pre-repair audit baseline** and its reproduction
witnesses. At that stage production source, release bundles and the operator
process were unchanged, and the six findings were open. The subsequent user-
authorized [October 13 repairs](SCANNER_REPAIR_2026-10-13.md) implement F1–F6,
correct pool attribution and labels, and make oscillator-only distance hypotheses
WATCH. The audit evidence JSON and saved-history backtest remain historical;
their old behavior and source line references must not be read as current results.
See the repair report for fresh regression, build, live and cleanup evidence.

## Source boundary: Bybit is strictly for liquidations

This applies throughout the codebase, including scanner, chart, Jev, bot,
research and recovery paths. Bybit may supply liquidation records, their
display, liquidation activity/side/burst aggregates and liquidation-related
context. Instrument discovery, mappings and diagnostics support that feed only.
It must not supply general prices, candles, books, ordinary trades/whale flow,
CVD, volume profiles, funding, positions, account data or execution inputs.
Liquidation-event coordinates must not seed general market-price caches.

The current source boundary is intact. The Bybit integration publishes only
the `liquidations` channel. Browser ingestion writes `marketLiquidations` and
`liquidationCache`; it does not write mids, snapshots, candles, trade-flow or
wallet caches. Its scanner consumers are liquidation scoring, squeeze
classification and liquidation-derived sweep context. The chart consumer is
the liquidation overlay. Jev's ordinary market inputs do not come from Bybit.

Bybit's event `p` is a bankruptcy price and `S` is the liquidated position side;
the existing side inversion is correct. This is documented in the official
[all-liquidation schema](https://bybit-exchange.github.io/docs/v5/websocket/public/all-liquidation).
At the pre-repair baseline, the scanner lost the distinction between a liquidation reference
coordinate and an observed execution/rejection price; see F5 below. The
source boundary permits liquidation logic, but does not establish a price
crossing that the event did not measure.

The contract is recorded in [Architecture](ARCHITECTURE.md#bybit-source-boundary),
[API](API.md#market-wide-liquidations-feed), the main [README](../README.md),
the [scanner guide](../scripts/scanner_validation/README.md#repository-wide-bybit-boundary)
and the [liquidation guide](../scripts/liquidation_validation/README.md).

## Evidence and scope

Reviewed the complete scanner classifier/universe evaluator, incremental
aggregates, source policy/hydration, CVD producer/merger, market snapshot and
fallback writers, price/trade/liquidation/wallet ingestion, Jev delivery,
scanner/detail rendering and the Python validation/backtest path. Repository
search and producer-to-consumer tracing checked every non-test Bybit reference.

| Check | Fresh result |
|---|---|
| Full frontend suite | 191 files / 1,833 tests passed |
| Initial scanner/CVD/wallet/render subset | 10 files / 268 tests passed; included in the full run |
| Python scanner validation | 85 tests passed, including 2,000 classifier and 3,000 weight-boundary JS/Python comparisons |
| Existing Go CVD/source/scan regressions | 39 functions passed under the race detector |
| Additional existing Go oscillator regressions | 2 functions passed under the race detector |
| Bybit parser, side/mapping, provenance and acknowledgement regressions | 12 functions passed under the race detector |
| New isolated Go semantic probes | 3 probes passed: dependency revisions, oscillator sign and effective-bar lag |
| New stateful candle/cache differential probe | 5,600 comparisons across 350 scenarios passed |
| Isolated JS reproduction witnesses | 15 cases recorded; assertions reproduce the reported behavior |
| Read-only saved-history replay | Seven markets; 1,636 directional events, 776 at score ≥60, including 192 score-qualified holdout events |

The stateful probe compares a reused scanner indicator cache with an independent
fresh-coin evaluation after tail/prefix/delta corrections, malformed-volume
insertion and recovery, source-gap/expiry transitions, row growth, live-tail
expiry and UTC week/month/year boundaries. It normalizes coin identity and the
harmless difference between a null indicator container and an empty initialized
container. All populated indicator evidence, scores, directions, explanations,
readiness and ranking are compared exactly. It found no material incremental
cache divergence. Both evaluations use the same production formulas, so this
does not establish that those formulas have the right economic interpretation.

The Go semantic probes use an overlay backed by temporary files, leaving the
production/test source tree intact. Compact outputs and reproduction witnesses
are retained in [audit evidence](SCANNER_DEEP_AUDIT_EVIDENCE_2026-10-13.json).
The fresh historical report is retained [separately](SCANNER_DEEP_AUDIT_BACKTEST_2026-10-13.md).

## Reproduced implementation findings

### F1 — Medium: estimated baseline combines an old mark with a repriced change

Locations: `web/src/services/scanner-service.js`, `computeVwapMetrics`
(approximately lines 327–339) and `evaluateMarketUniverse` (2896–2905).

The universe correctly reconstructs the previous-day price from snapshot mark
and snapshot change, then reprices the daily change to the latest mid. The
classifier's estimated baseline reconstructs the open again using the **old
mark divided by the new change**. Those values refer to different observations.
The universe supplies no explicit session VWAP, so this estimated path is used
even when rolling VWAP references are available elsewhere in the classifier.

Witness: previous-day price 100, snapshot mark 100/change 0, current mid 110.
Daily change correctly becomes +10%. The intended `(open + 2*current)/3`
baseline is 106.6667. Actual baseline is 103.6364 because the second calculation
uses `100/1.10` as the open. The estimated band factor becomes **81 rather than
52** and reports a breach that the same formula with the correct open does not.
With complete source data, the example's overall score is **88 rather than 84**.

Repair direction: preserve the reconstructed previous-day price through the
classifier, or derive it from the same current price that the daily change
describes. Preserve the existing estimate and weights while correcting the
observation pairing. Test mark/mid divergence in both directions.

### F2 — Medium: percentage-only fallback can apply a move twice

Locations: `web/src/services/market-24h-polling.js` candle fallback;
`web/src/state/market-state.js`, scalar branch in `setAssetSnapshot`;
`scanner-service.js`, live change reconstruction.

The candle fallback returns a new change percentage. The scalar snapshot writer
retains older mark/volume/OI/funding metadata and its age, but overwrites change.
Reconstructing the baseline from that hybrid snapshot is invalid while the old
metadata remains within the scanner's five-minute eligibility period.

Witness: a retained mark of 100/change 0, a current mid of 110, and a fallback
computed from candle closes 100→110. Before fallback, the scanner reports +10%.
After adopting the scalar `10.00`, it computes `100/1.10` as the previous-day
price and reports **+21%**. The complete-source fixture rises **88→96** with no
additional market move. Source age is not renewed, so the bad pairing lasts
only while the retained metadata remains eligible.

This needs a percentage-only fallback while a rich snapshot is still eligible;
ordinary successful rich snapshot refreshes do not take this path. A backend
cached-context failure may already age out the row before fallback, but an HTTP
failure/empty response can reach it sooner.

Repair direction: adopt percentage and its corresponding price/baseline
together, or keep the display-only fallback separate from scanner rich
metadata. Retaining source age alone does not preserve value consistency.

### F3 — Medium: CVD revision does not identify all consumed source data

Locations: `cmd/server/cvd_scan.go`, reading construction;
`internal/infrastructure/candlecache/store.go`, proof revision;
`internal/infrastructure/candlecache/cvd.go`, serve-time enrichment;
`web/src/services/cvd-alert-monitor.js`, same-bar merge.

The scan's `sourceRevision` belongs to the 1h display series. Its result also
consumes independently repaired 5m/30m series. Enrichment is computed at read
time; repairing those dependencies need not advance the 1h revision. The
browser rejects an equal-revision replacement for the same closed bar.

The actual Go store probe keeps 1h revision **42**, introduces a verified 5m
dependency, and produces oscillator **0.184849517→0.214288020** and current
weekly proxy delta **−140→−252,000** for the same latest closed bar. The browser
merge witness rejects a changed oscillator/weekly companion at revision 42.
An existing weekly companion is not refreshed in the equal-revision branch.

A later 1h tick/REST revision or a newer bar normally resolves this; the issue
matters while the 1h source is unchanged or its feed is shed. Persistence
retains series revisions, so a normal restored restart is not automatically a
revision-reset failure. Dependency identity is the stronger confirmed finding.

Repair direction: version the complete derived reading, including dependency
data/health, or publish a derived result identity. Preserve rejection of truly
older observations and keep alert crossing hysteresis separate from correcting
the scanner's reading for the same bar.

### F4 — Medium: qualifying absorption is self-conflicting by construction

Locations: `scanner-service.js`, `computeWhaleFlowScore`,
`isWhaleAbsorption`, initial `setupEvidence.hasConflict` and `opposingWhale`.

An absorption candidate needs a sell print, price above that print, ALL-trade
buyers and no seller-dominant whale aggregate. With no directional whale
aggregate, the sell print becomes `dominantSide: sellers` and is subsequently
reported as opposing the long. With buyer-dominant whale flow, the same sell
print disagrees with that aggregate and sets `hasConflict` instead.

Two complete 5/5 fixtures reproduce **ABSORPTION LONG / 80 / WATCH** and
**ABSORPTION LONG / 95 / WATCH**. No independent opposing CVD, news, wallet or
Jev evidence is present. The first says “opposing whale flow” even though the
whale aggregate is empty. Every valid production absorption case follows one
of these two branches, so it cannot become a coherent candidate under the
current conflict rules.

Repair direction: distinguish the print used to define an absorption hypothesis
from independent opposing aggregate flow. If all absorption is intentionally
WATCH, encode that as an explicit conservative policy rather than a false flow
conflict. Retain real seller-flow, wallet, CVD and Jev opposition.

### F5 — Medium: bankruptcy coordinates become executed-price sweep evidence

Locations: `internal/handlers/websocket/liquidation_feed.go`,
`parseBybitLiquidations`; `scanner-service.js`, executed-liquidation branch of
`computeLiquidityPoolScore` and sweep guidance.

The producer correctly preserves `venue: bybit` and `priceKind: bankruptcy`.
The LIQS renderer preserves the distinction too. The scanner checks only
`priceComparable !== false`, recency, distance and side before claiming a
sweep/rejection. Ordinary same-symbol Bybit bankruptcy coordinates pass that
check; ETF proxy coordinates are correctly blocked.

Witness: current HL price 100, reported Bybit long liquidation reference 99,
estimated event notional $200K, one minute old, flat daily change. The scanner
emits **LIQ SWEEP REV / LONG / 78 / CANDIDATE** and says an “executed
liquidation” occurred “at $99”, then treats that coordinate as an invalidation
level. Neither price scale comparability nor the liquidation event establishes
that Hyperliquid traded through and rejected 99.

Repair direction: continue recording Bybit liquidation activity and using it
for liquidation-related intensity/context. Preserve bankruptcy provenance in
scanner evidence; require actual appropriate price-path evidence before
claiming a price rejection. This does not require using Bybit for any other
market-data purpose and does not require removing it from liquidation scoring.

### F6 — Low: a global 30-row gate suppresses independently usable horizons

Location: `scanner-service.js`, the `scannerCandleRows.length >= 30` gates
around derived indicator calculation/replacement.

Individual VWAP/profile helpers can calculate from five valid rows. Sparse
markets are intentionally supported through verified requested-range coverage.
The outer gate nevertheless withholds every candle-derived input when fewer
than 30 actual rows exist, regardless of the verified coverage span.

A 24-row fully verified sparse fixture contains enough in-window data for
90D VWAP=100 and other independent calculations, but returns no derived
indicators. Its near-term windows remain genuinely insufficient; this finding
does **not** imply that the market should be declared fully ready. It means
available longer-period evidence is unnecessarily discarded. Newly listed
high-liquidity markets can likewise have usable short horizons before 30 bars.

Repair direction: assess each horizon independently and keep real minimum
sample/coverage requirements. Do not substitute a short available history for
a longer required history just to clear readiness.

## Scoring and read-accuracy review

### L1 — CVD distance sign is not signed delta direction

The backend/browser oscillator computes a normalized, amplitude-scaled
**price minus a price-scaled CVD proxy**. Positive distance does not mean positive
delta, buying or accumulation. This is a property of the formula, not a Go/JS
parity error.

Using more than 90 days of flat-price candles, every proxy delta +100 produces
oscillator **−0.400**; every delta −100 produces **+0.400**. The universe then
returns, for complete 5/5 otherwise equal inputs:

| Signed OHLCV proxy | Oscillator | Scanner read | Score/status |
|---|---:|---|---|
| Positive | −0.400 | Long VWAP support opposed by CVD | 71 / WATCH |
| Negative | +0.400 | Bullish `CVD LONG` candidate | 75 / CANDIDATE |

The weekly price comparison is flat, so weekly divergence/trend guards do not
correct this example. Existing text correctly warns that the oscillator is not
signed taker flow, but the classifier still uses its sign as general directional
support/opposition and as a bullish/bearish divergence candidate.

For accurate reads, retain the oscillator as a distance/intensity feature.
If direction is intended to describe volume evidence, use explicitly measured
proxy delta/trend and a matched price horizon. If the distance sign is intended
as a standalone predictive feature, validate that interpretation by archetype
and regime. **Do not blindly flip the oscillator sign:** the distance also
depends on price position, ranges and normalization; one counterexample does
not validate an inverse trading rule.

### L2 — The latest closed oscillator contains a one-bar lag

`ComputeCVDOscillator` uses the preceding bar's close/scaled proxy for each
point. `LatestClosedCVDOscillator` then selects a closed point. A final-bar
mutation from close 100→200 and delta +100→−1 billion leaves the emitted
latest value unchanged in the isolated probe. Weekly CVD includes that final
bar, so the two readings have different effective observation times.

The scanner's three-hour age-after-close allowance is measured from the output
bar, making the underlying distance observation approximately one hour older
again. This lag matches the chart and may be intentionally conservative. It
should be explicit in freshness explanations and assessed before using the
reading to oppose current direction during a fast reversal. Removing the lag
would alter the indicator contract and requires validation, not a casual fix.

### L3 — Confluence counts correlated manifestations of the same evidence

The multiplier counts factors ≥45 as independent. That assumption does not
hold universally:

- With mark=current and no explicit VWAP, the estimated baseline displacement
  is exactly `100*x/(3+2*x)`, where `x=change24h/100`. Price extension and that
  baseline are two transformations of the same daily-change input.
- One executed liquidation can activate liquidation intensity and the
  sweep/pool factor. It is one event, even when two factors describe it.
- Rolling VWAP, profile levels and the CVD price-distance oscillator share
  candle/price information. Different calculations are not automatically
  independent evidence.
- Contrary factors increase raw magnitude too. The later conflict/ranking
  guards are therefore essential; a high composite does not mean aligned flow.

The current intensity policy can intentionally count several elevated
features. It should be described that way. A directional-confluence score
would need provenance/group-aware counting or empirical covariance/ablation
validation. Keep that distinction separate from the existing intensity number;
there is no evidence here for a particular replacement set of weights.

### L4 — Optional evidence makes comparisons depend on inspection/coverage

Five-core-input readiness does not include live ALL/WHALE flow, wallets, news,
Jev or liquidation-feed health. A missing stream and an observed zero event can
both become a zero optional factor. “5/5” correctly means the specified core
groups, not that every directional input has been observed.

Jev requests are driven by the inspected coin/horizon; its scanner cache is
per coin and retains the most recently adopted signal. Equal core inputs in the
probe score **67 without requested Jev evidence** and **82 with a fresh 100%
BUY signal**, both complete candidates. This is the intended +15 adjustment,
but comparisons can change through which coins/horizons were inspected.
Selecting a chart timeframe can change the horizon of subsequent enrichment.

For fair global comparisons, use consistent optional-source/horizon coverage
or explicitly distinguish baseline intensity from locally available enrichment.
Expose unavailable observation state separately from measured zero. Do not
mark every no-event market provisional: inactivity with a healthy observed
source is valid. This is an evidence-quality issue, not a mathematical error in
the +15 calculation.

### L5 — Some labels describe stronger observations than their rules establish

`computeVolScore` observes daily turnover/absolute notional, not a change from
the market's historical volume baseline or a cohort median. A daily volume
$100M, OI $50M and daily move +2.6% can produce `VOL SPIKE` and “abnormal volume
turnover surge” without any historical volume input. Stable high turnover and
a new spike are indistinguishable to that function.

Likewise, proximity to support, an available-history low plus a rally, or a pump
near highs does not measure an actual hold, absorption, climax or rejection.
Existing CANDIDATE/WATCH wording limits many of these claims appropriately.
Keep the level/direction hypothesis distinct from an observed transition and
continuation. Prioritize truthful labels and explicit phase over stronger
confidence language or larger scores.

The baseline “bands” are estimated from daily movement, not observed standard
deviation. VWAP/profile calculations are HLC3/three-point OHLCV estimates, not
trade-level distributions. Preserve those qualifications when comparing them
with actual public-trade flow.

The backend's closed-session `closePx` is a **Hyperliquid 1m close at the
underlying venue's closing time**, not a cash-market underlying quote. The
mispricing factor therefore measures the same HL instrument's move from that
session reference. The classifier's “synthetic equity basis deviation” and
“underlying reference close” wording can overstate what was measured. Existing
neutral direction and non-executable-arbitrage language are useful protections;
describe the value as an HL closed-session gap rather than verified cash basis.
See [the owning API contract](API.md#market-mispricing-closed-session-hl-close-deviation).

### L6 — Weekly pace and temporal source quality need separate treatment

The divergence rule projects current partial-week delta and waits for one
quarter of the week for its weaker-delta comparison. Its trend rule compares
the unprojected current total with the previous full-week total. A positive
current delta with higher price can remain neutral early in the week and become
bullish later without a change in the sign of either input. This is a conservative
threshold policy, not necessarily a defect; a “trend” read is not purely a
current sign/pace read.

The preferred backend weekly companion uses finalized 1h observations. The
4h fallback may include a verified forming estimate. Data resolution/enrichment
can vary, and a current quote reprices a previously aggregated weekly delta.
News can be six hours old, a whale print an hour old, Jev a minute old and the
live candle estimate two minutes old. These are different valid observation
horizons, not a synchronized measurement of one instantaneous state. Source
method, effective time and confidence should remain inspectable.

## Dormant or lower-priority edges

The resting-cluster branch accepts `coinIndicatorCache.liquidationClusters`,
but this audit found no production writer populating it for the scanner. The
chart overlay does not publish its clusters into scanner state. These issues
are reproducible through the callable classifier, with no claim of present
live exposure:

- A $300K overhead pool with a $3M downside pool and a +1% move produces a
  LONG magnet hypothesis whose guidance borrows **$3M** from the downside and
  calls it overhead fuel. `poolNotional=max(overhead,downside)` is not the
  directional notional of the selected setup.
- A tiny nearby cluster outside the qualifying pool supplies the “nearest”
  distance while a $1M pool sits 4% away. Distance and notional do not identify
  the same evidence; the proximity bonus can likewise use an unrelated side.
- Any nonempty cluster array suppresses the executed-liquidation fallback,
  even when those clusters are irrelevant. Validate the two sources
  independently if a producer is added.

Scanner hydration selects up to 80 liquidity-qualified snapshots before
applying the evaluator's five-minute metadata-age filter. Retained stale rows
can consume preparation slots when the set exceeds that limit. This is a
capacity edge, not an observed live starvation result in this audit.

## Historical scoring check and its limits

The new saved-history replay uses the existing unmodified candle-only model,
seven available 2h series, shared chronological split, label purging, actual
input dates and assumed 10 bps round-trip cost. No downloads, active-data writes,
threshold fitting or scanner weight changes occurred.

| Intensity band | Holdout observations | Mean modeled 48h net return |
|---|---:|---:|
| 60–69 | 42 | +6.58% |
| 70–79 | 78 | +0.87% |
| 80–89 | 63 | −0.17% |
| 90–100 | 9 | −3.31% |

Higher scores do not show monotonic outcome improvement in this reduced replay.
The high-score sample is small; observations overlap, market windows differ and
archetype mixtures confound aggregate bands. The model uses simulated OI,
estimated daily volume and fixed funding and omits historical CVD, trade flow,
wallets, news, liquidations and Jev. It cannot validate the live scanner,
compare actual live 88 versus 96 candidates, or establish an optimal threshold.

Use this as evidence against calling intensity a probability or automatically
raising cutoffs. Accurate future calibration requires causal historical
multi-stream inputs, actual universe eligibility, fixed source/horizon policy,
market/archetype/regime breakdowns, realistic costs and separate untouched
holdouts. Do not infer that an exploratory favorable return validates a
particular missing feature or a short-side exhaustion assumption.

## What should be retained

Separate OI/volume qualification, upstream observation-age preservation,
confirmed closed-bar range proofs, source boundary expiry, full consumed-candle
signature comparison, UTC anchors, sparse no-trade coverage, isolated wallet
freshness/net-growth guards, ALL-versus-WHALE separation, bounded retries,
background evaluation, explicit conflicts and completeness-first ranking are
sound protections. The data and cache checks exercised them successfully.

Funding is converted from decimal to percentage points once and displayed as
hourly context, consistent with
[Hyperliquid's funding contract](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding).
Funding-only squeeze risk stays WATCH. Closed-session basis remains a neutral
reference gap, not an executable arbitrage quote. These distinctions should
survive any repair.

## Recommended repair and validation order

1. Correct observation pairing in F1/F2, preserve complete derived-source
   identity in F3 and remove the self-created absorption conflict in F4.
   These can be isolated correctness repairs without retuning weights.
2. Preserve Bybit's liquidation-only role and price provenance in F5. Verify
   that an event cannot alone create an observed HL sweep/rejection; retain
   activity/burst/side context and truthful liquidation displays.
3. Repair horizon-specific availability in F6. Add regressions that retain
   genuinely missing short windows rather than manufacturing full readiness.
4. Treat CVD sign, effective-bar lag, correlated confluence and unequal optional
   coverage as explicit model decisions. Validate each using independent
   ground truth/causal replay rather than mirrored classifier parity.
5. Keep the current raw intensity meaning unless an independently validated
   directional-quality measure is introduced. Audit labels and source quality
   before changing numerical weights, score cutoffs or archetype priorities.

The evidence supports targeted repairs and clearer interpretation. It does not
support claiming that any current or proposed numeric weighting is the
“most accurate” predictor.
