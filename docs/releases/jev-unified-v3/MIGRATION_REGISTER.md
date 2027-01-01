# Migration register

Source-read only. No migration was executed, rehearsed or compiled. Production versions are Codex's observations, not verified here. Every migration below is additive (new tables, a few indexes and triggers; no `ALTER TABLE`, no `DROP`, no data transformation, no backfill). Version tracking: `schema_migrations(version, applied_ms)` for Fusion, Decision Evaluation, Leverage, Promotion (`at_ms`), Regime and Replay; `PRAGMA user_version` for Rehabilitation, Weighting, Risk and Execution. Migrations run in one `executescript("BEGIN; ... COMMIT;")` per version (Fusion, Decision Evaluation, Leverage, Promotion) or `BEGIN IMMEDIATE; ... PRAGMA user_version=N; COMMIT;` (Rehabilitation); a failure inside a script leaves that version unapplied, and an already-applied version is skipped (idempotent by the applied-set). Tables marked "append-only" receive `_no_update`/`_no_delete` triggers in the same transaction.

| DB | Mig | Source | Tables introduced | Indexes / triggers | Existing rows affected |
|---|---|---|---|---|---|
| Fusion (3 to 8) | m004 | fusion-lab/database.py | brain_models, brain_deliberations, brain_inference_events, brain_assessments, brain_syntheses | 1 index; append-only | none |
| | m005 | same | brain_reflections, brain_specialist_outcomes, brain_skills, brain_skill_versions, brain_skill_events, brain_skill_applications | 1 index; append-only | none |
| | m006 | same | brain_skill_proposals, brain_questions | append-only | none |
| | m007 | same | brain_learning_progress | 1 index; append-only | none |
| | m008 | same | brain_failure_investigations | append-only | none |
| Decision Evaluation (2 to 4) | m003 | decision-evaluation/database.py | question_resolutions | append-only | none |
| | m004 | same | discovery_runs, discoveries, discovery_sightings | append-only | none |
| Rehabilitation (1 to 4) | m002 | rehabilitation-lab/database.py | memory_context, failure_analyses, experiment_registry, followup_links, research_pauses | 1 index; append-only triggers (generated per table) | none |
| | m003 | same | feedback_intake, feedback_consumption | append-only triggers (generated per table) | none |
| | m004 | same | feedback_events | append-only triggers | none |
| Promotion, production (1 to 8) | m002 | promotion-lab/promotionlab/db.py | ev_groups, ev_lineage, ev_events, ev_resolutions, ev_proposals, ev_memory, ev_method_events, ev_commitments, ev_block_scores, ev_exposure, ev_provenance | 2 indexes | none |
| | m003 | same | ev_studies, ev_study_findings | triggers via TRIGGERED map | none |
| | m004 | same | ev_experiment_requests, ev_experiment_results | same | none |
| | m005 | same | ev_evidence_quarantine | same | none |
| | m006 | same | ev_integrity_findings, ev_integrity_events, ev_integrity_census, ev_integrity_supersessions, ev_study_population | same | none |
| | m007 | same | ev_sync_runs, ev_sync_failures, ev_sync_conflicts, ev_question_events, ev_question_links, ev_knowledge, ev_behavior_screens | same | none |
| | m008 | same | ev_reconsiderations | same | none |
| Promotion, sandbox (6 to 8) | m007, m008 | same | as above | same | none |
| Leverage (1 to 2) | m002 | leverage-lab/database.py | leverage_learning_supplements | 1 index; append-only | none |

Application count: Fusion 5 + Decision Evaluation 2 + Rehabilitation 3 + Promotion production 7 + Promotion sandbox 2 + Leverage 1 = **20 applications over six distinct database files**, matching the earlier audit. Sandbox Decision Evaluation (4), Weighting (2), Risk (1), Execution (1), Regime (1), Replay (1) and Economics need nothing, assuming Codex's versions. Economics has no entry in the registry because its migration mechanism was not established by reading; the coordinator refuses it rather than guessing.

All other columns (dependencies, locking, transaction boundary, rollback, failure) follow the same rule set: a migration depends only on its predecessors; the lock is SQLite's write lock (`BEGIN`/`BEGIN IMMEDIATE`) so a concurrent writer can delay or fail it; the owning engine's timers and any reader holding a long transaction must be stopped or quiesced first; a failure leaves the version unapplied and is reported, never retried blindly; operator intervention is required whenever the database is not at the expected version, is shared, is unreadable or reports a gap in applied versions.

## Schema mutation outside the migration registries (separate list)
- Engine start applies migrations automatically: Fusion `engine.py:46`, Decision Evaluation `engine.py:43`, Leverage `engine.py:42`, Regime `engine.py:51`, Promotion `controller.py:48` and `cli.py:93`, Replay `cli.py:26`, Rehabilitation `open_engine_db` (migrates on open and refuses a NEWER schema), Risk/Execution/Weighting (`database.py` open). **Starting or importing an upgraded engine is therefore itself a migration.** This is why `deploy/migration_orchestrator.py` exists and why engines must not be started first.
- `fusion-lab/evaluator.py:16-18` creates `ev_reports` and `ev_runs` `IF NOT EXISTS` in the evaluator database, outside any registry; its owner's version is not tracked. REQUIRES_UBUNTU_VERIFICATION.
- `regime-lab/sources.py:90` creates `candle_observations IF NOT EXISTS`.
- `hypothesis-lab/history.py`, `knowledge-lab/history.py`, `jev-lab/history/history.py`, `trackb-ml/ml/worker.py`, `trackb-structure/worker.py` create their own tables on first use (original research databases; unchanged by this release).
- `fusion-lab/analysis.py:71` creates a `books` table in a private scratch database, not a production file.

## RC2 final compatibility addendum
Installed launchers and locks (Ubuntu observations supplied by Codex) and the authorisation contract are defined in rc2/MIGRATION_SAFETY.md and rc2/DATABASE_WRITER_MATRIX.md. The plan is unchanged: Fusion 3 to 8 (5), Decision Evaluation 2 to 4 (2), Rehabilitation 1 to 4 (3), Production Promotion 1 to 8 (7), Correction sandbox Promotion 6 to 8 (2), Leverage 1 to 2 (1): 20 applications over 6 databases. Fusion's `evaluator.db` is protected and backup-required; Economics is inventory-only at schema version 1.

| Component | Installed launcher (relative to the service home) | Lock |
|---|---|---|
| Fusion | `fusion-lab/current/launch.sh` | `fusion-lab/locks/launch.lock` |
| Decision Evaluation | `decision-evaluation/current/launch.sh` | `decision-evaluation/locks/launch.lock` |
| Rehabilitation | `rehabilitation-lab/current/launch.sh` | `rehabilitation-lab/locks/launch.lock` |
| Promotion | `promotion-lab/current/launch.sh` | `promotion-lab/locks/launch.lock` |
| Leverage | `leverage-lab/current/launch.sh` | `leverage-lab/locks/launch.lock` |
| Correction sandbox | `correction-shadow-f43e4ce/run` | `correction-shadow-f43e4ce/own.lock` |
