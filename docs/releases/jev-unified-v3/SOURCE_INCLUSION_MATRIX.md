# Source inclusion matrix

Method: Git ancestry (`merge-base --is-ancestor`, `rev-list --count`) plus a tree comparison (`git diff --name-status <branch> HEAD`, counting files present in the branch but absent at the candidate). No code was run. "Included" means every commit is in the candidate's history AND no branch file was removed except those listed.

| Branch | Commit | Functional purpose | Inclusion | Missing commits | Files absent at candidate | Required action |
|---|---|---|---|---|---|---|
| master | e25fdc9 | Original JEV app, market collection, historical storage and recovery, hypothesis research, ML and analytical models, Central Intelligence, registry | ancestry | 0 | 0 | none |
| recovery/ubuntu-research-lab | 386275e | Recovered Ubuntu Research Lab and registry integration | ancestry | 0 | 65 (`web/dist` build output, later untracked on purpose) | none; dist is rebuilt, never committed |
| feature/autonomous-model-rehabilitation | ba8d076 | Model rehabilitation (AMRE) | ancestry | 0 | 63 (`web/dist` build output) | none |
| feature/dynamic-model-weighting | 5e0f052 | Dynamic model weighting | ancestry | 0 | 0 | none |
| feature/autonomous-risk-intelligence | 1de05ec | Risk and capital allocation | ancestry | 0 | 0 | none |
| feature/market-regime-intelligence | 85defb3 | Market regime | ancestry | 0 | 0 | none |
| release/jev-intelligence-dashboard-v1 | 85defb3 | Dashboard V1 | ancestry | 0 | 0 | none |
| feature/autonomous-execution-intelligence | 90c722c | Entry and exit intelligence | ancestry | 0 | 0 | none |
| feature/central-decision-fusion | 21be275 | Decision Fusion | ancestry | 0 | 0 | none |
| feature/autonomous-leverage-exploration | eb72fd8 | Leverage exploration | ancestry | 0 | 0 | none |
| feature/autonomous-decision-evaluation | 15d5fd0 | Decision evaluation | ancestry | 0 | 0 | none |
| feature/autonomous-correction-evolution | 37604da | Correction and evolution | ancestry | 0 | 0 | none |
| feature/autonomous-historical-replay | fefabc6 | Historical replay | ancestry | 0 | 0 | none |
| feature/autonomous-knowledge-promotion | abe34a3 | Knowledge transfer, promotion and rollback | ancestry | 0 | 0 | none |
| feature/autonomous-trade-economics | 9769c56 | Trade economics | ancestry | 0 | 2622 (2621 of them `web/src/node_modules`, a dependency tree that branch committed by mistake, plus the renamed route inventory) | none for the candidate; P3: that pushed branch's history carries a tracked dependency tree. Do not merge that branch again |
| release/jev-unified-intelligence-v2 | 493692d (local) / 6630600 (remote) | Unified dashboard V2 (deployed) | ancestry | 0 | 0 | reconcile local 493692d versus remote 6630600 (see limitations) |
| feature/autonomous-closed-loop-evolution | f43e4ce | Autonomous correction, evidence integrity | ancestry | 0 | 0 | none |
| feature/jev-autonomous-central-brain | 6fd0f49 | Central Brain, specialist accountability, skills, LLM infrastructure | ancestry | 0 | 0 | none |
| release/jev-central-brain-v3 | da004b7 | Central Brain plus dashboard V3 integration | ancestry | 0 | 0 | none |
| release/jev-unified-intelligence-v3 | 782f5f1 | Dashboard V3 | ancestry | 0 | 0 | none |
| feature/jev-architecture-alignment | a0dae39 | Architecture-aligned dashboard | ancestry | 0 | 0 | none |
| feature/jev-closed-loop-integration | fb71a2c | Closed-loop integration (this candidate's base) | base | 0 | 0 | push (authorised) |
| origin/recovery/ubuntu-source-20270101 | 62d0b94 | Inert reference copies of Ubuntu-only source | selective port | 2 | not applicable (different tree) | see UBUNTU_SOURCE_RECONCILIATION.md; never merged as a tree |
| origin/main | 8c6a728 | README only | none (unrelated history) | 1 | not applicable | MAIN_CONSOLIDATION_PLAN.md |

Conflicting implementations found: none at the file level (no branch file is overwritten by a different one at the candidate). Functional overwrites inside a surviving file cannot be proven absent by this method; that is why ACCEPTANCE_MATRIX.md lists a regression run as `NOT_RUN_TESTING_FREEZE`.

Coverage of the requested areas: original application, collection, historical storage and recovery, hypothesis research, validation, knowledge, ML, analytical models and evaluation are inherited from `master` and `recovery/ubuntu-research-lab`; every later area is the branch named above. Production-specific dependencies for each area are in EXTERNAL_DEPENDENCIES.md.
