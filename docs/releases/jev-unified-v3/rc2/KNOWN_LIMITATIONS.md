# Known Limitations

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written. Production observations are supplied by Codex (read-only) and are marked as such.

- All new and changed Python, shell and Go code is unexecuted and uncompiled.
- The route inventory entry for the installed release was hand-inserted; regenerate in verification.
- Install map and classification are heuristic; sandbox lock and launcher paths are confirmed only by Codex's read.
- Existing tests that build partly migrated databases need a migration session now that the guard is unconditional.
- Economics has no orchestrated migration; evaluator.db has no schema version.
- Manual writes by someone using sqlite directly are not prevented by any of this.
- Persistent timers are reported present by Codex; reboot recovery is untested; 6 timers differ in OnCalendar from the templates.
- paths.py for the f43e4ce sandbox and the regime initialisation helpers need Ubuntu verification.
- Database rollback is manual by design.
