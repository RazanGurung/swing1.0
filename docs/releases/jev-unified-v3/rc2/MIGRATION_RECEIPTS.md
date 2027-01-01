# Migration Receipts

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written. Production observations are supplied by Codex (read-only) and are marked as such.

Receipts are JSON with a `receipt_digest`, in the migration state directory (default `jev-lab/releases/migration`). The backup receipt now also lists protected no-migration databases (evaluator.db). Session files (`session-*.token`) are transient authorisations, not receipts, and are deleted after each step. `migration-journal.jsonl` is append-only. The installed-release receipt records the migration receipt identity when supplied.
