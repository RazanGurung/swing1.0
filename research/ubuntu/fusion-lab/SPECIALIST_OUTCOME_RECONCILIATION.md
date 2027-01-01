# Specialist outcome reconciliation (Phases 2, 3, 4)

Branch `feature/jev-autonomous-central-brain`, commit `2db3b86`. Local only. Additive migration `m007`. Read-only on Central.

## Problem

Fusion records six specialist forecasts per decision (`fusion_decision_inputs`: price, activity, combined, structure, levels, volume_reference). When Fusion abstains or a trade is rejected there is no position, so nothing scored those forecasts, and a specialist Fusion ignores received no feedback. Audit snapshot (tests only, never production logic): 52 decisions, 0 trades, 34 reflectable rejections, 0 specialist records, 204 recoverable (34 × 6).

## The shared read-only resolver (`central_view.resolve_directional`)

Returns `RESOLVED`, `PENDING` (retry later) or `INCOMPATIBLE` (will never match), with the reason. Central's ledger `decisions(c, i, at, body, y, scored)` is keyed by asset and slot; `y` is written together with `scored` only when Central's two evaluators **agree** on the binary outcome and the slot is at least four slots old. A match requires:

* same asset and slot;
* Fusion's `target_ms` equals `(slot + 2) × 14 400 000` (horizon / target candle);
* Central's decision time lies inside the slot's own decision interval;
* a binary `y`;
* `scored ≤ now` (the outcome must have existed when the lesson is drawn: no hindsight).

An unscored row is `PENDING` (`NOT_MATURE`, `NOT_YET_SCORED` or `NO_CENTRAL_RECORD`), never "flat". A ledger that cannot be opened is `PENDING`, not an error. Anything ambiguous is refused with a reason, never coerced. Evidence types stay separate: this is a *directional* outcome; it says nothing about any trade's profit.

## Accountability (`brain_reflection.accountability`)

Per specialist (name only: Fusion does not record specialist model version in its decision inputs, so history cannot be partitioned finer; reported under `not_measured`): hit rate, Brier score, calibration bins, by asset, by regime, and by relation to Fusion's action: `FOLLOWED`, `OVERRULED`, `ABSTAINED_BY_FUSION`. Counted once per `(asset, slot)` in the primary portfolio; the frozen and ablation portfolios decide the same opportunities and are never counted as replication. Below `min_n` it is `INSUFFICIENT`, never ranked. `LEDGER` outcomes are strong; `POSITION_PATH` is weaker, labelled, excluded unless requested.

## Automatic reconciliation (`brain_reflection.reconcile`, called from `brain_learning.run`)

Table `brain_learning_progress` (append-only, `IMMUTABLE_V7`). Three independent responsibilities per decision: `REFLECTION`, `SPECIALIST_OUTCOMES`, `OUTCOME_CONSISTENCY`. States: `COMPLETE`, `PENDING_EVIDENCE`, `INCOMPATIBLE`, `NOT_APPLICABLE`. A decision can be reflected but still awaiting specialist outcomes; one responsibility finishing never marks another done.

* **Bounded**: `limit` decisions per call; never-tried first, oldest first, then due retries.
* **Idempotent**: finished decisions are skipped by the query and the database refuses duplicates; re-running changes nothing.
* **Resumable**: state lives in the table, not in memory. A crash loses nothing.
* **Backoff**: a `PENDING_EVIDENCE` row records `next_retry_ms` (1 h, doubling to 24 h). `INCOMPATIBLE` is never retried.
* **Consistency** (`check_consistency`): a cursor in `fusion_meta` (`brain_consistency_cursor`) re-checks recorded outcomes against Central in small batches and records disagreement as evidence, not as a silent overwrite.
* **Backlog** (`backlog()`): counts by responsibility and state, oldest pending age, next retry; exposed through the published `brain.json`.

Entry point: the existing analysis task (`analysis.py`) calls `brain_learning.run(..., resolver=lambda d: cv.resolve_directional(ledger, d, now))` when `brain_learning_enabled` is set. No scheduler, daemon or timer was added.

## Verified (`tests/test_brain_reconciliation.py`, 14 tests; synthetic)

The scheduled entry produces 204 assessments for 34 distinct opportunities and later repairs the remaining ones as Central scores them; ambiguous, wrong-horizon, wrong-interval and not-yet-scored rows are refused with reasons; a completed responsibility is not redone; the migration is additive, idempotent and append-only.

## Limits

Directional engines only. The regime, weighting, risk and execution engines are non-directional and get no directional score. Central must have scored the slot: when its evaluators disagree the opportunity stays `PENDING` indefinitely (it is reported, not dropped). All evidence is synthetic; none has been run against the real Ubuntu databases.

## Verify / rollback

`python -B -m unittest discover -s tests -p "test_brain_reconciliation.py"`. Run `m007` on a **copy** of the production database first. It only adds `brain_learning_progress`; rollback is to stop setting `brain_learning_enabled` (the table is inert) or restore the copy.
