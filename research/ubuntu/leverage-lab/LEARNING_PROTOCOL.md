# Learning protocol

## What is learned

Per context, which (leverage, margin) cells have a better risk-adjusted outcome, and where no cell is worth trading. The learner is deliberately simple and interpretable: recency-weighted
sums per (context, cell) with **hierarchical shrinkage** from specific to general contexts:

```text
pooled  ->  asset  ->  asset + side  ->  + volatility bucket  ->  + regime label (only when a published, fresh label exists)
```

Each level shrinks toward the one above with a prior of zero mean, an adverse-outcome scale and a small liquidation probability that grows with leverage (`min(1, 0.01 * leverage)`).
The estimate carries an effective sample size, a standard error and a liquidation probability, and the policy uses all three.

## Counting and leakage

* The unit of evidence is **one independent opportunity**, never a scenario. 368 scenarios of one opportunity are one observation.
* An example becomes available to the learner only after the opportunity's whole queue is settled, and is stamped `known_ms = horizon`. A decision at time `t` sees only examples with `known_ms <= t`.
* Contexts use only observations at or before the decision time (volatility lookback 48 h; the regime label only if it was published before the decision).
* Portfolios are replayed in chronological order, one pass, each with its own learner; challengers see only opportunities after their start.
* Only `CONFIRMED_SIMULATION` and `POSITION_SPECIFIC_ESTIMATE` evidence is learnable. Everything else is invisible to learning rather than treated as zero.

## Mistakes (distinct from regret)

`analysis.detect` compares each portfolio decision with the settled alternatives of the same opportunity and records `UNDERLEVERAGE`, `OVERLEVERAGE`, `AVOIDABLE_LIQUIDATION`,
`MARGIN_TOO_SMALL`, `MARGIN_TOO_LARGE`, `UNNECESSARY_TRADE` and `MISSED_TRADE` with the original and alternative figures and the estimated regret (material above 0.001 of the margin).
A single instance is `RETROSPECTIVE_REGRET_ONLY`: a better outcome existed in hindsight, which proves nothing about a better policy. Only a pattern that recurs at least 5 times across
independent opportunities becomes `RECURRING_NEEDS_VALIDATION`, and even then it is a hypothesis, not a finding.

## Challengers

Recurring mistake patterns propose at most four challengers, each a bounded mutation of an existing policy (every parameter clamped to its protocol range, step <= 25% of the range), with the
hypothesis written down first. Lifecycle:

```text
HISTORICAL_SCREEN (>= 30 opportunities)  ->  WALK_FORWARD (4 chronological folds)  ->  PROSPECTIVE_SHADOW (its own isolated portfolio, >= 40 matched)  ->  independent evaluation
        ->  PROMOTED (needs VALIDATED_IMPROVEMENT: >= 100 matched and >= 16 prospective weeks)   or   REJECTED
        PROMOTED  ->  monitored; rolled back automatically if underperforming (or the CI upper bound < 0 with >= 30 matched)
```

Promotion replaces only the *adaptive* champion's policy. The frozen champion, Central and the Fusion primary are never touched. Every transition is an append-only event with its evidence.
Rejected approaches are remembered (hypothesis, evidence, verdict) so they are not proposed again blindly.
