# Acceptance Matrix and Final Verification Plan

Verification status: NOT_RUN_TESTING_FREEZE for every item. This is the plan Codex executes AFTER the project owner lifts the testing freeze. Nothing in it has been executed.

## Stage A. Local source verification
- Confirm the GitHub revision and tree for `release/jev-unified-v3-rc2`; confirm ancestry from f2fcfb6, 125983e and 78d739c.
- Source integrity: no `web/dist`, no `node_modules`, no databases or credentials in the tree.
- Python engine suites (every `research/ubuntu/*/tests`), including the updated promotion and rehabilitation upgrade tests.
- Migration suites: `python -I -m unittest discover -s deploy/tests` (launchers, authorisation; needs POSIX flock and symlinks).
- Deployment tooling: `deployment_state.py`, recovery and rollback scripts against a temporary tree.
- Go suites; frontend suites (`route-contract` and page tests).
- Route inventory: `sh deploy/generate-route-inventory.sh`; commit any difference and reconcile counts.

## Stage B. Clean release packaging
- `deploy/package_release.py package` from a clean clone at the approved revision; `verify`.
- Frontend built from exactly that revision (fresh V3 assets; `verify-installed-dist`).
- Backend compiled for linux/amd64; research artifact inventory; package checksums; IDENTITY.
- Frontend and backend agree on routes; no prohibited artifact (env, keys, databases, node_modules, private reference files).

## Stage C. Isolated database rehearsal
- Independent copies of the six upgradeable databases plus evaluator.db; existing records preserved.
- All 20 migration applications via `rehearse`; the authorisation path exercised by the real engines.
- Unauthorised migration refusal (direct call, engine launcher, wrong revision, wrong database).
- Interrupted migration and `recover`; the in-progress marker blocks a blind retry (test item 48); rehearsal copies cannot share identity with production (item 49).
- Existing schema compatibility; database rollback feasibility from the final backup.

## Stage D. Dashboard verification
- Desktop and mobile browsers; every navigation destination; the 11 legacy handlers; API integration.
- Installed Release page (incomplete, partial, rolled-back, unknown-engine states).
- Fusion as central brain, Central as benchmark, paper trading, correction lifecycle, historical learning.
- Missing-evidence states (unknown versus zero); authentication; WebSocket and chunk-refresh behaviour.

## Stage E. Production preparation (Codex, on Ubuntu, read-only first)
- Production revision inventory; actual database versions against 3/2/1/1/6/1.
- Each `<engine>/current` is a symlink into `<engine>/releases/`; each installed launcher acquires its lock; the sandbox `run` and `own.lock` as observed.
- Private dependencies; backup receipts; resource capacity; existing schedules (28 persistent pairs matching); reboot persistence.
- Final release readiness decision.

## Stage F. Future consolidation and deployment (not authorised by this assignment)
- GitHub `main` becomes the single source of truth; the approved revision is packaged reproducibly; Ubuntu runs exactly that release; existing data preserved; dashboard on port 5001; port 5002 stays retired. Separate approval required.

## Requirement classes carried forward
Migration: sandbox lock, writer contention, direct-call refusal, missing or invalid backup or rehearsal receipts, changed revision or database identity, shared file identity, interrupted recovery, evaluator.db preserved, Rehabilitation rollback compatibility, Economics inventory only. Deployment: clean package, no stale V2 frontend, installed receipt and RECEIPT_PENDING handling, interrupted activation and rollback, repeated recovery, reboot persistence, duplicate-timer prevention. Autonomous research: continuity, single paired-replay owner, no duplicate claims or evidence, 20x ceiling, no unauthorised promotion or LLM activation, no live money.
