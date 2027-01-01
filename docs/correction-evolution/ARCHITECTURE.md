# Correction integration — architecture

Branch `feature/autonomous-correction-evolution`, based on `feature/autonomous-decision-evaluation` (`15d5fd0`). Shadow and paper research only. Maximum leverage 20x at every layer. No new standalone engine was added: the work connects the engines that already exist.

## What was reused, extended or added

| Component | Status | What changed |
|---|---|---|
| Model Rehabilitation (`rehabilitation-lab`) | extended | `evolution/` package, correction policy v1, config-keyed failure memory, structured failure analysis, follow-up recommender, measurable research pauses. Migration `m002`. |
| Central Decision Fusion (`fusion-lab`) | extended | `correction.py`: proposal contract, transferability review, decision-path analysis, universe screening, learning v2. Migration `m002`. `analysis.py` consumes accepted proposals as bounded challengers. |
| Decision Evaluation (`decision-evaluation`) | extended | `lineage.py`: proposal lifecycle, explicit lineage ledger, root-cause explanations. Inbox version 2. Migration `m002`. |
| Leverage engine | reconciled | Codex feed-snapshot and mark-recovery fixes incorporated; no new behaviour. |
| Dashboard / Go API | extended | Existing learning pages gain correction sections. Two read-only routes: `fusion/corrections`, `decision-evaluation/lineage`. No new navigation group. |
| Track A, Hypothesis Lab, ML engine, Central Intelligence, analytical models | unchanged | Not touched. |

## Data flow

```
Decision Evaluation (read-only over Fusion, Central, leverage evidence)
  decision -> evaluation -> recurring pattern -> research question -> proposal (research-inbox, version 2)
                                                                          |
Fusion (consumer, own database, own append-only events)                   v
  contract validation -> transferability -> decision-path analysis -> universe screen
  -> ACCEPTED_FOR_EXPERIMENT | REJECTED_WITH_REASON | INCOMPATIBLE | DUPLICATE | EXPIRED
  -> bounded shadow challenger -> independent evaluator -> PROMOTION_ELIGIBLE (never self-promotes)
  -> promotion only when separately authorised -> monitoring -> automatic rollback
                                                                          |
Decision Evaluation mirrors the consumer's events, records EXPLICIT / INFERRED links, classifies standing.
```

Each engine keeps its own database. Engines exchange data only through published, versioned documents and read-only database handles. Decision Evaluation never writes to Fusion; Fusion never writes to Decision Evaluation.

## Hard limits preserved

20x ceiling; shadow-only; frozen protocols untouched (`protocol_v1.json` hashes verified); frozen Fusion baseline and Central benchmark untouched; Track A not referenced anywhere in the new code (a static test enforces this).
