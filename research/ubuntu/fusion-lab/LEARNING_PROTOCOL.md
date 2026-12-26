# Learning protocol (bounded self-improvement)

Fusion improves only inside its own paper portfolio and only through bounded, auditable steps.

1. **Attribution.** For every settled trade: prediction correctness, entry and exit quality, leverage and margin attribution, fees and funding, liquidation, maximum favourable
   and adverse excursion, and counterfactuals (1x, Central's leverage, no trade).
2. **Mistake memory.** Seven categories (directional, market condition, entry, risk, exit, opportunity, infrastructure). Infrastructure faults are kept out of model-learning
   evidence.
3. **Challengers.** After a pattern recurs at least 5 times, a challenger is proposed as a clamped numeric change (at most 25% per step) to an approved policy parameter. Candidates
   cannot be code, shell commands, a leverage ceiling change or a relaxed review requirement. At most 4 exist at a time.
4. **Screening.** Historical replay (40 decisions minimum) and 4-fold walk-forward are labelled BACKTEST and approximate; they only select what to test prospectively.
5. **Shadow test.** A challenger paper-trades prospectively (40 matched decisions minimum) in its own portfolio.
6. **Promotion** requires the independent evaluator's VALIDATED_IMPROVEMENT with at least 100 matched decisions and 16 prospective weeks. COMPARABLE or underperforming candidates are rejected.
7. **Rollback.** A promoted primary that the evaluator finds underperforming the previous primary (30 matched decisions minimum) is rolled back.
8. **The frozen baseline never changes and is never retired.** It is the permanent reference for "is autonomous learning adding value".
