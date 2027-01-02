# Codex handoff: V3 production alignment

Branch `fix/jev-v3-production-alignment` (from `origin/main` 96a83f5). Nothing is merged or deployed; no production database, timer, service or release pointer was changed. Read-only Ubuntu access and isolated temporary workspaces were used (see UBUNTU_ISOLATED_VERIFICATION.md); both workspaces were deleted afterwards.

## What is ready
1. **Migration preservation in `apply`.** `deploy/migration_orchestrator.py cmd_apply` now runs the same protected-record verification as `rehearse` (`verify_applied`: row digests on the earlier columns, exact expected migration ids, per-table checksums) against the FINAL consistent pre-migration backup taken under the locks, before it records success. Data that is backed up but not migrated (`evaluator.db`, under Fusion's lock) must be unchanged. Any failure journals `RECOVERY_REQUIRED`, keeps `in-progress.json`, and returns 3, so activation and a blind retry stay blocked. `recover` no longer clears a database that sits at its target version but differs from the final backup. Results are written to the migration receipt (`preservation`).
2. **Five missing publications.** Source and Go readers already existed in `main`; they are absent on Ubuntu only because the installed engine releases are old (deployed Fusion `publish.py` and Promotion `publish.py` contain no brain or integrity code). Produced from consistent copies of the real production databases in isolation: `fusion/brain.json`, `brain_specialists.json`, `brain_investigations.json`, `brain_reasoning.json` and `promotion/integrity.json`. The existing Go readers serve all five (`JEV_REAL_PUBLICATION_ROOT` test in `internal/research/real_publication_test.go`, skipped by default).
3. **Migrations on real data.** Copies of the production Fusion (3→8) and Promotion (1→8) databases migrated through the orchestrator's authorised path under Python 3.14.4; preservation problems: none (30 and 20 tables checked; expected ids 4..8 and 2..8).
4. **Preserved, not overwritten.** `fusion_predecision.py`, `receiver.py` and the `pre/` package match the deployed Ubuntu Fusion files byte for byte. The source `fusion-lab/launch.sh` is a superset of the deployed launcher: it keeps the promotion-requests read rule and adds the economics read rule. No timer unit, resource guard or recovery script is edited by any commit on this branch except through the tests listed in ISOLATED_VERIFICATION_RESULTS.md.

## What Codex should verify on Ubuntu (read-only unless stated)
* Production versions still match the register: Fusion 3, Promotion 1, Rehabilitation 1, Decision Evaluation 2, correction sandbox 6, Leverage 1 (six databases, 20 increments). Any other version means stop.
* The correction timer still calls `correction-shadow-efe62e8/run`, which redirects `tick` to `correction-shadow-f43e4ce/run`. Only the V6 workspace writes scheduled evidence; both must be kept.
* Schedule ownership: 28 transient user timers exist. The migration tool neither creates nor stops timers; the operator must stop the writers named in DEPLOYMENT_SEQUENCE.md and restore exactly that set. Confirm no duplicate unit is created when the new releases are linked.
* After deployment, dashboard compatibility should rise from 143/148 to 148/148 once Fusion and Promotion run the new releases and publish once.
* Procedure for the findings that need production evidence: AUDIT_FINDINGS_STATUS.md.

## Dependencies
Fusion and Promotion engine releases must be installed together with their migrations (order in DEPLOYMENT_SEQUENCE.md). The dashboard revision is independent of the engines and tolerates missing publications ("not published"). The private regime reference and calendar reference stay outside Git and are read in place.

## Open or deferred
JEV Brain naming is a separate commit (`e5599f6`; JEV_BRAIN_NAMING.md). Audit findings 1, 3, 6, 7 and 9 are not implemented (AUDIT_FINDINGS_STATUS.md); they need Codex's consent and production evidence. Browser screenshots of the naming changes were not taken.

## Repair of the 2027-01-02 apply blocker (branch `fix/receipt-digest-blocker`)
1. `load_receipt` restores the verified `receipt_digest` (root cause of `KeyError` at `MIGRATION_START`); integrity, kind and missing-digest refusals unchanged; `cmd_verify` was the only other caller and was unaffected.
2. `STATE_DEFAULT` was undefined (any command without `--state-dir` crashed): now `migration-state` under the installation root.
3. Migration ids carry a random suffix (a retry in the same second could reuse a backup directory).
4. Completion durability and recovery of the intermediate states; one authoritative dependency order (DEPLOYMENT_SEQUENCE.md, "Coordinator reference").
5. Promotion and Rehabilitation launcher read-only grants.
6. New `deploy/tests/test_cli_end_to_end.py` drives inventory, plan, preflight, backup, rehearse, apply, verify and recover through the real CLI, in a Git-checkout and a packaged layout, with hard kills before the first migration, between migrations, after the last migration and at marker removal. `JEV_E2E_REAL_DBS=<dir>` runs it on consistent copies of real databases.
