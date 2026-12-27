# Handoff for Codex

Branch `feature/autonomous-correction-evolution`; worktree `C:\Users\razan\Desktop\jev-correction-evolution`; base `15d5fd0`. Commits: see `git log 15d5fd0..HEAD` (compatibility, rehabilitation, fusion x2, decision evaluation, end-to-end, dashboard, docs).

Do not merge or deploy without separate authorisation. Promotion of correction-derived challengers stays disabled (`correction_promotion_authorised` unset). No step needs sudo. No step touches Track A.

Known risks and limits:
* Production improvement is **not demonstrated**. The loop is connected and tested on synthetic evidence; real prospective evidence takes the frozen observation periods.
* Rehabilitation -> Decision Evaluation lineage is not wired: Rehabilitation generates its own follow-ups and does not consume Decision Evaluation proposals (only Fusion does). The dashboard shows both, separately.
* Regime context for rejected opportunities is not stored by Fusion, so one root-cause explanation is untestable until the Market Regime engine labels them.
* The universe screen values added exposure independently; concurrency and margin are only modelled by the shadow portfolio.
* Deployed releases were not diffed against this branch.
