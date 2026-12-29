# Handoff for Codex (nothing here has been pushed, merged or deployed)

Branch `feature/autonomous-trade-economics` (from `feature/autonomous-knowledge-promotion` @ abe34a3). Worktree `C:\Users\razan\Desktop\jev-trade-economics`.

1. Scope: economics-lab (new), additive hook in fusion-lab, read-only Go API, Research Lab pages, deployment scripts. Primary Fusion portfolio unchanged by default.
2. Fusion files touched: `economics_core.py` (new), `pipeline.py` (EV stage hook), `correction.py` (economics bounds, inbox scan of two directories), `analysis.py` (`current_value`), `configuration.py` (`economics_inbox_dir`), `launch.sh` (Landlock read rule for `economics`). All default-off; 143 Fusion tests pass on Python 3.13 and 3.10.12.
3. Preserve Codex's deployed Fusion pre-decision integration (`fusion_predecision.py`, `pre/`, `pipeline.py` hunks): the pipeline edit is additive around the EV stage only; merge by hunk, never overwrite.
4. `economics_core.py` must be byte-identical in `fusion-lab/` and `economics-lab/economicslab/` (a test asserts it; `verify-economics-engine.sh` also compares).
5. promotion-lab: only `routing.py` changed (economics categories recorded as `NO_FUSION_RECEIVER`). Its frozen protocol v1 is untouched. 50 tests pass.
6. Go: `internal/research/economics.go`, config `PEZ_RESEARCH_ECONOMICS_DIR`, routes `/api/research/economics/*`, route policy, regenerated route inventory, route-count guard 162 -> 172. `internal/handlers/websocket` has a failure that also occurs without this branch's changes (verified with the changes stashed).
7. Frontend: group "Trade Economics Intelligence" (7 pages), tests, rebuilt `web/dist`. Research Lab vitest suite: 2,416 tests, all pass. No browser verification this session.
8. Publication envelope matches the other engines (`schema_version`, `generated_at`, `data`; manifest last).
9. Deployment: `deploy/install-economics-engine.sh` (--dry-run, --staged, --transient-shadow; persistent refused), `verify-...`, `rollback-...`, `launch.sh` (systemd-run, jevlabs.slice, Landlock; fd 9 untouched). Never run on Ubuntu.
10. Read-only Ubuntu comparison of deployed leverage-lab, depth-paper-v1, depth-evidence-v1, replay and promotion wrappers against git was NOT performed. Please do it before staging: do not regress deployed leverage-lab recovery.py/settlement.py/launch.sh, depth-paper-v1/worker.py, depth-evidence-v1/bridge.py, fusion-lab fusion_predecision.py/pre/pipeline.py/receiver.py.
11. The adapter reads Fusion's schema as in this repo; verify column names against the deployed Fusion database (read-only) before the transient run.
12. Candle reader: `~/replay-lab/current/replaylab` and `~/jev-lab/history`; absence is recorded as an incident and no outcome is invented.
13. Track A window ends 2026-12-31T17:24:00.799Z. No daemon-reload before then; CANARY_PAPER / APPROVED_PAPER are refused before it and without `--track-a-verified` / deployment verification.
14. Open limitations are listed in ACCEPTANCE.md (no Paper Trading economics selector, no browser verification, economics promotion blocked on promotion protocol v2, cost calibration untested against a real executed position, no VALIDATED path until execution evidence exists). Promotion stays disabled and the frozen promotion protocol is unchanged.
14a. Second checkpoint adds: cost estimation, joint action scoring in every tick, Level-1 matched comparisons, missed-value accounting, three more read-only routes (route-count guard 175).
15. Suggested investigation while this is reviewed (from the request): why Dynamic Weighting is missing from Fusion decisions, why Market Regime returns UNKNOWN, and how Central's profitable trades compare with Fusion's rejected opportunities.
