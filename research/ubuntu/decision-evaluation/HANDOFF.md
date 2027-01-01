# Handoff for Codex (Ubuntu deployment)

Branch `feature/autonomous-decision-evaluation`, built on `feature/autonomous-leverage-exploration` (`eb72fd8`). **Nothing here has been pushed, merged or deployed.** Develop-time verification was local (Windows) plus a Linux rehearsal in WSL.

1. **What changes.** New engine `research/ubuntu/decision-evaluation/`; a small Fusion patch (`fusion-lab/analysis.py`, no schema or protocol change); Go read-only routes (10); four dashboard pages; install, verify and rollback scripts; two unit pairs.
2. **Fusion patch must ship with the engine.** `missed_opportunities` now records unsettled 1x replays as `NO_TRADE_ALT_UNRESOLVED` (attempt number in the `leverage` column), retries at most six times, reserves a quarter of the per-run simulation budget for abstentions and returns diagnostics. Without it the engine still works but reports `FUSION_ABSTENTION_REPLAY_PENDING` or `STALLED` as a visible finding. It does not alter the frozen Fusion protocol hash. Deploy it the way Fusion compatibility patches were deployed.
3. **Prerequisites.** Fusion engine and leverage engine installed and publishing; `~/jev-capacity/guard` and `jevlabs.slice`. The engine needs neither the execution library nor Central's pinned mechanics.
4. **Install.** `sh deploy/install-decision-evaluation.sh --dry-run`, then `sh deploy/install-decision-evaluation.sh` (installs a versioned release, runs the 26 self-tests through the guard, creates the database, activates nothing). Source checkout must contain `fusion-lab` and `leverage-lab` beside `decision-evaluation`.
5. **Activation.** `--activate transient` (no `daemon-reload`). `--activate persistent` is refused inside the Track A window (ends 2026-12-31T17:24:00Z) and without `--track-a-verified` after you have read the verification report.
6. **Timers (UTC).** `decision-evaluation-evaluate` light `*:13,43:40`; `decision-evaluation-learn` heavy `05/6:35:30`. Chosen to avoid every schedule listed in the install script header. Check them against `systemctl --user list-timers` first. Unit names are not `jev-*`.
7. **Resource estimate (measured in WSL, Python 3.10).** 1,500 decisions: first evaluate 3.0 s, steady evaluate 0.14 s, learn 11 s, peak RSS 48 MB, database 4.5 MB, published set 0.76 MB (141 files). Growth is roughly linear (about 7 ms of learn per decision); a year of two-asset history is about 35 s. Units cap CPU 20 percent, memory 256 MB, 180 s and 270 s.
8. **Isolation.** Sources are opened read-only; the sandbox allows writes only to the engine root and `~/jev-lab/research/runtime/decision-evaluation/`; no network; no sudo. Never touches Track A, Track B, the crontab or existing timers.
9. **Go server.** Rebuild with the routes (144 research routes, all GET). Optional `PEZ_RESEARCH_DECISION_EVALUATION_DIR`; default is the sibling `decision-evaluation` of the research runtime folder. `/api/research/decision-evaluation/...` falls under the existing read-only research route policy.
10. **Frontend.** `web/dist` is committed and rebuilt; one new nav group "Decision Evaluation" with four pages.
11. **Verify.** `sh deploy/verify-decision-evaluation.sh` (read-only; exit status is the number of failed checks). Expect failures for "no timer-triggered run" until the timers have fired once.
12. **Rollback.** `sh deploy/rollback-decision-evaluation.sh [--release NAME]` stops the engine only; records and snapshots are kept.
13. **First run.** The first evaluate registers every existing Fusion and Central decision (a handful in production at the time of writing). With no matured, evaluable decision the health state is INSUFFICIENT_EVIDENCE_HEALTHY or WATCH. DEGRADED on the first day means a real finding: read its diagnosis.
14. **What production should show.** The eight Fusion rejections (all `EDGE_DOES_NOT_COVER_COSTS`) appear as eight reviews. Each becomes EVALUATED once the leverage engine has registered the matching opportunity and settled its 1x original-direction scenario; until then it is AWAITING_EXECUTION_EVIDENCE with the reason spelled out. This engine cannot tell from source alone why Fusion produced zero completed replays: the Fusion patch will now say.
15. **Interventions file.** Optional `~/decision-evaluation/configuration/interventions.json` lets an operator record human changes so they are listed under their own provenance and never counted as autonomous learning.
16. **Research inbox.** `research-inbox/*.json` are advisory. Nothing consumes them yet.
17. **Retention.** Append-only database; at about 3 KB per decision it needs no pruning for years. Detail documents are limited to the latest 120.
18. **Known limitations.** See below.
19. **Release manifest.** `deploy/releases/intelligence-dashboard-v1.json` and `route-inventory.json` were regenerated.
20. **Do not.** Do not enable real trading, raise the 20x ceiling, edit the frozen protocol, or point the engine at a database it may write to.
21. **Acceptance.** `verify` passes apart from timer-history checks; published manifest fresh; `health.state` is not FAILED; Central and Fusion databases unchanged by this engine (it has no write path to them).

## Known limitations

- The Fusion `mistakes()` classifier still skips profitable trades and uses a fixed $2 opportunity threshold, and Fusion's historical screen still uses executed positions only. This engine does not change those semantics; its threshold replay over the whole eligible set is the unbiased screen.
- Alternatives exist only where the leverage engine registered the opportunity. Central-only and frozen or ablation portfolios share the opportunity by (asset, slot).
- Threshold replay values every changed decision at the predeclared 1x alternative and assumes downstream stages from the recorded decision; assumptions are counted and published.
- Root causes are associations, not proofs; UNEXPLAINED is allowed.
- No engine consumes the research inbox, so no autonomous correction has completed the lifecycle.

## JEV SELF-IMPROVEMENT READINESS ASSESSMENT

| Part of the architecture | Rating | Basis |
|---|---|---|
| Decision registry (every decision, no silent loss) | COMPLETE_AND_TESTED | 26 tests including a real production-shaped scenario; Linux rehearsal |
| Abstention evaluation with reused counterfactuals | COMPLETE_AND_TESTED | outcomes, hindsight kept separate, idempotency, late settlement |
| Accepted-trade evaluation (financial and quality dimensions) | COMPLETE_AND_TESTED | profit and loss independent of verdict |
| Coverage and failure detection | COMPLETE_AND_TESTED | zero-throughput, broken join, stale source, missing source |
| Fusion rejection replay visibility | COMPLETE_AND_TESTED | patch plus two regression tests; not yet observed in production |
| Threshold replay on the whole eligible set | IMPLEMENTED_AWAITING_EVIDENCE | works on synthetic data; needs real matured opportunities |
| Pattern memory (success and weakness) | IMPLEMENTED_AWAITING_EVIDENCE | needs five independent recurrences |
| Research-question generation | IMPLEMENTED_AWAITING_EVIDENCE | deterministic, deduplicated, bounded |
| Skill-versus-luck assessment | IMPLEMENTED_AWAITING_EVIDENCE | needs 100 independent opportunities and 16 prospective weeks |
| Proposal to promotion link | DISCONNECTED | proposals go to an inbox that no engine reads |
| Independent improvement verification | PARTIALLY_IMPLEMENTED | chains and provenance work; no autonomous correction has completed one |
| Fusion mistake memory for profitable trades | MISSING | left unchanged, documented |
| Demonstrated autonomous self-improvement | MISSING | no evidence yet; the dashboard says INSUFFICIENT_EVIDENCE |

JEV can now **identify** and **explain** its mistakes and non-mistakes across every decision, and it can **say honestly** that it has not yet shown it improves itself. It cannot yet be called self-improving: generating experiments and recording mistakes is not that, and the disconnected proposal step is the gap to close next.
