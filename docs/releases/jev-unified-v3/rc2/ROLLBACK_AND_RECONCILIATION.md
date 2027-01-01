# Rollback And Reconciliation

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written.

The activation scripts move through ACTIVATING, VERIFYING and ACTIVE, and record ROLLBACK_REQUIRED, ROLLING_BACK, ROLLED_BACK or MANUAL_RECOVERY_REQUIRED on failure. Database rollback is by restoring the verified pre-migration backup, never by reversing migrations. `rollback-intelligence-dashboard.sh` has not yet been adapted to the journal (known gap).
