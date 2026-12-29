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
