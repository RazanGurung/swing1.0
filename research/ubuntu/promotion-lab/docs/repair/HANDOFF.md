# Handoff to Codex: architectural repair (Phases 1-3)

Nothing here is deployed, merged or pushed beyond `2915913`. All development was local; Ubuntu was not contacted this cycle.

## 1. Branch and commits
Branch `feature/autonomous-closed-loop-evolution` (worktree `jev-closed-loop-evolution`). Pushed through `2915913`. Local only, in order: `60e49e0` (retrospective status), `bdffc16` (DE status/resolutions/reach), `c37f985` (lifecycle contract), `b673159` (DE discovery/process), accountability measurements, `de30bf4` (stateful replay), `ad8e859` (experiment contract), then the docs commit (run `git log --oneline 2915913..HEAD` for exact hashes).

## 2. Affected components
decision-evaluation (`lineage`, `questions`, `reach`, `discovery`, `process`, `engine`, `database`); promotion-lab (`evolution/contract`, `accountability`, `experiment`, `db`); replay-lab (`runner`, `stateful`). Not touched: fusion-lab, rehabilitation-lab, weighting, risk, execution, regime, economics, Track A, dashboards.

## 3. Migrations (all additive, append-only tables, triggers included)
DE m003 `question_resolutions`; DE m004 `discovery_runs`, `discoveries`, `discovery_sightings`; promotion-lab m004 `ev_experiment_requests`, `ev_experiment_results`. Local rehearsal on copies: a v2 DE database upgraded to v4 with all pre-existing tables unchanged, the upgrade is idempotent, the pre-upgrade backup still opens at v2, and UPDATE/DELETE on the new tables are blocked. Promotion-lab v3 -> v4 likewise.

## 4. Ubuntu compatibility assumptions (unverified)
Python 3 with sqlite3 only (no new dependencies); the deployed Fusion has the pre-decision risk/execution integration (not read this cycle); DE and promotion-lab databases are at the versions in section 3 before upgrade; `fusion_proposal_events` has the shape the fixtures use.

## 5-8. Preflight, backup, dry run, isolated tests
- Preflight (read-only): record `schema_migrations` of both databases; hash the Track A files; confirm no pending journals; confirm the date gate in section 18.
- Backup: copy each database (with `-wal`) before migrating; keep the copies until the post-check passes.
- Dry run: run migrations against the copies only.
- Isolated tests, from each lab directory, with `PYTHONDONTWRITEBYTECODE=1`: decision-evaluation `python -B test.py` (95 pass, ~60 s); promotion-lab `python -B -m unittest discover -s tests` (185 pass, ~60 s); replay-lab same discover (133 pass, ~25 s); fusion-lab (143 pass, ~16 s; regression only).

## 9-11. Contracts, checkpoints, duplicates
Contracts: `contract.MAP` (must cover every stored state), the experiment request fields in `experiment.FIELDS`, the failure-memory fields. Checkpoints: replay `CHUNK_FINISHED` events allow resume. Duplicates: experiment identity is a digest of the question; discovery skips an unchanged population; status reconciliation is idempotent (tested by repeated ingestion).

## 12. Resource estimates
Local test timings above. The discovery scan is the heaviest step (about 30 s for the synthetic population, 200 permutations); real-population cost is unmeasured. Chunked replay adds one state snapshot per chunk.

## 13-16. Recovery, sequence, scheduler, rollback
Recovery: an interrupted experiment is recovered from its registered request; an interrupted replay resumes from the last `CHUNK_FINISHED`. Suggested sequence: preflight, backup, migrate copies, run suites, review results, only then decide on the real databases. No scheduler change is required or made; DE `learn()` gains steps (discovery, an extra lineage sync, untemplated questions) that run inside the existing call. Rollback: restore the backed-up databases and the previous source; the new tables are additive, so the old code ignores them.

## 17. Evidence integrity
Check that the holdout boundaries and the frozen protocol constants are byte-unchanged (`git diff 2915913 -- promotionlab/protocol*`), that stored experiment responses all have `promotion_eligible=0` equivalent, and that no human-origin item is counted as independent.

## 18-19. Track A and live policy
Track A is untouched and protected through 2026-12-31T17:24:00.799Z; that date does not authorise activation. No live trading policy, parameter, leverage ceiling or paper policy needs to change for any of this.

## 20. Hands-off campaign
Give JEV recorded decisions and historical evidence it has not been discussed against; run DE `learn()` on a copy; record, without prompting, what it discovers, which explanations it registers, which experiments it requests, what fails and what follows. Score the five independence measurements from `AUTONOMY_VERIFICATION.md`. The experiment executor to replay-lab is not built, so real historical runs need that connection first.

## Status summary
Code completed: yes (see `LIMITATIONS.md` for what is missing). Local tests passed: yes. Historical fixtures tested: synthetic only. Actual historical evidence tested: no. Ubuntu deployment: none. Production integration: none. Scientifically established improvement: none.


## Addendum: second pass (duplicate evidence, executor, autonomy)

- New migration m005 `ev_evidence_quarantine` (append-only). Back up the promotion-lab database before applying; rollback is restoring the backup (the table is additive).
- New modules: `evolution/evidence.py`, `executor.py`, `autonomy.py`, `rehab.py`, `memberarchive.py`; replay-lab `variants.py`; `members.py` records candidate sets; DE `questions.py` adds `discovery` to question bodies.
- Autonomy is OFF until a human sets meta `autonomy_enabled`=1 (`autonomy.set_enabled`, recorded as a MANUAL_CONFIGURATION intervention). It only reads DE's published `questions.json`, the rehab DB read-only and the replay archive for windows before `discovery_start`. It writes only to promotion-lab's own database and its isolated work directory.
- Config paths added: `replay_code`, `experiments_dir`, `questions_json`, `rehabilitation_db`. Verify them against Ubuntu before enabling.
- Budgets: 2 requests per tick, 2 attempts, 8 requests per question, 4 generations; executor max 168 slots (request-sized up to 504 for autonomy windows), 240s wall clock between chunks.
- No live trading policy change is required. Track A is untouched.
