# Isolated verification results

All runs used synthetic fixtures and temporary databases. Ubuntu was not contacted. Linux runs were in an isolated WSL (Ubuntu 22.04, Python 3.10.12) on an archive of the committed tree, with `-W error::ResourceWarning`.

| Suite | Result |
|---|---|
| deploy (migration, preservation, rehearsal matrix, workspaces, launchers, apply preservation) | 53 passed on Linux before the apply tests were added; 58 on Windows now (17 POSIX tests skip), including 5 new apply/recover preservation tests. A Linux re-run of the 5 is still needed. |
| decision-evaluation | 104 passed |
| leverage-lab | 99 passed |
| promotion-lab | 357 passed |
| fusion-lab | 430 passed; plus 5 benchmark-isolation tests passed separately |
| rehabilitation, regime, replay, economics, execution, weighting (earlier run at this base) | 152, 90, 142, 33, 66, 105 passed |
| risk-lab | 88 run; one write-scope test fails only when Python writes `__pycache__`, and passes with `PYTHONDONTWRITEBYTECODE=1`. Production launchers run Python with `-IBS`. |
| Frontend, Research Lab | 36 files, 496 tests passed after the naming commit |
| Frontend, whole suite | 240 files, 2528 passed, 1 skipped, after the naming commit |
| Go, research packages | passed |
| Go, `websocket`, `domprofile`, `preferences`, `services` | fail on Windows with directory fsync/rename "Access is denied"; no Go code differs from `main`. Not run on Linux (Go not installed in WSL). |

The 20 migration rehearsals cover six databases (Fusion 3→8, Promotion 1→8, Rehabilitation 1→4, Decision Evaluation 2→4, correction sandbox 6→8, Leverage 1→2). The five receipts once rejected (fusion, decision-evaluation, promotion, promotion-sandbox, leverage) are accepted: the old rule counted raw rows and saw migration metadata growth as data change; the verifier now checks row digests and the exact expected migration ids.

Ubuntu isolated runs (read-only source, temporary workspaces, deleted afterwards): UBUNTU_ISOLATED_VERIFICATION.md.
