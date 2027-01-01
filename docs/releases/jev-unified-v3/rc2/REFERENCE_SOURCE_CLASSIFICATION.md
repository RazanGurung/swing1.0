# Reference Source Classification

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written. Production observations are supplied by Codex (read-only) and are marked as such.

240 reference-only entries (heuristic, from byte comparison and directory semantics). After the dispatcher trace, 12 entries that were ACTIVE_SOURCE_REQUIRES_PORT were reclassified: audit.py, inspectdb, probe_ops.py and the `unit` helper are OPTIONAL_DIAGNOSTIC_ONLY; regression.py, regression-run, regression-unit, test_paired.py and fusion test_pre.py are TEST_ONLY; the private `src/.../db.py` is PRIVATE_RUNTIME_DEPENDENCY; regime check_reference.py and initialize.py are REQUIRES_UBUNTU_VERIFICATION. ACTIVE_SOURCE_REQUIRES_PORT is now 0.

## Dispatcher trace
Scheduled production task: `tick`, whose chain is run, dispatch.py, integrity_adapter.py, census_guard.py, leverage_review.py, pair_route.py, paired_v1.py, paired_entry.py, sensitivity.py. All nine are PRESENT_IN_RC2. Manual tasks `audit` (audit.py) and `paths` (paths.py) are PRESENT_IN_RECOVERY_ARCHIVE only and OPTIONAL_DIAGNOSTIC_ONLY; paths.py appears only under the retired efe62e8 directory, so whether f43e4ce holds it is REQUIRES_UBUNTU_VERIFICATION. No file is GENUINELY_MISSING for the scheduled path. Nothing was ported, and nothing was reconstructed.
