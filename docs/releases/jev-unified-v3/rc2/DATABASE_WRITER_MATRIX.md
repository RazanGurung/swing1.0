# Database Writer Matrix

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written. Ubuntu facts are observations supplied by Codex (read-only), not accessed by this development session.

Launcher and lock paths below are Ubuntu observations supplied by Codex; this source tree is not proof of what is installed.

| Component | Installed launcher (relative to the service home) | Lock |
|---|---|---|
| Fusion | `fusion-lab/current/launch.sh` | `fusion-lab/locks/launch.lock` |
| Decision Evaluation | `decision-evaluation/current/launch.sh` | `decision-evaluation/locks/launch.lock` |
| Rehabilitation | `rehabilitation-lab/current/launch.sh` | `rehabilitation-lab/locks/launch.lock` |
| Promotion | `promotion-lab/current/launch.sh` | `promotion-lab/locks/launch.lock` |
| Leverage | `leverage-lab/current/launch.sh` | `leverage-lab/locks/launch.lock` |
| Correction sandbox | `correction-shadow-f43e4ce/run` | `correction-shadow-f43e4ce/own.lock` |

| Database | Entry points | Owner | Protection | Bypass |
|---|---|---|---|---|
| fusion.db | `fusion-lab/current/launch.sh` observer, positions, analysis | Fusion | lock + guard in `migrate()` | a direct `python engine.py` is refused by the guard when a migration is pending; raw sqlite writes are not prevented |
| evaluator.db | launcher mode evaluator | Fusion evaluator | Fusion lock; NO_SCHEMA_CHANGE | sandbox reads it read-only |
| evaluation.db | `decision-evaluation/current/launch.sh` | Decision Evaluation | lock + guard | publish.py reads only |
| rehabilitation.db | `rehabilitation-lab/current/launch.sh` (fd 9) | Rehabilitation | lock + guard (user_version) | as above |
| promotion.db (production) | `promotion-lab/current/launch.sh`, cli.py, controller.py | Promotion | lock + guard | cli.py is refused by the guard |
| promotion.db (sandbox) | `correction-shadow-f43e4ce/run` tick, review, init | Correction sandbox | `own.lock` + guard (component promotion-sandbox) | dispatch.py without `run` skips the flock but not the guard |
| leverage.db | `leverage-lab/current/launch.sh`, settlement, recovery | Leverage | lock + guard | manual starts refused while a migration is pending |
| weighting, risk, execution, regime, replay, economics | their launchers | respective engines | no pending migration in this release | lock names REQUIRES_UBUNTU_VERIFICATION |

Not reconciled by source inspection (for Codex): operator scripts outside the repository that open these databases directly; the exact replay lock name.
