# Failure-memory synchronization

**Root cause.** The correction workspace held 14 failures from a snapshot; the live controller held 16. No ongoing sync existed.
**Change.** `evolution/sync.py` runs first in `Controller._evolution`. It reads the upstream promotion DB read-only, keys failures by (candidate_id, classification) with a content digest (never an auto-increment id), mirrors missing ones one transaction each, and quarantines a key whose content digest changed (`ev_sync_conflicts`).
**Statuses.** NOT_CONFIGURED, SAME_SOURCE, SOURCE_UNAVAILABLE, INCOMPLETE, SYNCED_WITH_CONFLICTS, STALE_SOURCE, SYNCED. Report: upstream/recognized/unique/duplicate counts, missing, quarantined, backlog, source fingerprint and replacement, last successful reconciliation.
**Reused.** `pm_failures`, `pm_candidates`, `pm_transitions`, follow-up grouping (16 failures = 3 unique changes). Mirrored candidates are terminal, so promotion evaluation ignores them.
**Migration.** m007, additive, append-only tables (`ev_sync_*`, `ev_question_*`, `ev_knowledge`, `ev_behavior_screens`). Rollback: stop the tick; the tables are inert and may be dropped.
**Snapshot limits.** `db.SNAPSHOT_LIMITS` keeps leverage.db at 128 MiB; other sources 32 MiB. Hitting a limit raises `SnapshotLimitExceeded` (recoverable, names size and limit). The limit is never silently raised.
**Tests.** tests/test_sync.py (20). **Limitation.** Codex's deployed 128 MiB adapter source is not local; Codex must supply it.
