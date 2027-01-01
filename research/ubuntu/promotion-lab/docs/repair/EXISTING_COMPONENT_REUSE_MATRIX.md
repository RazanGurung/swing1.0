# Existing component reuse matrix

| Need | Reused (not rebuilt) | New code, and why |
|---|---|---|
| Correlated-consensus measurement | `episodes.consensus` (within-outcome correlation, Kish effective members) | none; accountability calls it per population |
| Bootstrap and Brier | fusion-lab `stats.block_bootstrap_mean`, `brier` via `reuse.Kit` | none |
| Proposal lifecycle | Fusion `fusion_proposal_events`, DE `proposal_events` legal-transition table | `lineage.reconcile_statuses` closes the gap between them |
| Parameter-to-stage mapping | fusion-lab `PARAM_STAGE`, `decision_path` | `reach.py` adds the causal-order screen on top |
| Historical execution | replay-lab `Experiment`, VirtualClock, isolated Fusion DB, LEVEL_1 candle settlement | `stateful.py` (chunk carry-over), `drain=False` option |
| Evidence classes | existing ASSOCIATION / CANDLE_BOUNDED_ESTIMATE labels | none; experiment contract refuses to upgrade them |
| Frozen boundaries | promotion protocol constants (source start 119892, discovery 122142-123878, sealed holdout 123894) | `experiment.BOUNDARIES` restates them for validation only |
| Failure memory | `pm_failures`, `followup`, `taxonomy`, `store` | `contract.failure_memory` is a read-only view; no second store |
| Discovery of weaknesses | DE `patterns`, `questions` | `discovery.py` generalises the keys; same tables family, append-only |
| Model rehabilitation | rehabilitation-lab | not changed; lifecycle reconciliation is NOT_IMPLEMENTED |
| Market data | market archive, regime-lab | not touched; no data copied |

Rule applied: where a component existed, the repair was an adapter or a missing call, not a replacement.
