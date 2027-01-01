# Shared database protection

Codex found that the autonomous-correction sandbox shares the underlying production files for Fusion, the Fusion evaluator, Rehabilitation and Leverage, and owns independent Promotion and Decision Evaluation databases. Running an upgraded engine or migration through the sandbox would therefore migrate production.

Rules built into `deploy/migration_orchestrator.py` (not run): every path is resolved with `os.path.realpath` (symbolic links); identity is `(st_dev, st_ino)` (hard links and bind-equal files); two entries with the same identity are ONE database, reported as `SHARED_UNDERLYING_FILE` and refused until migrated once through the owning writer; `--extra name=path` lets the operator add the sandbox's paths so they are compared; a rehearsal copy that shares an identity with production is refused; only `backup` opens a file, read-only; a missing or unreadable file is refused.

Procedure for Codex: (1) list the sandbox's database paths (`--extra`); (2) run `inventory` and read every `shared_with`; (3) the owner of a shared file is the production writer named in ENGINE_INVENTORY.md; (4) stop the sandbox before migrating it; (5) rehearse only on backups restored to new files, never on a sandbox path that resolves to production.
