# Test Impact Inventory

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written. Ubuntu facts are observations supplied by Codex (read-only), not accessed by this development session.

## Tests that the new guard affects
Most engine tests migrate an empty temporary database, which is still allowed. Only tests that upgrade an existing older schema are affected:
| File | Tests | Change |
|---|---|---|
| promotion-lab/tests/test_migration_upgrade.py | upgrade 7 to 8, fresh equals upgrade, interrupted migration then real upgrade | EXISTING_UPDATED: obtain the coordinator's authorisation for the temporary database; assertions unchanged; two tests added |
| rehabilitation-lab/tests/test_feedback_migration.py | upgrade 2 to 4, interrupted upgrade | EXISTING_UPDATED likewise; one test added |
| leverage-lab/tests/test_evidence_eligibility.py | migration 2 idempotent | EXISTING_UNCHANGED (already-current schema) |
| fusion-lab/tests/test_brain_reconciliation.py, decision-evaluation/tests/common.py, rehabilitation-lab/tests/test_foundation.py and the other engine suites | fresh or current schemas | EXISTING_UNCHANGED |

`tests/migration_auth.py` (five engine test directories) is a helper, not a bypass: it calls the coordinator's `create_authorization()` for the temporary database and deletes the authorisation afterwards. No flag disables the guard and the guard has no test branch.

## The fifty requirements
| Area | Requirement | Classification | Where | Execution |
|---|---|---|---|---|
| Launcher resolution | 1 production layout | NEW_TEST_WRITTEN | deploy/tests/test_migration_launchers.py | NOT_RUN_TESTING_FREEZE |
|  | 2 sandbox own.lock | NEW_TEST_WRITTEN | same | NOT_RUN_TESTING_FREEZE |
|  | 3 release symlink accepted | NEW_TEST_WRITTEN | same | NOT_RUN_TESTING_FREEZE |
|  | 4 missing pointer | NEW_TEST_WRITTEN | same | NOT_RUN_TESTING_FREEZE |
|  | 5 broken pointer | NEW_TEST_WRITTEN | same | NOT_RUN_TESTING_FREEZE |
|  | 6 pointer outside engine releases | NEW_TEST_WRITTEN | same | NOT_RUN_TESTING_FREEZE |
|  | 7 wrong launcher ownership | NEW_TEST_WRITTEN | same (comment-only and open-without-flock) | NOT_RUN_TESTING_FREEZE |
|  | 8 missing lock | NEW_TEST_WRITTEN | same | NOT_RUN_TESTING_FREEZE |
|  | 9 symlinked lock | NEW_TEST_WRITTEN | same | NOT_RUN_TESTING_FREEZE |
|  | 10 hard-linked lock | NEW_TEST_WRITTEN | same | NOT_RUN_TESTING_FREEZE |
|  | 11 writer contention | NEW_TEST_WRITTEN | same | NOT_RUN_TESTING_FREEZE |
|  | 12 pointer changed | NEW_TEST_WRITTEN | same (swap and edited launcher) | NOT_RUN_TESTING_FREEZE |
|  | 13 repository launcher cannot substitute | NEW_TEST_WRITTEN | same | NOT_RUN_TESTING_FREEZE |
|  | 14 rehearsal layout | NEW_TEST_WRITTEN | same | NOT_RUN_TESTING_FREEZE |
| Authorisation | 15 authorised migration | NEW_TEST_WRITTEN | deploy/tests/test_migration_authorization.py (all five engines) | NOT_RUN_TESTING_FREEZE |
|  | 16 direct migration refused | NEW_TEST_WRITTEN | same; EXISTING_UPDATED refusal tests in promotion and rehabilitation | NOT_RUN_TESTING_FREEZE |
|  | 17 18 wrong or arbitrary revision | NEW_TEST_WRITTEN | same | NOT_RUN_TESTING_FREEZE |
|  | 19 package identity | NEW_TEST_WRITTEN | same | NOT_RUN_TESTING_FREEZE |
|  | 20 migration definition | NEW_TEST_WRITTEN | same | NOT_RUN_TESTING_FREEZE |
|  | 21 component | NEW_TEST_WRITTEN | same | NOT_RUN_TESTING_FREEZE |
|  | 22 32 path, unrelated database | NEW_TEST_WRITTEN | same | NOT_RUN_TESTING_FREEZE |
|  | 23 50 inode, replaced database | NEW_TEST_WRITTEN | same | NOT_RUN_TESTING_FREEZE |
|  | 24 25 versions | NEW_TEST_WRITTEN | same | NOT_RUN_TESTING_FREEZE |
|  | 26 27 28 expired, missing, malformed | NEW_TEST_WRITTEN | same | NOT_RUN_TESTING_FREEZE |
|  | 29 copied operation / tampered context | NEW_TEST_WRITTEN | same | NOT_RUN_TESTING_FREEZE |
|  | 30 31 reuse after completion, leftover after interruption | NEW_TEST_WRITTEN | same | NOT_RUN_TESTING_FREEZE |
|  | 33 34 promotion versus sandbox | NEW_TEST_WRITTEN | same | NOT_RUN_TESTING_FREEZE |
| Engine compatibility | 35 current schema, 37 fresh init, 39 idempotent | NEW_TEST_WRITTEN | same; idempotency also EXISTING_UPDATED in promotion and rehabilitation tests | NOT_RUN_TESTING_FREEZE |
|  | 36 read-only consumer | COVERED_BY_EXISTING_TEST | promotion test_isolation (read-only opens); reads never reach migrate() | NOT_RUN_TESTING_FREEZE |
|  | 38 existing schema cannot upgrade without coordination | NEW_TEST_WRITTEN | promotion and rehabilitation refusal tests | NOT_RUN_TESTING_FREEZE |
|  | 40-44 evidence, decisions, proposals, append-only, evaluation history preserved | EXISTING_UPDATED | promotion test_migration_upgrade (rows kept, append-only triggers), rehabilitation test_feedback_migration; engine suites unchanged | NOT_RUN_TESTING_FREEZE |
|  | 45 rollback refusal behaviour | COVERED_BY_EXISTING_TEST | engine rollback/downgrade refusals in existing suites and orchestrator DOWNGRADE_REFUSED; REQUIRES_UBUNTU_VERIFICATION for the real databases | NOT_RUN_TESTING_FREEZE |
| Recovery | 46 interrupted migration journal | NEW_TEST_WRITTEN | CoordinatorCleanup (STEP_AUTHORIZED recorded) | NOT_RUN_TESTING_FREEZE |
|  | 47 failed step invalidates authorisation | NEW_TEST_WRITTEN | CoordinatorCleanup | NOT_RUN_TESTING_FREEZE |
|  | 48 missing recovery information | REQUIRES_UBUNTU_VERIFICATION | in-progress marker refusal needs a verified release; Stage C | NOT_RUN_TESTING_FREEZE |
|  | 49 rehearsal cannot modify production | REQUIRES_UBUNTU_VERIFICATION | copies-share-identity refusal; Stage C | NOT_RUN_TESTING_FREEZE |
|  | 50 changed database identity | NEW_TEST_WRITTEN | same as 23 | NOT_RUN_TESTING_FREEZE |

Remaining uncovered by a written test: 48 and 49 (need a verified release and real copies), and real-database rollback (45) on Ubuntu. No pass counts exist because nothing has been executed.
