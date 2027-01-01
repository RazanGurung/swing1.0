# Migration plan (authoritative; replaces the earlier "no migration" note)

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
