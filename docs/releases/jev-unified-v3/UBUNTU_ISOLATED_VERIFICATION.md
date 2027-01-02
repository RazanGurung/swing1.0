# Ubuntu isolated verification (January 2, 2027)

Read-only access through `ssh rajanai`. Nothing in production was written: no database, timer, service, release pointer or publication. Two temporary workspaces under `/tmp` held consistent backups (SQLite online backup through a read-only connection) of `fusion.db`, `evaluator.db` and `promotion.db`, read-only symlinks to the sibling inputs, and a copy of this branch's `research/ubuntu/fusion-lab`, `promotion-lab` and `deploy`. Runs were niced and limited to 3 GB virtual memory; the host was idle (load 0.19, 4 CPUs, about 5 GB available). Both workspaces and their scripts were removed; afterwards the `current` links and the fusion timers were unchanged. Python on Ubuntu is 3.14.4.

| Step | Result |
|---|---|
| Fusion copy 3 → 8 through `run_migration` | rc 0; integrity ok |
| Promotion copy 1 → 8 | rc 0 |
| `verify_applied` (new `apply` check) against the pre-migration copies | Fusion: no problems, 30 tables, expected ids 4–8. Promotion: no problems, 20 tables, expected ids 2–8. |
| New Fusion code, `positions` mode, on the migrated copy | COMPLETED; 99 files published, including `brain.json`, `brain_investigations.json`, `brain_reasoning.json`, `brain_specialists.json` |
| New Promotion code, `tick`, on the migrated copy | published `integrity.json` (5 components, 0 findings; decision-evaluation and leverage reported unavailable because they were not linked into the temporary home) and `manifest.json`; mode stayed OBSERVE_ONLY |
| Go readers on the five real publication files (copied locally to scratch, not committed) | all five served, none unavailable or invalid |

Limits: the Fusion run saw no open positions and no settled trades in the copy, so the brain documents show the current evidence state only. The Promotion run could not see the Decision Evaluation or Leverage databases. The Go readers were run locally, not on Ubuntu (Go was not exercised there). Landlock and systemd sandboxing were not used in the isolated runs; the production launchers still apply them.

Reproduce: create a temporary home, back up each database read-only, migrate the copy with `deploy/migration_orchestrator.run_migration`, run `fusion-lab/engine.py --root <tmp>/fusion-lab --home <tmp> --mode positions` and `promotion-lab/run.py --root <tmp>/promotion-lab --home <tmp> tick`, then run `JEV_REAL_PUBLICATION_ROOT=<dir> go test ./internal/research -run TestRealPublications`.
