# Database Writer Matrix

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written. Production observations are supplied by Codex (read-only) and are marked as such.

Derived from source (launchers, database modules, dispatch.py) plus Codex's observed lock paths. `Bypass` asks whether another process could write without the protection.

| Database | Entry point | Lock | Owner | Migration protection | Startup behaviour | Bypass |
|---|---|---|---|---|---|---|
| fusion.db | fusion-lab/launch.sh observer, positions, analysis | fusion-lab/locks/launch.lock (flock -n) | Fusion | guard inside migrate | refuse pending migration, exit | direct `python engine.py` is now refused by the guard; raw sqlite writes are not prevented |
| evaluator.db | launch.sh evaluator (fusion evaluator.py) | fusion launch lock | Fusion evaluator | none needed (NO_SCHEMA_CHANGE) | CREATE IF NOT EXISTS | sandbox reads it read-only |
| evaluation.db | decision-evaluation/launch.sh, engine.py | decision-evaluation/locks/launch.lock | Decision Evaluation | guard | as above | publish.py reads only |
| rehabilitation.db | rehabilitation-lab/launch.sh, engine.py | rehabilitation-lab/locks/launch.lock | Rehabilitation | guard (user_version) | as above | tests open temp DBs |
| promotion.db (production) | promotion-lab/launch.sh, promotionlab/cli.py, controller.py | promotion-lab/locks/launch.lock | Promotion | guard | as above | cli.py direct call is refused by the guard |
| promotion.db (sandbox) | correction-shadow-f43e4ce/run tick, review, init | correction-shadow-f43e4ce/own.lock (fd 8) | Correction sandbox | guard | as above | dispatch.py invoked without `run` skips the flock but not the guard |
| leverage.db | leverage-lab/launch.sh, engine.py, settlement.py, recovery.py | leverage-lab/locks/launch.lock | Leverage | guard | as above | recovery.py and settlement.py are started by the launcher; a manual start is refused by the guard if a migration is pending |
| weighting, risk, execution, regime, replay, economics | their launchers | their own locks | respective engines | no pending migration in this release (versions at target) | n/a | REQUIRES_UBUNTU_VERIFICATION for lock names |

Unreconciled by source inspection, for Codex: whether any operator script outside the repository opens these databases with sqlite directly; the exact replay lock name used by regime and replay installers.
