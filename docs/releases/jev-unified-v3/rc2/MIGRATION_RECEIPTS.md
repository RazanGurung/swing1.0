# Migration Receipts

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written.

Receipts are JSON with a `receipt_digest`. Backup and rehearsal receipts, `migration-receipt-<id>.json` and `migration-journal.jsonl` live in the migration state directory (default `jev-lab/releases/migration`). Rollback class per engine is recorded in `ROLLBACK_CLASS`. Receipts contain digests and counts, never database contents.
