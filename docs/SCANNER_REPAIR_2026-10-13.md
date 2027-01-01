# Scanner accuracy repair — October 13, 2026

Revision `2026-10-13-scanner-accuracy` implements the six reproduced findings
from the [deep audit](SCANNER_DEEP_AUDIT_2026-10-13.md), adds maintained
regressions and corrects several evidence/label edge cases. Factor weights,
numeric decision thresholds and the price/CVD oscillator formula and one-bar
lag are preserved. Scores and ordering can change where incorrect inputs or
unsupported directional evidence were repaired.

## Completed implementation repairs

| Finding | Corrected behavior | Maintained coverage |
|---|---|---|
| F1: estimated baseline pairs old mark with repriced change | Reconstruct prior-day price from the current price and its own repriced change. Mark 100, mid 110, change +10% gives baseline 106.667 rather than 103.636. | `scanner-accuracy.test.js`: reconstructed value and score invariance under coherent mark substitution |
| F2: scalar fallback double-reprices the daily move | Update the display change cache while preserving a rich snapshot's mark/change/source-age pair. The 100→110 move remains +10%, rather than becoming +21%. | Scalar fallback through the real state writer and universe evaluator |
| F3: independent delta repairs hidden by unchanged 1h revision | Publish complete derived `resultId` plus computation-start `computedAtMs`; accept later distinct same-bar results, reject delayed observations and advance unchanged-result watermarks. | Real endpoint/store repair of 5m enrichment, unchanged 1h revision and changed oscillator/weekly/result identity; browser ordering and hysteresis tests |
| F4: absorption always conflicts with its own sell print | The print is the hypothesized absorbed event; independently opposing aggregates, wallet growth, weekly data, news and Jev remain conflicts. | Complete-core candidates with and without buyer whale aggregates; separate opposing Jev remains WATCH |
| F5: Bybit bankruptcy price treated as native execution rejection | Require native execution provenance for scanner price-rejection evidence. Retain Bybit liquidation notional, forced side and burst/squeeze context. Stamp QuickNode native fills with actual execution provenance. | Bybit/external/bankruptcy/incomparable exclusion, positive native execution and producer fill-price metadata |
| F6: global 30-bar gate suppresses usable verified sparse horizons | Use a common five-row entry minimum and each horizon's existing coverage/sample guards. A verified 24-row history supplies 30D/90D VWAP while undersampled 7D remains unavailable and readiness provisional. | Sparse verified history, gap rejection and cached/fresh differential replay |

Pool attribution now uses the active side's notional and its own qualifying
nearest distance, including the symmetric downside case. A tiny excluded row
cannot supply a proximity bonus. Nonempty irrelevant resting estimates cannot
suppress an independently observed native liquidation rejection. Both pool
sides remain inspectable; executed volume is not resting pool notional. The
current production scanner has no writer for resting `liquidityClusters`;
these fixes harden the callable path without introducing a new source.

Expired rich snapshots are filtered before the 80-market hydration cap and
scanner-universe CVD polling. Explicit mover/watchlist alert selection remains
independent of scanner qualification.

## Accurate interpretation and presentation

The oscillator measures **price minus scaled CVD**, not the sign of volume
delta. Generic oscillator-sign opposition is removed. Existing oscillator-only
reversal/follow-through hypotheses retain their numeric intensity/archetype
rules but remain WATCH through `cvd-oscillator-candidate`; matching weekly
OHLCV divergence uses `weekly-cvd-candidate` and remains eligible subject to
coverage and real conflicts. Compact cards and hover detail agree on WATCH,
including when ranking metadata is not supplied. This does not promote weekly
OHLCV estimates to measured signed taker flow.

The activity multiplier is unchanged; elevated factor counts can be correlated
and do not establish independent confirmations. Contested value-area fades
count observed whale flow, weekly context and Jev pressure, rather than treating
the oscillator sign as another volume-direction vote.

Internal `VOL SPIKE` and `MISPRICING ARB` enums remain compatible. Scanner
labels display VOLUME ACTIVITY and HL SESSION GAP; triggers say High turnover
and HL gap. Turnover has no historical spike baseline. The session gap compares
this Hyperliquid instrument with its Hyperliquid candle close at the underlying
venue's closing time, not an external official cash quote. Guidance makes these
limits explicit. Large-print and anchored-reference copy no longer claims
institutional identity merely from those observations.

The Python reference mirrors the repaired numeric, classifier and explanation
paths. Its reduced offline universe does not implement the browser's complete
freshness/hydration/ranking or live wallet tracker; cross-language equality is
scoped to the shared classifier and weights.

## Repository-wide Bybit contract

**Bybit is strictly for recording, displaying and processing liquidations and
liquidation-related context.** Discovery, aliases and diagnostics support only
that feed. Its events cannot populate ordinary market prices, candles, books,
trades/whale flow, CVD, profiles, funding, account/position or execution inputs,
including fallback and recovery. The full producer/consumer trace confirms
that integration publishes only the `liquidations` channel and writes only
liquidation caches. Composite liquidation factors retain that source meaning. Bybit USD activity uses
its reported liquidation reference/size; it is not Hyperliquid executed notional.
The isolated smoke omits credentialed QuickNode access; native fill provenance
is established by controlled producer/consumer regressions.

Bybit's bankruptcy coordinate is not an execution fill; comparability alone
cannot establish a native price crossing. See [the official event schema](https://bybit-exchange.github.io/docs/v5/websocket/public/all-liquidation),
[architecture boundary](ARCHITECTURE.md#bybit-source-boundary),
[API](API.md#market-wide-liquidations-feed),
[scanner guide](../scripts/scanner_validation/README.md#repository-wide-bybit-boundary)
and [liquidation guide](../scripts/liquidation_validation/README.md).

## Verification and release

All final checks pass on the repaired source and rebuilt release:

| Check | Fresh result |
|---|---|
| Frontend | 192 files / 1,860 tests passed |
| Python | 166 full-script tests; 85 scanner tests, including 2,000 classifier and 3,000 weight-boundary cross-language comparisons |
| Go | 750 top-level race tests / 22 packages passed; full vet passed |
| Stateful cache/correction replay | 350 scenarios × 16 steps = 5,600 exact cached-versus-fresh comparisons passed |
| Release | Offline frontend/backend rebuild, strict signature verification and all 84 compression variants verified |
| Live smoke | All 8 gates passed: harness tests, readiness, health, recovery, chart, scanner, book and unchanged release/harness artifacts |
| Browser checks | 8 recovery checks, 363 chart checks, 26 scanner checks and 42 book checks passed |

The scanner run lasted six minutes, including a one-minute background tab and
resume. Final hydration was 38/38 sources; 38 rendered cards carried
valid priority/status metadata. The new live CVD identity/order contract passed;
oscillator-only/funding-only/resting-pool hypotheses stayed WATCH. No scanner
page exceptions were recorded.

Sandbox-local socket/DNS restrictions blocked the initial full Go/live attempts;
the authorized unrestricted runs completed the entire suites. The first full
frontend run found two new regression failures: one underspecified fixture and
a WATCH fallback inconsistency. Both were corrected before the final complete
1,860-test pass and final frontend rebuild. Live criteria were not relaxed.

The signed backend is 26,196,768 bytes. Current frontend entry:
`/dist/main-7FGQ3WJE.js`. The operator on port 5001 was not restarted.
Fresh results and artifact hashes are recorded in
[the evidence file](SCANNER_REPAIR_EVIDENCE_2026-10-13.json).
The historical source/test/document patch was removed during the October 15
archive cleanup; pre-repair fingerprints remain in the evidence.

## Remaining limits

These repairs establish implementation/evidence consistency, not optimal
weights or predictive calibration. The audit's seven-market candle-only replay
remains a historical reduced-model diagnostic; it omits real historical
liquidations, flow, CVD, funding, news, wallet data and Jev, and it is not rerun
or presented as live acceptance here. It did not establish monotonic outcome
improvement with intensity.

The oscillator's preceding-bar lag remains explicit. Weekly trend still
compares a partial current-week total with the previous full week, while
separate divergence rules use elapsed-week projection. Optional source
coverage and selection-dependent Jev enrichment remain unequal. OHLCV CVD
and profile proxies are estimates. Derivative result ordering uses server
computation-start milliseconds; equal timestamps wait for the next poll.
Source revisions remain per-store series identifiers, not globally unique
history versions. No funded orders, credentials, overnight soak or actual
machine sleep are included in this bounded smoke acceptance.

## Activation and cleanup

Restart the normal launcher and refresh the browser to activate the rebuilt
frontend and backend together. The operator on port 5001 is left running;
live validation uses an isolated port 5002 runtime and temporary headless
browser profile without copied credentials or bot state. Compact evidence and the source/test/document patch are preserved. Removed
26 unused intermediate build assets (1,039,650 bytes) that are neither
current-release dependencies nor assets in the prior verified release. All 41
prior raw JS/CSS assets remain byte-identical for the operator's open tab.
Removed approximately 782.3 MiB of owned audit/test scratch,
including the reused race cache, probe scripts/raw output and Vitest cache;
then removed this task's backup/raw-report directory. The isolated runtime and
headless browser profile closed normally. Current release/compressed assets,
application data, vendor and installed dependencies are retained.

## Subsequent operator screenshots and documentation cleanup

The user subsequently reported running on port 5001 and supplied screenshots
at 12:47:03 and 12:53:26 PDT. BTC's score 67, HYPE's 71 + 2 = 73, wallet-size
arithmetic, partial growth/full exposure coverage, concentration and priority
ordering are consistent with the implementation. This later review adds no
production changes, rebuild or new live smoke. Screenshot consistency does not
attest the loaded backend binary, live-source freshness or predictive accuracy.
See [the detailed screenshot findings](SCANNER_SCREENSHOT_REVIEW_2026-10-13.md).
The historical documentation follow-up diff was removed during the October 15 archive cleanup.
The original repair patch and source/document hashes describe the earlier
repair stage; follow-up document hashes and cleanup checks are recorded
separately in `operatorScreenshotFollowup` within
[the repair evidence](SCANNER_REPAIR_EVIDENCE_2026-10-13.json).
