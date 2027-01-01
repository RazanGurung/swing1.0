# Migration plan (authoritative; replaces the earlier "no migration" note)

Ubuntu synchronization addendum (supersedes previous path examples)

Use the service account home as the root, never the project subdirectory or sandbox home. The coordinator includes the private correction promotion database in correction-shadow-f43e4ce/sandbox as a separate owner instance. Economics is inventory-only at eco_meta.schema_version 1. Sandbox Decision Evaluation v4, Fusion evaluator and unregistered stores require separate snapshots. Shared inputs are inventoried separately and never passed as extra write targets. The operator must stop affected writers, confirm file identities, ensure a verified backup and use independent disposable copies. The tool cannot prove quiescence or backup completeness. No migration is authorized by this document.

Baseline (Codex's production observations, not verified here) and target: Fusion 3 to 8; Decision Evaluation 2 to 4; Rehabilitation 1 to 4; Production Promotion 1 to 8; Autonomous-Correction sandbox Promotion 6 to 8; Leverage 1 to 2; everything else unchanged (Sandbox Decision Evaluation 4, Weighting 2, Risk 1, Execution 1, Regime 1, Replay 1, Economics 1). Details: MIGRATION_REGISTER.md.

Why the earlier plan was wrong: it assumed no migration. The release source defines migrations above production versions for six databases (20 applications), and engine start applies them automatically.

Path, using `deploy/migration_orchestrator.py` (written, never run): `inventory`, `plan`, `preflight`, `backup`, `rehearse`, `apply`, `verify`, `rollback-plan`.
1. `inventory` and `plan` (read-only): versions, identities, shared files, steps.
2. `preflight`: refuses unknown versions, downgrades, non-contiguous applied sets, missing or unreadable files and any shared underlying file.
3. `backup`: SQLite online backup of every database into a new empty directory (never a raw copy of a live file).
4. `rehearse`: on restored copies only; refuses a copy that shares device and inode with production.
5. `apply --authorize <revision>`: only with a clean preflight and the exact release revision; hands each database to its owning component's own `migrate` in a separate `python3 -I` process, stops at the first failure, never rolls back automatically.
6. `verify`, then `rollback-plan` states what restoring would lose.

Preconditions for `apply`: stop the writers of that database first (engine timers and services, the correction sandbox); no engine may be started before its database is migrated; the dashboard is not involved in any database migration. Unknown, missing or shared databases require the operator. The Economics database has no registry entry and is never touched.

Limits (honest): the orchestrator's expected paths are `state/<name>.db` under the install root, read from each engine's configuration, and are REQUIRES_UBUNTU_VERIFICATION. The Fusion `evaluator.db` is outside it. The tool itself is untested.

## RC2 final compatibility addendum
Installed launchers and locks (Ubuntu observations supplied by Codex) and the authorisation contract are defined in rc2/MIGRATION_SAFETY.md and rc2/DATABASE_WRITER_MATRIX.md. The plan is unchanged: Fusion 3 to 8 (5), Decision Evaluation 2 to 4 (2), Rehabilitation 1 to 4 (3), Production Promotion 1 to 8 (7), Correction sandbox Promotion 6 to 8 (2), Leverage 1 to 2 (1): 20 applications over 6 databases. Fusion's `evaluator.db` is protected and backup-required; Economics is inventory-only at schema version 1.

| Component | Installed launcher (relative to the service home) | Lock |
|---|---|---|
| Fusion | `fusion-lab/current/launch.sh` | `fusion-lab/locks/launch.lock` |
| Decision Evaluation | `decision-evaluation/current/launch.sh` | `decision-evaluation/locks/launch.lock` |
| Rehabilitation | `rehabilitation-lab/current/launch.sh` | `rehabilitation-lab/locks/launch.lock` |
| Promotion | `promotion-lab/current/launch.sh` | `promotion-lab/locks/launch.lock` |
| Leverage | `leverage-lab/current/launch.sh` | `leverage-lab/locks/launch.lock` |
| Correction sandbox | `correction-shadow-f43e4ce/run` | `correction-shadow-f43e4ce/own.lock` |
