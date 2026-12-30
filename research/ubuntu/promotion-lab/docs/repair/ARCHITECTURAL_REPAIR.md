# Architectural repair: what changed and what did not

Branch `feature/autonomous-closed-loop-evolution`. No new engine, lab or service was created. Every change is a module, migration, adapter or test inside an existing component. Nothing here is deployed; everything below was tested locally on synthetic fixtures unless a row says otherwise (see `LIMITATIONS.md`).

| Phase | Defect found by the retrospectives | Repair | Where | Status |
|---|---|---|---|---|
| 1 | Fusion rejections never reached Decision Evaluation: 14 proposals stayed `PROPOSED`, questions stayed open | Proposal status is reconciled from the mirrored proposal events; questions close through an append-only `question_resolutions` record | decision-evaluation `lineage.py`, migration 3 | COMPLETE_AND_TESTED (fixtures) |
| 1 | A rejected correction left no memory, so the same change was proposed again | Rejected directions are read back before any proposal is made; unreachable changes are screened out with the blocking condition named | `lineage.rejected_directions`, `reach.py`, `questions._make` | COMPLETE_AND_TESTED (fixtures) |
| 1 | Five systems used five vocabularies for one lifecycle | One shared vocabulary (`research-lifecycle-v1`) and a failure-memory view over it | promotion-lab `evolution/contract.py` | COMPLETE_AND_TESTED (fixtures) |
| 2 | Only weaknesses with a hand-written template could be investigated | Max-statistic permutation scan over recorded decisions, then an untemplated research-question contract, then a scan of the research process itself | decision-evaluation `discovery.py`, `process.py`, `questions.run_untemplated`, migration 4 | COMPLETE_AND_TESTED (fixtures) |
| 2 | Per-model accountability existed only as discussion | Pure measurement functions: responsiveness classes, marginal contribution with identical sources removed together, independence by population, selected-vs-raw discrepancy | promotion-lab `evolution/accountability.py` | IMPLEMENTED_AWAITING_REAL_EVIDENCE |
| 3 | Historical questions had no registry, so they could be repeated or run against the wrong period | Request registered before execution, validated against the frozen boundaries, de-duplicated by meaning, result appended | promotion-lab `evolution/experiment.py`, migration 4 | COMPLETE_AND_TESTED (fixtures); no executor connected |
| 3 | Replay settled open positions at every range edge, so week-by-week replay differed from one continuous run | Open positions carried across chunks, resumable, five evaluation modes kept separate | replay-lab `stateful.py`, `runner.py` | COMPLETE_AND_TESTED (fixtures) |

## What was deliberately not changed
- The frozen promotion protocol and its thresholds, the sealed holdout, the 20x ceiling, Track A, and every live trading parameter.
- Default behaviour of the replay runner (`drain=True`).
- Anything on Ubuntu.
