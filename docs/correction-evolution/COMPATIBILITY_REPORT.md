# Compatibility reconciliation with Codex's production fixes

Local base `15d5fd0` (Decision Evaluation). Patches from `Documents/Codex/2026-12-24/read-the-entire-jev-research-master/`.

| Patch | Decision | Notes |
|---|---|---|
| `leverage-feed-recovery.patch` | **incorporated** (supersedes `leverage-ubuntu.patch`) | Private in-memory feed snapshot (`simlib.Sim.feeds`), settlement time bound, attempts-first queue order, timer `09,26,49:50`. Regression: `leverage-lab/tests/test_feed_lock.py`. |
| `mark-recovery.patch` | **partially incorporated** | `launch.sh`, `settlement.py`, `supplemental_marks.py` applied (depends on the private snapshot). The `mark-recovery/` service files (`watch.py`, `run.sh`, `check.py`, unit) are Codex-owned operational tooling and intentionally not copied. |
| `decision-evaluation-books-ubuntu.patch` | **incorporated** (supersedes `decision-evaluation-ubuntu.patch`) | As-of entry book (`_ReplayEntry`, `_entry_view`), attribution budget reserving a quarter for abstentions, unresolved-replay flags, `coverage.py` pending / retrying / exhausted split and `FUSION_ABSTENTION_REPLAY_UNRESOLVED`. Regression: `fusion-lab/tests/test_entry_asof.py`. |
| `fusion-ubuntu.patch`, `regime-ubuntu.patch` | already applied | Earlier branches. |

All touched files were normalised to LF (`git ls-files --eol`). Commit `1a53643`.

**Not verified.** The deployed release directories on Ubuntu were not compared byte for byte (read-only access was not needed for the local reconciliation). Codex should diff the deployed `current` releases against this branch for the four lab directories before upgrading and report any production-only difference.

A defect found during this work and fixed: `decision-evaluation/database.py::read_only` swallowed a caller's own `OperationalError` and then yielded a second time (`generator didn't stop after throw`); the error now propagates unchanged. Regression test included.
