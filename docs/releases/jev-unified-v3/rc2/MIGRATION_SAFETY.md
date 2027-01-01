# Migration Safety

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written. Ubuntu facts are observations supplied by Codex (read-only), not accessed by this development session.

`deploy/migration_orchestrator.py`: inventory, plan, preflight, backup, rehearse, apply, verify, recover, rollback-plan.

## Roots (kept apart)
SOURCE_ROOT / PACKAGE_ROOT is the candidate release and supplies migration code and release identity only. INSTALLATION_ROOT (`--root`) is the service home; launcher and lock resolution use only it. REHEARSAL_ROOT (`--copies`) holds restored copies. The repository's `research/ubuntu/<engine>/launch.sh` is never evidence of what is installed, and there is no fallback to it.

## Launchers and locks (Ubuntu observations supplied by Codex)
The five engine launchers are installed through the existing `current` release pointer (`current -> releases/<version>`); the repository-layout paths do not exist on Ubuntu. Superseded: RC2's earlier contract named `<engine>/launch.sh`.

| Component | Installed launcher (relative to the service home) | Lock |
|---|---|---|
| Fusion | `fusion-lab/current/launch.sh` | `fusion-lab/locks/launch.lock` |
| Decision Evaluation | `decision-evaluation/current/launch.sh` | `decision-evaluation/locks/launch.lock` |
| Rehabilitation | `rehabilitation-lab/current/launch.sh` | `rehabilitation-lab/locks/launch.lock` |
| Promotion | `promotion-lab/current/launch.sh` | `promotion-lab/locks/launch.lock` |
| Leverage | `leverage-lab/current/launch.sh` | `leverage-lab/locks/launch.lock` |
| Correction sandbox | `correction-shadow-f43e4ce/run` | `correction-shadow-f43e4ce/own.lock` |

The coordinator requires `current` to be a symbolic link whose real target is a directory below `<engine>/releases/`, then requires that the launcher really acquires the lock: `exec N>...locks/launch.lock` followed by `flock -n N`, outside comments (a lock name in a comment or echo is not accepted; Codex observed fd 8 for four engines and fd 9 for Rehabilitation; the sandbox uses `exec 8>own.lock; flock -n 8`). Lock files that are symbolic links or have extra hard links are refused; a release-directory symlink is legitimate, a lock-file symlink is not. Each launcher's resolved path, SHA-256 and release target, plus the lock's device and inode, are recorded in preflight and in the journal, and re-verified under the locks and before every step; a release swap, launcher edit or lock replacement during the operation refuses it. `apply --deployment-journal` also refuses while the deployment journal shows an unfinished activation or rollback. No launcher or lock is ever created.

`promotion-sandbox` needs the sandbox lock; production promotion does not (the sandbox `run` grants shared production directories read-only). The sandbox lock is also held when Fusion, Rehabilitation or Leverage migrate.

## Authorisation (strengthened)
One authorisation is created per step by `create_authorization()` and consists of three independent records:
1. a **session** file (random token held in the environment, component, database path, source and target version, revision, package identity, context digest, expiry), created exclusively with mode 0600;
2. a **context** file (migration id, purpose, revision, package identity, mode, the SHA-256 of the migration source file, and the database identity for one component: resolved path, device, inode, owner uid, versions);
3. an append-only **journal** record `STEP_AUTHORIZED` naming the context digest, written before the session exists.
Every engine's `_pending_guard` requires all of: token equality; session and context agree on revision (40 hex) and package identity; the context digest matches the file and the journal; the module file's own SHA-256 equals the context's migration digest; the component is one this module serves; exactly one database entry; path, device, inode and owner match the database being migrated; versions equal the database's current and this release's target; neither session nor context expired. A nonempty arbitrary revision is not enough: it must equal the journaled one, which only exists if the coordinator passed `release_integrity` (a clean checkout at exactly the authorised revision, or a package matching its manifest).

Release identity: package mode uses `manifest/IDENTITY`; Git mode uses the tree hash of the verified clean checkout. The engine never runs Git and never needs network access. The revision being migrated to is the candidate's, not the installed one.

Lifetime: 15 minutes at most, deleted in `finally` after success or failure; interrupted files are swept at the next apply or rehearse and removed by `recover --clear`. Tokens are never written to the journal or receipts. Production promotion and the sandbox are different components with different database identities, so neither session opens the other. A database that has tables but no version is refused as malformed; a database with no tables may be initialised (a zero-table file at a production path is indistinguishable from a new one by content; the coordinator's MISSING check and the backup receipt cover that case). The guard stops accidental and unsupported invocation; it does not stop an operator who can edit SQLite or the state directory.

The five guard copies are identical; `preflight` reports `GUARD_COPIES_DIFFER` otherwise.

## Protected database without a migration
`fusion-lab/state/evaluator.db` (NO_SCHEMA_CHANGE, backup required, written by Fusion's evaluator under the Fusion lock). Economics is inventory-only at `eco_meta` schema_version 1.

## Production observations supplied by Codex
28 transient timers, 28 matching persistent timer and service pairs, 28 matching calendars, 0 discrepancies; Rehabilitation's persistent timer is active; user lingering is enabled; the sandbox uses `own.lock`; the regime historical reference and `warm.py` exist; the optional correction `paths.py` is absent and is not needed by the scheduled tick. Reboot behaviour is untested.
