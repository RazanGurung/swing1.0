# Known Limitations

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written. Ubuntu facts are observations supplied by Codex (read-only), not accessed by this development session.

- All new and changed Python, shell and Go code is unexecuted and uncompiled; the written tests have never run and establish nothing about compatibility until they do.
- The route inventory entry for the installed release was hand-inserted; regenerate in verification.
- Install map and classification are heuristic; the lock and launcher facts rest on Codex's observation.
- The recognition of lock acquisition is textual (`exec N>...lock` then `flock -n N`); a launcher that acquires the lock some other way is refused, by design, and would need its recognised pattern documented.
- The application-level authorisation stops accidental and unsupported invocation only; it cannot stop an operator who can write the state directory or edit SQLite directly.
- A zero-table database file at a production path is initialised like a new one (indistinguishable by content); production safety there rests on the coordinator's MISSING check and backup receipts.
- Tests that create older databases must use `migration_auth.authorized`; any other test that builds an older schema will be refused by design.
- Economics has no orchestrated migration; evaluator.db has no schema version.
- Persistent timers are reported matching by Codex; reboot recovery is untested.
- Database rollback is manual by design.
