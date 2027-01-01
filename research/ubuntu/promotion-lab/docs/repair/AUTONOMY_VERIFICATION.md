# Autonomy verification

What the local tests show: given recorded evidence and no further instruction, the pipeline discovers a planted weakness that no template names, writes competing explanations, screens proposals for reachability, records a first correction that has no behavioural effect, and generates a different second experiment whose result is TRY_ALTERNATIVE_EXPLANATION, with lineage kept and no production change (`tests/test_experiment.py`, lifecycle rehearsal; `tests/test_discovery_flow.py`).

What they do not show: that JEV finds real weaknesses, or improves. Every population is synthetic, and the planted structure was written by us. The 14 audited failures are used as regression fixtures; because they were discussed at length, reproducing them is not evidence of independence. Independence needs unseen cases supplied by Codex.

Measurements for the acceptance campaign (Codex): discovery independence, research independence, correction independence, learning independence, financial improvement on unseen evidence. An outcome of "no reliable improvement" is acceptable.


## Cycle verification (second pass)

Run through the real scheduled entry points in an isolated synthetic home: Decision Evaluation's own `engine.py --mode learn` (separate process) publishes `questions.json`; `promotionlab tick` then does everything else. Nobody launches a command, names a model, direction or parameter.

| Capability | Through the scheduled entry point | Only in individual tests |
|---|---|---|
| Discovery of an unnamed weakness, question published | yes (DE learn tick) | |
| Replication on a window the discovery never saw | yes (`tick`) | |
| Correction generated from recorded decisions, executed in replay + Fusion | yes | |
| Failure recognised, remembered, materially different alternative retested, conclusion recorded | yes (STOPPED path) | |
| Retention on independent evidence (hypothesis only) | yes (RETAINED path, 22 independent opportunities) | |
| Non-replicating association closed after one experiment | yes | |
| Crash recovery (registered, unanswered request re-run once, not duplicated) | yes | |
| Bounded retry (after `max_attempts` the failure becomes the result) | yes | |
| Ledger reconciliation and chunk-boundary continuity per result | yes (asserted) | |
| No promotion request, `promotion_eligible=false` everywhere | yes | |
| Budget stop and resume without redoing a chunk; TooLarge refusal | | `test_executor` |
| Duplicate evidence in the adaptive learner (52 repeats stay 52) | ingestion and learner | `test_evidence_integrity` |
| Member-probability adapter on a real Fusion DB | | `test_memberarchive` |
| 7 configurations | | `test_variants` (executor reaches BASELINES_ONLY and SELECTED_FORECASTS through the cycle) |
| Rehab cooldown and budget gate | gate wired into configuration experiments | `test_rehab` |

Results: promotion-lab 219 OK, decision-evaluation 95 OK, replay-lab 142 OK, fusion-lab 143 OK. Migration m005 rehearsed on a copy: adds only `ev_evidence_quarantine`, idempotent.
