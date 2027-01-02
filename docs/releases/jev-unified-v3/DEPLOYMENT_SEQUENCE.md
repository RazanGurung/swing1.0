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

## Upgrade ordering and stop conditions (verified against real copies)
1. Take the backup and rehearse on restored copies (`rehearse`); a receipt with any `preservation_problems` must not be used.
2. Stop the writers for the component set being migrated. Shared sandbox: migrating Fusion, Rehabilitation or Leverage also holds the correction-sandbox lock (`correction-shadow-f43e4ce/own.lock`); the V5 launcher redirects to V6 and must stay in place.
3. `apply` in dependency order: Decision Evaluation and Leverage (independent), Rehabilitation, Promotion, Fusion last. `apply` takes its own final backup under the locks and now verifies preservation against it after each step; a failed step stops everything, keeps the marker, and requires `recover`.
4. `verify`, then link the new engine releases (`current` pointers) only after every database verifies. Do not overwrite the deployed Fusion pre-decision integration (`fusion_predecision.py`, `receiver.py`, `pre/`); the source copies are byte-identical.
5. Let each engine run once and confirm the five new publications appear before restarting dashboards; expected result 148/148.

## Coordinator reference (repair of 2027-01-02)
* **One order** (`MIGRATION_ORDER` in `deploy/migration_orchestrator.py`; `plan`, `rehearse`, `apply`, receipts, journal and `recover` all follow it): 1 decision-evaluation, 2 leverage, 3 rehabilitation, 4 promotion-sandbox, 5 promotion, 6 fusion. Decision Evaluation and Leverage are independent of every other migrated database and of each other; Rehabilitation precedes everything that reads specialist feedback; the sandbox copy of the Promotion database is migrated just before production Promotion so a fault appears on the copy first; Fusion is last.
* **State directory:** `--state-dir`, default `<root>/migration-state` (holds the coordinator lock, `in-progress.json`, the journal, authorisations, final backups and the migration receipt). Every command accepts it; pass the same value to all.
* **Completion sequence:** migration receipt written (fsync, directory fsync) and read back, `MIGRATION_COMPLETE` journalled and read back, then the marker is removed. A marker that remains after completion is cleared by `recover --clear --authorize <revision>`; a receipt with no journal line is completed by recovery (`recovered: true`). A damaged receipt is never trusted.
* **Receipts:** a loaded receipt carries its verified `receipt_digest`; `apply` journals the backup, rehearsal and final-backup digests at `MIGRATION_START`.
* Launcher permissions (read-only, existence-guarded directory grants): Promotion reads `decision-evaluation/state`, `leverage-lab/state`, `rehabilitation-lab/state` and `jev-lab/research/runtime/leverage-intelligence` (Evidence Integrity providers; the same directories the correction sandbox already reads); Rehabilitation reads `promotion-lab/state` (specialist feedback, still off until an operator creates `configuration/specialist_feedback.enabled`). No write access to another engine and no code directory is granted.
