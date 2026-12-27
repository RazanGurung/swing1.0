# Evaluation protocol

The evaluator is independent of the learner: it reads only recorded positions and settled results, and it may not influence either.

## Comparisons

Matched by opportunity (a portfolio is compared with another only on opportunities both decided), per-slot sums, windows 24 h / 7 d / 30 d / 90 d plus lifetime, prospective-only and all-evidence
views kept separate. The family covers: dynamic leverage, dynamic margin, joint, equal risk and the adaptive champion against the fixed-leverage portfolios, the conservative portfolio, the
no-trade portfolio, the frozen champion, and Fusion's own selected outcome (the actual primary result, read from Fusion's records, not re-simulated).

Interval: block bootstrap (block 4, 2000 resamples, 95%). Multiple comparisons: Holm correction at alpha 0.05 across the family.

## Conclusions

| Conclusion | Condition |
|---|---|
| `INSUFFICIENT_EVIDENCE` | fewer than 10 matched opportunities |
| `COLLECTING_EVIDENCE` | 10..99 matched |
| `OUTPERFORMING` / `UNDERPERFORMING` | >= 100 matched, interval excludes 0 after Holm |
| `COMPARABLE` | interval inside +/- 1 USD per opportunity |
| `INCONCLUSIVE` | enough data, interval straddles 0 and is wider than the equivalence margin |
| `VALIDATED_IMPROVEMENT` | `OUTPERFORMING` **and** >= 16 prospective weeks **and** >= 80% confirmed evidence **and** extra drawdown <= 2% **and** no extra liquidations |

The 16-week prospective requirement is the same one Fusion uses and is not relaxed here. Historical reconstruction can motivate a challenger; it can never validate one.

## What the dashboard may and may not say

Descriptive statistics (heatmaps, per-leverage tables, best and worst cells) are labelled as descriptive and carry the note "not evidence of improvement". The words *improved*, *better* or *validated*
appear only where an evaluation row carries `VALIDATED_IMPROVEMENT`. A leverage that looked best in hindsight on one opportunity is shown as regret, not as a policy.
