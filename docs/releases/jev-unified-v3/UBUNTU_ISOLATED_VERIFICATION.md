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

# Repair verification, 2027-01-02 (branch `fix/receipt-digest-blocker`)

Isolated workspaces under `/tmp` on Ubuntu (Python 3.14.4), consistent read-only backups of the real databases, the NEW source installed as `<engine>/current -> releases/v1`. Production databases, release pointers, services and timers were not touched; all workspaces, scripts and transient `claude-iso-*` units were removed afterwards, and the `current` links and timers were unchanged. The launchers ran through real `systemd-run --user` units in `jevlabs.slice` and the real `setpriv` Landlock rules; only the unit NAMES were changed (so they could not collide with a production unit). Every unit's open files were sampled while it ran: none was writable outside the isolated tree.

| Area | Result |
|---|---|
| CLI on real copies (`inventory`, `plan`, `preflight`, `backup`, `rehearse`, `apply`, `verify`, `recover`) | all rc 0; six migrations in MIGRATION_ORDER, 20 increments (DE 2→4, Leverage 1→2, Rehabilitation 1→4, sandbox 6→8, Promotion 1→8, Fusion 3→8); `verify` ok; a second `plan` is empty; migration receipt and journal (`MIGRATION_START`, 6 × `START`/`COMPLETE`, `MIGRATION_COMPLETE`) written; final backup kept |
| `test_cli_end_to_end.py` on real copies | 27 tests passed: full sequence in a Git-checkout and a packaged layout; hard kills before the first, between, after the last migration and at marker removal; forged or digest-less receipts refused; data changed after a kill refused |
| Landlock read-only grant on a live WAL database | a read-only directory grant reads `evaluation.db` with an uncheckpointed `-wal` and an open `-shm` (tables and probe rows visible); writes to the database, the `-wal` and a new file are denied (EACCES) |
| Promotion tick (real guard in `light` mode, then `launch.sh`) | exit 0; `integrity.json` census: decision-evaluation available (raw 1467, independent 481), leverage available (raw 29582, independent 28, reported 82, from the published summary), studies, learner-ingestion and experiments available; other engines' database files unchanged |
| Fusion `positions` (real guard `light`) | exit 0; `brain.json`, `brain_investigations.json`, `brain_reasoning.json`, `brain_specialists.json` published |
| Five publications through the existing Go readers | `TestRealPublicationsAreServedByTheExistingReaders` passed on the files produced above |
| Rehabilitation launcher (feedback flag off, then on in the isolated copy) | exit 0 both times; capability status AVAILABLE |
| Correction sandbox (`correction-shadow-f43e4ce/run tick`) on the migrated sandbox database | exit 0; Decision Evaluation evaluate and learn completed; integrity `unavailable: []` (5 components); the tick's own assertions passed |
| Linux suites | deploy 85 (0 skipped); rehabilitation 152; promotion 357 |

## Not verified, and why
* `guard heavy` (Rehabilitation's production service) was not exercised: it takes the shared production heavy lock, which would delay research. The launcher was run directly; the guard only checks and then runs its arguments.
* Specialist feedback: the isolated Promotion database held no feedback rows, so the "flag on" run proves the launcher works with the grant, not that a feedback row was read and used.
* The Go readers were run locally on copied publication files, not on Ubuntu. Go's own Windows permission failures in four packages are unchanged and unrelated.
* A full `package_release.py` build (needs Node 22 and a network install) was not run; the packaged layout in the tests is a synthesized manifest with the same fields the orchestrator checks.
* The scheduled timers themselves were not started; the launchers were started by hand the way a timer invokes them.

## Two traps found while verifying (no production effect)
* `correction-shadow-f43e4ce/sandbox/*` contains symbolic links into production (`/home/rajan/leverage-lab/state`, `fusion-lab/state`, and others). A copy that keeps them points at production; in isolation they must be re-pointed inside the copy, as was done here. Codex should keep this in mind for any copy of the sandbox.
* Several launchers add Landlock rules for paths that must exist (`ml-evaluation`, `trackb-ml`, `analytical-evaluation` files for Rehabilitation; `central-lab/state`, `jev-lab/history` and others for the sandbox). An isolated home without them fails in `setpriv` before the engine starts; this is not a launcher defect.
