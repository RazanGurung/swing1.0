# Interrupted Deployment Recovery

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written.

`deploy/deployment_state.py` keeps an fsynced append-only journal. States: PREPARED, BACKED_UP, REHEARSED, WRITERS_ISOLATED, MIGRATING, MIGRATED, STAGED, ACTIVATING, VERIFYING, ACTIVE, ROLLBACK_REQUIRED, ROLLING_BACK, ROLLED_BACK, MANUAL_RECOVERY_REQUIRED. `begin` refuses over an unfinished deployment, `guard` blocks engine starts, and `reconcile` compares the receipt with the installed application.
