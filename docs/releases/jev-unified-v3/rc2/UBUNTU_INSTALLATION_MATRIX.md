# Ubuntu Installation Matrix

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written. Production observations are supplied by Codex (read-only) and are marked as such.

Files: `install-map.tsv` (138 source files), `dispatcher-dependencies.tsv`, `timer-reconciliation.tsv`, `unit-authority.tsv`.

## Correction sandbox layout
- Staged by the release: the nine files under `home/correction-shadow-f43e4ce/` (PRESENT_IN_RC2). They are read-only to the sandbox (landlock reads `$PWD`).
- `src/`: a private copy of engine source (promotion-lab, decision-evaluation, ...) staged from the release revision. The recovered `src/promotion-lab/promotionlab/db.py` is an older private copy and must not be installed over the current V3 module.
- Writable: `sandbox/` and `scratch/` only. Read-only production inputs: decision-evaluation, promotion-lab, fusion-lab, central-lab, leverage-lab, rehabilitation-lab state, and the research runtime folders listed in `run`. `init` copies production `promotion.db` and `evaluation.db` into the sandbox read-only-immutably.
- Independent state: `sandbox/promotion-lab/state` (its own `promotion.db`, schema 6 to 8).
- Inputs keep arriving because the sandbox reads production state directly each tick.

`run` in `correction-shadow-efe62e8` redirects to the f43e4ce `run`; the scheduled timer is `correction-shadow-tick.timer`.
