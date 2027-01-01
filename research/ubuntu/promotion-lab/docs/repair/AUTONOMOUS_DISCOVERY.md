# Autonomous discovery

`decision-evaluation/discovery.py` scans recorded decision outcomes for cells (depth <= 2) whose outcome differs from the rest, with these controls:
- Dimensions are fixed descriptors recorded at decision time (asset, engine, forecast direction, regime, leverage bucket, policy, UTC block, day type, first stop, confidence, uncertainty, forecast change). No asset- or direction-specific rule exists in the code.
- Continuous dimensions are binned with past-only tertiles.
- Outcomes are permuted inside time blocks; the maximum statistic across all cells is the null (family-wise error 0.05, 200 permutations).
- A cell must keep its sign in both halves of time, meet minimum group and effect sizes, and survive mirror/single-parent pruning.
- Result descriptors (leverage bucket, first stop) are excluded from the participation scan because they follow the outcome.
Discoveries are stored append-only with the sightings that support them, and an unchanged population is not re-scanned.

`process.py` applies the same discipline to the research process: all proposals rejected, a repeated rejected change, an unreachable correction family, questions with no outcome, decisions with no effect.

Limit: tested on synthetic populations with planted and null structure. No real decision population has been scanned. A discovery is an association, never a cause.
