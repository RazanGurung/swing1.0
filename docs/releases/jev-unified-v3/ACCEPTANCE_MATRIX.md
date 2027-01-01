# Acceptance matrix (every item `NOT_RUN_TESTING_FREEZE`; earlier passing tests do not count for this candidate)

| Area | Requirement | Verification (after the freeze) | Production access | Failure response |
|---|---|---|---|---|
| Release integrity | all branch functionality present; no tracked dependencies, credentials or evidence; reproducible build | inclusion matrix re-check, `git ls-files` audit, build twice and compare digests | no | stop consolidation |
| Database safety | each migration path; repeat; interruption; unknown-schema refusal; shared-file refusal; record preservation; restore; previous-version compatibility | `migration_orchestrator.py preflight/rehearse/verify` on copies plus the existing per-engine migration tests | copies only | stop; do not apply |
| Research continuity | collectors, storage and gap recovery continue; no duplicate market data or learning evidence; pending opportunities and paper portfolios intact | scheduled-run observation; the engines' test suites | yes (read) | roll back engines |
| Central Brain | pre-decision timing; specialists available with explicit fallbacks; accepted and rejected trades evaluated; bounded failure investigations; materially different alternatives; no unauthorised promotion; learning works with LLMs off | `verify-*.sh`, the Central Brain, promotion and rehabilitation suites | read | disable flags, roll back |
| Dashboard | authentication, LAN, Tailscale, mobile, pages, workflow, statuses, missing publications, API compatibility, rollback | browser verification against a copy, `verify-intelligence-dashboard.sh` | yes | roll back pair |
| Infrastructure | resource guards, schedules, reboot persistence, no overlap, no port 5002, engine rollback | systemd and guard checks by Codex | yes | contain, then roll back |
