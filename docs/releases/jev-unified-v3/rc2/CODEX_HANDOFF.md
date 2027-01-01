# Codex Handoff

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written. Ubuntu facts are observations supplied by Codex (read-only), not accessed by this development session.

Branch `release/jev-unified-v3-rc2`. Read FINAL_COMPATIBILITY_REVIEW.md, MIGRATION_SAFETY.md, TEST_IMPACT_INVENTORY.md and the verification plan in ACCEPTANCE_MATRIX.md. Things to confirm on Ubuntu: that each `<engine>/current` is a symlink into `<engine>/releases/`, that each installed launcher acquires its lock with `exec N>... ; flock -n N`, and that `correction-shadow-f43e4ce/run` and `own.lock` are as observed. Nothing was run; Ubuntu was not accessed by this session; the launcher and timer facts are Codex's observations. Development is paused for independent verification.
