# Interrupted Deployment Recovery

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written. Production observations are supplied by Codex (read-only) and are marked as such.

States: PREPARED, BACKED_UP, REHEARSED, WRITERS_ISOLATED, MIGRATING, MIGRATED, STAGED, ACTIVATING, VERIFYING, **RECEIPT_PENDING**, ACTIVE, ROLLBACK_REQUIRED, ROLLING_BACK, ROLLED_BACK, MANUAL_RECOVERY_REQUIRED. ACTIVE can move to ROLLBACK_REQUIRED for an operator rollback.

`recover-deployment.sh --release-id ID` reads the journal and acts on what is installed:
| Interruption | Action |
|---|---|
| Before activation, or after backup | nothing to undo; stage again |
| After migration | database rollback is separate; journal stays MIGRATED |
| After previous frontend moved / new frontend installed / before binary / after binary | rollback script compares the installed binary and frontend digests with the release and the previous pair and restores only what differs |
| During restart or health verification | rollback, journal ROLLBACK_REQUIRED, ROLLING_BACK |
| During receipt publication | RECEIPT_PENDING stays; `complete` publishes again; the healthy application is not rolled back |
| During rollback | rollback is idempotent; rerun |
| Ambiguous binary | refused, MANUAL_RECOVERY_REQUIRED |
A repeated invocation is safe because no step assumes a previous one did or did not complete.
