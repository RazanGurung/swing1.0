# Deployment sequence (procedure for Codex; stop conditions at every stage)

0. Identify the release: resolve the commit, verify the inventory, record production revisions and divergence. Stop on unexpected divergence.
1. Production inventory: active engines, timers, flags, database versions and shared files, resources. Stop if any version is not in the register.
2. Backup (BACKUP_PLAN.md) and verify restorability. Stop if any backup fails.
3. Isolated rehearsal on restored copies: `rehearse`, previous-version compatibility, recovery. Stop on any failure.
4. Production migration: stop the writers; `preflight`; `apply --authorize <revision>`; `verify`. Stop at the first failure; never auto-rollback. Dependency order: Decision Evaluation and Leverage are independent; Rehabilitation before anything reading feedback; Promotion after Rehabilitation; Fusion last so its brain tables exist before its switches.
5. Engine deployment: dependency-compatible revisions, schedules and protection preserved, all new influence flags off, producer-consumer contracts checked.
6. Dashboard: matching backend and frontend pair, port 5001, authentication and remote access preserved, rollback retained.
7. Observation: scheduled runs, publication freshness, decision continuity, evidence integrity, existing research activity.
8. Optional capability activation: documented separately in FEATURE_FLAG_REGISTER.md and requiring separate authorisation.
