# Migration Safety

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written. Production observations are supplied by Codex (read-only) and are marked as such.

`deploy/migration_orchestrator.py` commands: inventory, plan, preflight, backup, rehearse, apply, verify, recover, rollback-plan.

## Locks (corrected)
A versioned `LOCK_CONTRACT` names each lock, the launcher that must mention it, and its owner. The coordinator takes the same file the launcher flocks and refuses if a lock is absent, a symbolic link, has extra hard links, or its launcher does not name it. It never creates a lock. Locks are taken in sorted order and released when the block ends.

| Lock | Owner |
|---|---|
| fusion-lab/locks/launch.lock | Fusion |
| decision-evaluation/locks/launch.lock | Decision Evaluation |
| rehabilitation-lab/locks/launch.lock | Rehabilitation |
| promotion-lab/locks/launch.lock | Production Promotion |
| leverage-lab/locks/launch.lock | Leverage |
| correction-shadow-f43e4ce/own.lock | Correction sandbox (`run`: `exec 8>own.lock; flock -n 8 || exit 0`) |

`promotion-sandbox` needs the sandbox lock. Production promotion does not: the sandbox `run` script grants the shared production directories read-only (landlock), so its only writable database is the sandbox's own. The sandbox lock is also held when Fusion, Rehabilitation or Leverage migrate, so no sandbox reader opens a database mid-migration. Production paths observed by Codex on 2027-01-01.

## Startup guard (corrected)
`_pending_guard(db, applied, target)` sits inside `migrate()` of Fusion, Decision Evaluation, Rehabilitation, Promotion and Leverage, and no longer depends on a launcher variable. An existing database that needs migrations is refused unless a session file authorises exactly that step. The file is written by the coordinator and carries the token, the resolved database path, the current version, the target version, the release revision and a 15 minute expiry; it is removed in `finally`. A new empty database may be initialised. A refusal writes a `<database>.maintenance-required` marker (at most hourly) and raises, so the launcher exits instead of upgrading. Read-only consumers never call migrate. Tests that build partly migrated databases must obtain a session; that is a known adjustment.

## Protected database without a migration
`fusion-lab/state/evaluator.db` (tables ev_reports, ev_runs, created by `CREATE TABLE IF NOT EXISTS` in fusion-lab/evaluator.py, single writer Fusion's evaluator, append-only by a UNIQUE key, no version table). Class NO_SCHEMA_CHANGE, backup required; it is backed up with every backup and with the final Fusion backup. The sandbox references the same file read-only; shared identity is reported by alias discovery.

## Order of an apply
clean checkout or verified package at the authorised revision, coordinator lock, engine and sandbox locks, re-read identities under the locks, receipts bound to revision and schema fingerprints, final consistent backup after isolation, per-step session, per-step result check, journal, receipt.

Residual risks: the sandbox lock file and launchers are only confirmed by Codex, not by this source tree; economics has no orchestrated migration (inventory only, `eco_meta` version 1).
