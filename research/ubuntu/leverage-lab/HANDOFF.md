# Deployment handoff for Codex

Nothing here has been deployed, pushed or activated. Ubuntu, Track A, Central, Fusion and every other engine are untouched. The 24 items below follow the requested order.

1. **Git revision.** Branch `feature/autonomous-leverage-exploration`, worktree `jev-leverage-exploration`, created from `feature/central-decision-fusion` at `f38e466`. The tip commit is in the final report (`git log -1`). Local only.
2. **Dependencies.** Central Decision Fusion (its database is the opportunity source) and the execution engine's shared simulation library (`~/execution-lab/current/simulation` and `exits`), plus Central's pinned `margin.py`, `execution.py`, `bridge.py`.
   Python >= 3.9 standard library only. No new package, provider or model.
3. **Reuse.** See ARCHITECTURE.md, "Reuse inventory". No financial simulator, no duplicate Fusion logic.
4. **Shared simulator compatibility.** Consumes `simulation.settlement.simulate`, `PositionSpec`, `MarketData`, `exits.policies.make` as shipped in the execution engine release. The engine fails closed (`simulation_available: false`, nothing settled) if the library or a pin is missing.
5. **Source databases (all read-only).** `~/fusion-lab/state/fusion.db`, `~/central-lab/state/ledger.db`, `~/paper-feed/state/feed.db`, `~/market-archive/state/events.db`. Missing sources are recorded in `leverage_source_health`; no opportunity is registered from a source that is absent.
6. **Snapshot contracts.** SNAPSHOT_CONTRACT.md. Publish folder `~/jev-lab/research/runtime/leverage-intelligence/`. The Go side reads it with `PEZ_RESEARCH_LEVERAGE_DIR` (default: the sibling `leverage-intelligence` of the research runtime folder).
7. **Paths.** `~/leverage-lab/{current,releases,previous,state,locks,logs,artifacts,reports,backups,configuration}`; database `state/leverage.db`. Nothing outside those two folders is written.
8. **Resource estimates** (measured on synthetic data under WSL Ubuntu 22.04, 32 CPUs; scale CPU by your quotas):

   | Quantity | Estimate |
   |---|---|
   | Scenarios per opportunity | about 363 (grid 220, notional 56, equal-risk 52, mixed 15, directional 20) |
   | Opportunities per day | about 12 (6 slots x BTC and ETH), more if Central-only decisions exist |
   | Scenario volume per day | about 4,400 |
   | Settlement speed | about 11-12 ms CPU per scenario, about 4-5 s per opportunity |
   | Settlement CPU per day | about 50-60 s; at `CPUQuota=20%` about 5 minutes of wall time, spread over 72 ticks |
   | Worst tick | 800 scenarios, bounded by 200 s; unit timeout 180 s (light) / 270 s (heavy) |
   | Peak memory | about 31 MB resident (limit 256 MB per tick) |
   | Database growth | about 0.45 MB per opportunity, so about 5 MB/day and about 160 MB/month; tens of MB of those are indexes |
   | Snapshot folder | about 0.9 MB for 30 files at 4 opportunities; the list files are capped (80 details, 24 replays, 300 rows), so it grows slowly and is replaced atomically |
   | Install self-tests | 84 tests, about 2-4 minutes under the guard at 50% CPU, `RuntimeMaxSec=540` |

   These are estimates, not Ubuntu measurements. Re-measure from `leverage_engine_runs` after the first day.
9. **Historical reconstruction.** On first start the observer registers Fusion decisions inside `reconstruct_window_ms` (14 days) as `HISTORICAL_RECONSTRUCTION`, plainly labelled and excluded from the 16-week prospective count. They give the learner something to start from; they never validate anything. Reconstruction is bounded (800 scenarios per run) so the backlog drains over a few ticks.
10. **Temporary shadow deployment.** `sh deploy/install-leverage-engine.sh` (install, self-test, no activation), then `--activate transient` for four `systemd-run --user` timers. Transient timers do not survive a reboot and need no `daemon-reload`.
11. **Schedules** (UTC; chosen not to coincide with the schedules you listed):

    | Timer | Calendar | Guard |
    |---|---|---|
    | `leverage-engine-observer` | `*-*-* 00/4:58:40` | light |
    | `leverage-engine-settlement` | `*-*-* *:09,29,49:50` | light |
    | `leverage-engine-learning` | `*-*-* 03/4:44:20` | heavy |
    | `leverage-engine-evaluator` | `*-*-* 01/4:44:20` | heavy |

    The observer runs after Fusion's last observer try of the slot. Please re-check these against the live `systemctl --user list-timers` before activating; the installer does not.
12. **Guard.** All four go through `~/jev-capacity/guard` (`light` or `heavy`) in `jevlabs.slice`. The installer refuses to activate without the guard and the slice. Learning and evaluator hold the shared heavy lock; observer and settlement never wait on it.
13. **Landlock.** `launch.sh` grants read-only access to the four source folders and the execution releases, read/write only to `state`, `locks`, `artifacts`, `reports` and the publish folder, no network syscalls. Rules are added only for paths that exist.
14. **Verification.** `sh deploy/verify-leverage-engine.sh` (read-only; exit status = failed checks). It checks timers, slice, guard, light/heavy modes, integrity check, immutability triggers, the 20x ceiling, double settlement, recorded results, one frozen champion, evaluator activity, snapshot consistency and portfolio reconciliation, and compares crontab, user units, other timers and the Track A window file with the install-time baseline.
    Before the first scheduled runs it will correctly report "no timer-triggered run recorded yet"; that is expected, not a fault.
15. **First-run behaviour.** The first observer tick registers opportunities and queues scenarios; settlement ticks drain the queue (outcomes exist only after each horizon, about 8 hours after entry); portfolios decide only after the learner has evidence, so the early decisions are `NO_TRADE`
    with the reason "insufficient evidence" - that is the intended behaviour, not a defect. The dashboard shows `INSUFFICIENT_EVIDENCE` until at least 10 opportunities are matched.
16. **Recovery.** Every task is bounded, checkpointed and idempotent; a killed run leaves the queue as it was. `flock` prevents overlap per mode. Corrupt or locked snapshots are never partially visible (atomic rename, manifest last). Source outages are incidents, not zeros.
    The database is WAL; `~/leverage-lab/backups` is reserved for a copy taken before any schema migration.
17. **Rollback.** `sh deploy/rollback-leverage-engine.sh [--release NAME]` stops the timers and units and optionally re-points `current`; it never touches `state/`, `reports/`, `artifacts/` or the publish folder.
18. **Track A.** The engine reads nothing from Track A and writes nothing near it. The installer reads (never writes) `jev-lab/verification/window.json` for its integrity baseline only.
    Window end: 2026-12-31T17:24:00.799Z. Before then: no `--activate persistent`, no `daemon-reload`.
19. **Persistent installation.** Refused inside the Track A window, and refused without `--track-a-verified` (the operator confirms the Track A verification completed and was not compromised; the date alone is not accepted).
    Persistent units live in `deploy/systemd/leverage-engine-*.{service,timer}` and are rendered with `%h` replaced at install time.
20. **Dashboard activation.** The consolidated release needs the Go binary built from this branch (24 new routes; 134 research routes in total, route inventory regenerated) and the rebuilt `web/dist`. Pending from earlier work and still required for the existing registry endpoints:
    `sh /home/rajan/jev-lab/jev/deploy/activate-analytical-registry.sh` (sudo). Restart `jev.service` only from 35 minutes after to 10 minutes before a 4-hour candle close. Until the engine publishes, the pages show "unavailable" with the reason.
21. **Release manifest.** Regenerate with `python scripts/make_release_manifest.py` after merging; the route inventory in `deploy/releases/route-inventory.json` is already current for this branch.
22. **Future Fusion integration.** None is enabled. A later, separately approved step could let Fusion consult `lev-adaptive-champion` as an advisory input. It would need its own shadow period, its own evaluation against the frozen Fusion, and the 20x ceiling would still be enforced by Fusion. Nothing in this engine changes Fusion's behaviour.
23. **Known baseline failures.** Go: the pre-existing Windows-only `TestProfile*` websocket tests. No others in the touched packages.
24. **What is not proven.** There is no prospective evidence yet. Every figure in the dashboard before the first matched evaluations is descriptive or a fixture; the first meaningful comparisons need at least 100 matched opportunities (about 8 days) and the validated-improvement bar needs 16 weeks.
