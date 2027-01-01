# Rollback compatibility matrix (static reading; nothing verified by execution)

Reading of the migration code: the schema_migrations-based engines (Fusion, Decision Evaluation, Leverage, Promotion) only apply versions missing from the applied set, so an older binary ignores newer tables and applied rows. Rehabilitation's `migrate` raises `database schema is newer than this engine` when `user_version` exceeds its migration count, so an older Rehabilitation binary REFUSES to open a migrated database. Every classification below is therefore a reading, not a verification.

| Migration | Classification | Reason and note |
|---|---|---|
| Fusion m004-m008 | CODE_ROLLBACK_COMPATIBLE (unverified) | additive tables, ignored by the older `migrate`; but rows written after activation are invisible to the older code and are not lost only while the database is kept |
| Decision Evaluation m003, m004 | CODE_ROLLBACK_COMPATIBLE (unverified) | same |
| Rehabilitation m002-m004 | REQUIRES_DATABASE_RESTORE | older code refuses a newer `user_version`; restoring loses records written after the backup unless exported first |
| Promotion m002-m008 | CODE_ROLLBACK_COMPATIBLE (unverified) | additive; older controller ignores later `ev_*` tables. Lifecycle states written by newer code may be unknown to older code: REQUIRES_MANUAL_RECONCILIATION before re-enabling anything |
| Leverage m002 | CODE_ROLLBACK_COMPATIBLE (unverified) | supplemental table only |
| Engine-start implicit migration | UNKNOWN | whether each previous release tolerates the extra `schema_migrations` rows is not established by source |

Preservation rule: a restore never overwrites newer rows silently. Export the records written since the backup first (each table is append-only by trigger), restore, then reconcile by hand. Restoring an older database while the newer code is running is forbidden. Writes to the same database by two code versions at once are forbidden.
