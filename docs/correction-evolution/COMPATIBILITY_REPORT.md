# Compatibility reconciliation with Codex's production fixes

Local base `15d5fd0` (Decision Evaluation). Patches from `Documents/Codex/2026-12-24/read-the-entire-jev-research-master/`.

| Patch | Decision | Notes |
|---|---|---|
| `leverage-feed-recovery.patch` | **incorporated** (supersedes `leverage-ubuntu.patch`) | Private in-memory feed snapshot (`simlib.Sim.feeds`), settlement time bound, attempts-first queue order, timer `09,26,49:50`. Regression: `leverage-lab/tests/test_feed_lock.py`. |
| `mark-recovery.patch` | **partially incorporated** | `launch.sh`, `settlement.py`, `supplemental_marks.py` applied (depends on the private snapshot). The `mark-recovery/` service files (`watch.py`, `run.sh`, `check.py`, unit) are Codex-owned operational tooling and intentionally not copied. |
| `decision-evaluation-books-ubuntu.patch` | **incorporated** (supersedes `decision-evaluation-ubuntu.patch`) | As-of entry book (`_ReplayEntry`, `_entry_view`), attribution budget reserving a quarter for abstentions, unresolved-replay flags, `coverage.py` pending / retrying / exhausted split and `FUSION_ABSTENTION_REPLAY_UNRESOLVED`. Regression: `fusion-lab/tests/test_entry_asof.py`. |
| `fusion-ubuntu.patch`, `regime-ubuntu.patch` | already applied | Earlier branches. |
| `ubuntu-asof-quotes.patch` | **incorporated** (applies cleanly on `7f340b7`) | Opt-in `AsOfMarket` in `execution-lab/simulation/market.py`: the quote is chosen by receipt time (`seen <= n`) **before** `LIMIT 1`, so a later observation cannot hide a valid earlier one and a thin or invalid visible book is never skipped for a more favourable one. `execution-lab/engine.py` and `leverage-lab/simlib.py` now use it; the execution-lab simulate task also simulates against a private in-memory copy of the feed (64 MiB budget) so the primary feed lock is released. `execution-lab/audit_asof.py` is a read-only retrospective replay that writes a report marked `RETROSPECTIVE_REPLAY_ONLY`, `eligible_for_promotion: false`; it is never called by the engine or the tests. Regression: `execution-lab/tests/test_asof.py` (4 tests). |

All touched files were normalised to LF (`git ls-files --eol`). Commit `1a53643` (first four patches); the as-of quote patch is a separate later commit.

**As-of quote patch: scope and interactions.**
* Fusion deliberately keeps the plain `MarketData` (`fusion-lab/simlib.py` is unchanged), so the Fusion replay corrections, the as-of entry book (`_ReplayEntry`) and the replay budget are untouched.
* The leverage-lab private feed snapshot and supplemental mark recovery are untouched; `AsOfMarket` only changes which book row is read, and `CachedMarket` still wraps it.
* The execution-lab snapshot is a second, independent copy taken inside the simulate task; it does not replace the leverage-lab one.
* Behaviour change to expect: some previously simulated execution and leverage positions will now resolve as `ENTRY_QUOTE_UNAVAILABLE` (a future-stamped book can no longer stand in for the quote), and a few that were unresolved may now resolve against an earlier visible book. Past simulations are append-only and are not rewritten; use `audit_asof.py` for a labelled retrospective comparison.

**Not verified.** The deployed release directories on Ubuntu were not compared byte for byte (read-only access was not needed for the local reconciliation). Codex should diff the deployed `current` releases against this branch for the four lab directories before upgrading and report any production-only difference.

A defect found during this work and fixed: `decision-evaluation/database.py::read_only` swallowed a caller's own `OperationalError` and then yielded a second time (`generator didn't stop after throw`); the error now propagates unchanged. Regression test included.
