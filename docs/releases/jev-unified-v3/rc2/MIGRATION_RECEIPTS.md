# Migration Receipts

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written. Ubuntu facts are observations supplied by Codex (read-only), not accessed by this development session.

Receipts are JSON with a `receipt_digest`, in the migration state directory (default `jev-lab/releases/migration`). The backup receipt also lists protected no-migration databases. Per-step authorisation files (`context-*.json`, `session-*.json`) are transient, private (0600), never receipts, and deleted when the step ends or swept after 16 minutes; the journal records only a `STEP_AUTHORIZED` event with the context digest, the revision and the package identity, never the token. The migration journal also records `launchers` (resolved launcher path, digest, release target, lock identity) in `MIGRATION_START`. The installed-release receipt records the migration receipt identity when supplied.
