# Evaluation protocol

The evaluator is a separate read-only process with its own database (`evaluator.db`). It reads Fusion and Central read-only and writes nothing else.

**Unit of evidence:** one decision opportunity (asset, 4h slot) resolved by both sides. Leverage alternatives, ablations and challengers share that unit and are never counted as
extra observations. Comparisons are paired on those opportunities and prospective-only by default.

**Statistics:** paired differences, moving-block bootstrap (2000 resamples, block 6, 95% interval), one-sided bootstrap p-value, Holm correction across the whole comparison family.

**Benchmarks:** Central; fusion-primary; frozen baseline; no regime; no weighting; no rehabilitation; no risk engine; fixed 1x; no adaptive entry/exit; cash; unleveraged passive buy-and-hold.
**Windows:** 24H, 7D, 30D, 90D, ALL and MATCHED_SINCE_START.

**Conclusions:** INSUFFICIENT_EVIDENCE (< 10 matched), COLLECTING_EVIDENCE (< 100 matched), COMPARABLE (interval inside +-1 USD per decision), INCONCLUSIVE,
FUSION_UNDERPERFORMING (upper bound < 0), FUSION_OUTPERFORMING (lower bound > 0 but a requirement is unmet), VALIDATED_IMPROVEMENT (every requirement met).

**VALIDATED_IMPROVEMENT requires:** interval wholly above zero, Holm-adjusted p within alpha 0.05, drawdown and liquidations not worse, and **at least 16 prospective weeks**.
These requirements are in the frozen protocol and cannot be lowered by the learning loop. A higher return so far is shown as a preliminary observation only.
