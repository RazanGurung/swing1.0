**Ubuntu sync addendum** [Release source and remaining blockers](../../../deploy/ubuntu-v3/README.md) supersedes the original unit, depth pin, replay constant and economics inventory notes.

# JEV Unified V3 release candidate 1: documentation index

Status: SOURCE_PREPARATION_COMPLETE for the documents below; nothing here was executed. The testing and deployment freeze is in force, so every verification is `NOT_RUN_TESTING_FREEZE`.

| Document | Authoritative for | Supersedes |
|---|---|---|
| RELEASE_OVERVIEW.md | scope, identity, status | none |
| RELEASE_MANIFEST.md | how `deploy/releases/jev-unified-v3.json` is used | none |
| BRANCH_ANCESTRY.md | ancestry facts, main/master consolidation inputs | none |
| SOURCE_INCLUSION_MATRIX.md | what each branch contributes and its inclusion mode | none |
| UBUNTU_SOURCE_RECONCILIATION.md | recovered-source comparison, classification, digests | pointer to the closed-loop copy |
| EXTERNAL_DEPENDENCIES.md, PRIVATE_RUNTIME_REQUIREMENTS.md | dependency contracts, private files | none |
| ENGINE_INVENTORY.md, DATABASE_INVENTORY.md | engines, databases | none |
| MIGRATION_PLAN.md, MIGRATION_REGISTER.md, SHARED_DATABASE_PROTECTION.md | the upgrade path | the earlier "no migration" plan |
| BACKUP_PLAN.md, ROLLBACK_PLAN.md, ROLLBACK_COMPATIBILITY_MATRIX.md | backup and rollback | `docs/unified-v3/ROLLBACK.md` for the whole release |
| FEATURE_FLAG_REGISTER.md | every runtime switch | none |
| INTEGRATION_TRACEABILITY.md | connection status and actual callers | pointer to the closed-loop copy |
| PUBLICATION_CONTRACTS.md, API_COMPATIBILITY.md, DASHBOARD_ALIGNMENT.md | dashboard contracts | none |
| DEPLOYMENT_SEQUENCE.md, ACCEPTANCE_MATRIX.md | sequence and future verification | `docs/unified-v3/ACCEPTANCE_MATRIX.md` for the whole release |
| KNOWN_LIMITATIONS.md, MAIN_CONSOLIDATION_PLAN.md, CODEX_HANDOFF.md | limits, consolidation, handoff | none |

Older per-area documents under `docs/unified-v3/` and `docs/unified-v3/closed-loop-integration/` remain as the detailed source; where this directory and an older file disagree, this directory wins.
