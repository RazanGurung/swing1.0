# Historical study ingestion and failure-driven diagnosis

Covers the two recorded historical studies on Ubuntu and what the evolution engine does with them. Everything here is read-only with respect to the studies: nothing is written to their directories,
no market data or study rows are copied, and nothing is published to Fusion's proposal inbox.

## What is ingested

| Study | Reader | Contains | Can support |
|---|---|---|---|
| `~/historical-campaign-v1` | `studies.CampaignV1` | recorded forecasts and directional outcomes | calibration work only |
| `~/historical-intelligence-v2` | `studies.IntelligenceV2` | 42 weeks, 3,472 opportunities, seven arms, per-arm decisions and the study's level-1 sensitivity P&L bounds | calibration and the five diagnoses below |

`promotionlab study intelligence-v2|campaign-v1 <dir> [--sealed-from N] [--apply]` reads a study, registers it and prints the diagnosis. It is a dry run unless `--apply`; `--apply` writes only append-only
research tables (`ev_studies`, `ev_study_findings`, lineage, events, memory, provenance) in the controller's own database (additive migration 3, back the database up before the first run).

Ingestion stops (nothing is registered) when a week file is missing, a week's recorded checksum does not match its rows, the study's own summary cannot be reproduced from its rows (trades, Brier and P&L per
arm), an opportunity appears twice, or any slot is at or after the sealed holdout. Records of different studies cannot be combined in one experiment (`StudyPoolingRefused`), and two studies over the same
opportunities are recorded as one population (`population_digest`, `independence`): they share forecasts and outcomes, so their agreement is one observation. A study registered once and read again with
different content is refused.

The study README names an earlier "v1" directory as an invalid diagnostic trial that must never be combined with this study. The reader identifies a study by the digest of what it read, not by its name, and
never pools; it does not read any directory it is not pointed at.

## The five problems, diagnosed from the rows (read-only copy of the real study, 2026-12-29)

Each finding keeps probability/direction evidence and trade P&L evidence in separate sections. P&L is the study's level-1 sensitivity diagnostic for overlapping opportunities, not a portfolio return.

| # | Finding as reported | Reproduced | Diagnosis | Systematic? |
|---|---|---|---|---|
| 1 | ETH 66 trades, aggregate -346.63 | yes (47 independent trades in 13 weeks) | INSUFFICIENT_EVIDENCE: the week-resampled interval for mean P&L per trade (-18.6, +9.6) includes zero; ETH Brier 0.25101 (coin flip is 0.25) and accuracy 0.495 point to no forecast edge, which is calibration evidence only; leverage does not explain it (P&L per unit leverage is also negative); 73% of the losing P&L is in one regime; BTC made only 3 trades, so "ETH-specific" is undetermined | not established |
| 2 | Weighting changed 3,388 probabilities, no action | yes | NO_BEHAVIORAL_EFFECT: weights differ from each other by at most 0.8 percentage points, the largest probability change is 0.00046, 90% of opportunities are rejected because edge does not cover costs; Brier changed by +6e-8 (weighting very slightly worse) | not applicable |
| 3 | Risk limits consulted 314 times, no action changed | yes | NO_BEHAVIORAL_EFFECT: 314 = 69 trades + 245 rejections by the score hurdle after consultation; 0 actions changed; the arm uses flat equity and never requests leverage high enough to reach the limits, so it cannot show whether they would bind | not applicable |
| 4 | Removing missing-input penalties increased unprofitable trading | yes (46 added trades, -228.23, 23 wins) | UNJUSTIFIED_ENTRY observed but not attributable: the legacy arm also changed 3,388 probabilities (the study excludes it from attribution) and the interval for the added trades includes zero | undetermined |
| 5 | 52.17% win rate, negative aggregate | yes (36 of 69) | PAYOFF_ESTIMATION_ERROR: average loss 35.2 vs average win 26.5, so break-even needs 57.0%; five losses are 40% of all losses; the gap to break-even (4.8 points) is within one standard error at 50 independent trades; leverage allocation does not explain it | undetermined |

Overall: the study shows no forecasting skill (Brier 0.2509, directional accuracy under 50% for both assets). The 69 trades are a small, overlapping, noise-dominated sample.

## From diagnosis to follow-up

Per problem, an ordered list of hypotheses is evaluated. Corrections that remove recorded trades are evaluated exactly, walk-forward (a rule learns from weeks at least two weeks earlier and is applied to
the next week). Their financial verdict and calibration verdict are separate; a removal rule changes no probability, so its calibration delta is exactly zero, and `separate_verdicts` never lets a Brier gain
stand in for profit. Hypotheses that need other leverage levels, other exits or additional entries end in `REQUIRES_NEW_CAPABILITY` and are never estimated by scaling recorded results.

Real-study outcome (read-only copy): every removal rule was INSUFFICIENT_EVIDENCE (5 to 20 independent affected trades against the 30 minimum). The three rules learned from past weeks (asset, entry edge,
regime) had negative point estimates (-45 to -158): they removed trades that went on to win. The one fixed rule (skip entries on thin evidence) was +27.7 on 9 independent trades, with an interval that includes zero. A failed hypothesis is remembered by material identity, an equivalent one is not retried (`DUPLICATE_PROPOSAL`), and the next
alternative is evaluated, within a budget of three experiments per problem.

Follow-up experiment: at the observed accrual of about 1.2 independent trades per week, detecting a half-observed effect needs thousands of trades, so waiting is not a plan. The record says so and names what
would help: position-specific simulation of every opportunity (3,472 observations, not 69 trades).

Every verdict is capped at `AWAITING_PROSPECTIVE_VALIDATION`, `proposal_eligible` is false and `promotion_eligible` is false: the hypotheses were suggested by the population that evaluates them, which is recorded as
`SELECTION_EXPOSED`.

## Missing integration capabilities (stated, not worked around)

1. **Position-specific simulation inputs for untraded opportunities.** The study rows carry no entry/exit price path, so other leverage, other exits and additional entries cannot be priced. The shared simulator
   (`execution-lab/simulation`) exists but the study export does not reference the candle paths it needs. Required: an export of the opportunity-to-archive reference, not a copy of the candles.
2. **A matched arm that varies only the uncertainty penalty** while holding probabilities fixed (problem 4).
3. **Per-asset and regime eligibility, and a fallback-conditioned penalty,** are not approved Fusion tunables (Fusion accepts `min_edge`, `hurdle_usd`, `disagreement_penalty`, risk and economics parameters only), so those
   corrections are evaluated but reported as not deployable with existing parameters.
4. **Fusion's own entry-edge boundary** is not recoverable from the rows (it depends on per-row cost and volatility), so "could a probability change have crossed a decision" is answered only as "none did".
5. **Sealed holdout, prospective evidence, Track A:** untouched. No holdout outcome was read; the study's own range ends before it.

## ETH audit reconciliation (`promotionlab reconcile <study dir> --audit-csv <file>`)

`evolution/episodes.py` finds failure patterns from the primary rows without being told what to look for (direction asymmetry against the whole opportunity population, regime and trend structure, loss
clusters with leave-one-episode-out, leverage contribution, a chronological no-stacking replay, the uncertainty groups, and member consensus where member evidence exists). `evolution/reconcile.py` then
compares that discovery with an independent audit CSV. The CSV is `AUDIT_FIXTURE_NOT_PRIMARY`: it can verify and supply fields the rows lack, and it never changes the primary diagnosis (a test asserts that).

Against the real study and the 66-trade audit, 36 of 36 checks agree: 66 of 66 long, 33 wins, net -346.63, profit factor 0.70, regime table, leverage table, worst week (the 19th) -532.76 (see the denominators below) with +186.13 elsewhere, its worst day (2026-02-05, five trades at 2x/3x/3x/2x/3x, -322.35, found as a general concentration and not by date), 47 non-overlapping trades at -79.33, and the 23 / 43 uncertainty
split (+22.69 / -369.32, with all 43 rejected by the score hurdle in the legacy arm). A trade is assigned to its ENTRY day: the study slot is the decision slot and entry is two slots later, verified on all 66 trades.

What the discovery adds beyond the audit's table: over all 1,736 ETH opportunities, 77% lean long, forecasts average 0.5233 against a realised up rate of 0.5104 (a +1.3 point bias), and the pass rate to a
trade is 4.9% for long-leaning and 0% for short-leaning opportunities, so the one-sided trade list reflects selection and a small upward bias together; it does not by itself prove a model bias. The six members
agreed on the side on every selected trade, but their effective number of independent members is 3.96 of 6 (mean pairwise correlation 0.10), so consensus is real but weaker than the member count suggests.
That figure and the cost split (gross -243.61 before -103.02 of costs) and the fixed-1x alternative (-134.63, leverage effect -211.99) come from the audit fixture only: the primary rows do not contain
them, and they are reported as such. Leveraged P&L is never scaled into a 1x result.


## Corrections to the first reconciliation (denominators and the 3.96 figure)

**"Week 19 holds 74% of the losses."** The 74% is week 19's net result (-532.76) divided by the sum of the net results of the six ETH weeks that lost money (-719.96). Other denominators give other numbers, and
the report now carries all of them (`week_episodes.denominators` and `.shares`):

| Share | Calculation | Value |
|---|---|---|
| of the net results of losing weeks | -532.76 / -719.96 | 74.0% |
| of all gross losing trades | -532.76 / -1,161.14 | 45.9% |
| its own gross losing trades of all gross losing trades | -643.53 / -1,161.14 | 55.4% |
| of the aggregate net | -532.76 / -346.63 | 153.7% (the other 12 weeks net +186.13) |

Thirteen weeks had ETH trades and six of them lost money. No single "share of losses" is the right one; the aggregate-net figure is the clearest statement that the result depends on one week.

**"Effective independent model count 3.96."** It was computed from the 66 SELECTED trades only (range-restricted: they were selected because the probabilities were high, which attenuates correlations), using
the correlation of the members' PROBABILITIES. Two different quantities are now reported separately:
- prediction correlation, selected trades: mean pairwise 0.103, effective members 3.96 of 6;
- error correlation: the naive correlation of (p - y) is 0.997, but that is an artefact (every member shares the outcome y; near-constant forecasts always look perfectly correlated in error). Taken within each
  outcome group it is 0.101, effective members 3.99.
So on the selected trades the members move together weakly and err together weakly. Whether that holds over all 1,736 opportunities cannot be computed: the primary rows hold only the fused probability, and the
member probabilities exist for the 66 audited trades only. The report labels the population (`SELECTED_TRADES_ONLY`) and says so.

## Market context from the existing archive; directional bias; competing hypotheses

The study files hold no market data on purpose. `evolution/marketcontext.py` resolves each opportunity (asset, decision slot) against the existing archive through replay-lab's own `CandleSource` (read-only,
nothing copied or written), builds point-in-time features (trailing returns from 4h to 7 days, 12-bar volatility, drawdown and rally over 42 bars) from candles that were closed AND available before the recorded
decision time, and returns a missing feature where a candle is missing. Counterfactual positions (other side, other leverage, other margin) are settled by replay-lab's `bounded.estimate` on the real bars, so a
wick that liquidates at 20x but not at 2x changes the result non-proportionally; results are intervals, funding and the adaptive exit are reported as not observed, and anything above 20x is refused. The audit's
entry and exit prices must equal the archive's (`verify_against_audit`).

`evolution/directional.py` looks for directional bias without a threshold given to it. Per block, the conditions are the tails of every feature with cut points from the quantiles of PAST matured blocks
(two-block lag); a condition is selected only if the past forecasts were biased in it beyond a multiplicity-corrected threshold with enough independent observations (outcomes of adjacent slots overlap, so the
effective n is halved); the selected conditions are frozen and applied to the next block, whose outcomes decide persistence. `reversion_expectation` is positive when forecasts expect more rebound after a fall
(or more pullback after a rise) than happened. Verdicts: `PERSISTENT_OVER_EXPECTATION_OF_REVERSION`, `PERSISTENT_LEANING_WITH_TREND_BEYOND_REALITY`, `NOT_PERSISTENT`, `INSUFFICIENT_EVIDENCE`. The audit's
"fell more than 5% over 24 hours" counts (115 observed, 114 predicted up, 52 up, 34 long trades accepted) are reproduced only by `describe_condition`, which is labelled descriptive, never a discovery.
Planted-bias tests find the over-expectation out of sample, find nothing when none exists, and show that block outcomes cannot change that block's selection.

**Not yet reproduced on the real archive.** This machine has no archive. Run on Ubuntu (read-only; use the existing capacity guard because it reads candles):
`promotionlab directional ~/historical-intelligence-v2 --history-dir <jev-lab/history> --asset ETH --describe ret_6:le:-0.05 --audit-csv <audit.csv>` prints the scan, the descriptive counts and whether the
archive's entry/exit prices match the audit. Until that is run the 115/114/52/34 figures are Codex's, not ours.

**Competing directional hypotheses and the weighting bound.** Dynamic weighting is a convex combination: with non-negative weights summing to one its output lies between the smallest and largest member
probability, so unanimous bullish members can never yield a bearish fusion whatever the weights (tested over 2,000 random draws). `evolution/challengers.py` adds isolated challengers that are not so bounded and
that run through the same past-only walk-forward machinery as the ten correction methods (calibration only, no economic claim): `ContextLogistic` (logit of the incumbent plus market-context terms; the sign of each
coefficient, continuation or reversal, is discovered) and member-combination candidates over the six members' own probabilities: raw member mean, baseline only, reliability-conditioned inclusion,
incremental-contribution weighting, uncertainty-adjusted eligibility and regularised stacking. A member that is weak alone but cancels the others' error is kept by incremental weighting and dropped by the
reliability rule (tested), so weak members are not removed merely for being weak.

## Model-selection reconciliation (read-only inspection of the source)

What the code does, from `~/trackb-ml/ml/engine.py`, `~/trackb-ml/ml/worker.py`, `~/trackb-structure/structure.py` and the repository copies of `replay-lab/replaylab/members.py` and `fusion-lab/central_view.py`:
- `ml.predict()` returns the probabilities of EVERY candidate model every time (the frequency base, a coin, each family and each family's adjusted version); the worker stores the whole dictionary together with
  `choice` (the selected model, the base whenever any weakness flag is raised). The structure engine likewise returns `frequency`, `direction`, `simple`, `detailed` and a `selected` name.
- The replay provider (`members.py`) records `choice` and then takes the named per-model probabilities (the ML families; structure's `detailed`) directly, whatever `choice` was; Fusion's reader takes the six named
  probabilities. So the engines' own selection is recorded but is not applied to what the members contribute to Fusion.
- Whether that is intended cannot be settled from the code: nothing inspected says the selection should gate the contribution. It needs the owner's confirmation. What can be measured is whether the unselected
  members add value, which is what the candidates above do once the six members' probabilities for every opportunity are exported (the primary rows contain only the fused value, so this comparison is
  UNTESTABLE_WITH_CURRENT_DATA until Codex exports (asset, slot, six probabilities, recorded `choice` per engine)).
