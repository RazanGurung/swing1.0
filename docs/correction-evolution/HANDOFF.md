# Handoff for Codex

Branch `feature/autonomous-correction-evolution`; worktree `C:\Users\razan\Desktop\jev-correction-evolution`; base `15d5fd0`. Commits: see `git log 15d5fd0..HEAD` (compatibility, rehabilitation, fusion x2, decision evaluation, end-to-end, dashboard, docs).

Do not merge or deploy without separate authorisation. Promotion of correction-derived challengers stays disabled (`correction_promotion_authorised` unset). No step needs sudo. No step touches Track A.

Known risks and limits:
* Production improvement is **not demonstrated**. The loop is connected and tested on synthetic evidence; real prospective evidence takes the frozen observation periods.
* Rehabilitation -> Decision Evaluation lineage is not wired: Rehabilitation generates its own follow-ups and does not consume Decision Evaluation proposals (only Fusion does). The dashboard shows both, separately.
* Regime context for rejected opportunities is not stored by Fusion, so one root-cause explanation is untestable until the Market Regime engine labels them.
* The universe screen values added exposure independently; concurrency and margin are only modelled by the shadow portfolio.
* Deployed releases were not diffed against this branch.
* `ubuntu-asof-quotes.patch` is incorporated (see COMPATIBILITY_REPORT). It upgrades `execution-lab` and `leverage-lab`, so both releases need the new files: `execution-lab/{engine.py,simulation/market.py,audit_asof.py,tests/test_asof.py}` and `leverage-lab/simlib.py`. `audit_asof.py` is optional and read-only; run it only deliberately. Fusion is not affected by this patch.
* Test note for Codex's audit: `risk-lab` `test_operational.Isolation` asserts nothing is written beneath its Central copy and fails if Python writes bytecode there (reproduced on `7f340b7` without the patch). Run suites with `PYTHONDONTWRITEBYTECODE=1`; the engine itself is unaffected.
