# Ubuntu audit findings (January 2, 2027): status and read-only verification

Counts in Codex's audit are regression references, not constants in code. Status uses: COMPLETE_AND_TESTED, IMPLEMENTED_AWAITING_PRODUCTION_VERIFICATION, NOT_IMPLEMENTED.

| # | Finding | Status | What exists | What Codex verifies read-only on Ubuntu |
|---|---|---|---|---|
| 1 | BTC/ETH mark-price gaps over 30s | NOT_IMPLEMENTED | Gaps are already reported by existing data-quality publications; no change made. | Count gaps over 30s per asset for the window from the mark-price table, and whether the supplemental recovery timers ran in them. The cause (collector outage vs source gap) cannot be seen from source. |
| 2 | Settlement quality: operational vs evidence completeness | IMPLEMENTED_AWAITING_PRODUCTION_VERIFICATION | `leverage-lab/publish.py settlement_quality` (3 tests) publishes operationally settled, evidence-complete, `PATH_COVERAGE_GAP` count and shares. Not yet drawn on a dashboard page. | Read the published summary and compare its counts with the leverage database. |
| 3 | Empty leverage learning examples | NOT_IMPLEMENTED | Table `leverage_learning_examples` and builders exist; the cause of empty sets was not reproducible from source. | Count examples vs opportunities, and whether `build_examples` ran in the scheduled mode. |
| 4 | Decision Evaluation backlog | COMPLETE_AND_TESTED | Dependency-aware retry with bounded exponential backoff (free attempts 2, base 15 min, cap 6 h); the 48h give-up always overrides; `blocker_of()`; an `EVIDENCE_LIKELY_PERMANENTLY_UNAVAILABLE` WATCH finding. 6 tests. | Confirm `deferred_by_backoff` and the blocker classes in a read-only run against a copy. |
| 5 | Central order "never closed" misclassified | COMPLETE_AND_TESTED | A never-entered order is `NOT_FILLED`. Earlier `UNRESOLVED_AFTER_48H` reviews are reclassified append-only and idempotently. 3 tests. | Count reviews with that reason before and after reclassification on a copy. |
| 6 | Entry & Exit unresolved simulations | NOT_IMPLEMENTED | Existing `UNRESOLVED` status and incident records already separate them; no change made. | Split unresolved rows into "horizon not yet reached" and "market path missing" from the `simulations` table. |
| 7 | Experiment awaiting review since 2026-12-24 | NOT_IMPLEMENTED | `hypothesis-lab/worker.py` has an explicit `needs_review` gate and raises "Ambiguous review issue. Original preserved." for anything but two whitelisted reasons. It is probably an intentional human-review gate. | Read the experiment's review reason and attempt count. |
| 8 | `REQUIRES_NEW_CAPABILITY` not retried | COMPLETE_AND_TESTED (suppression) | An unsupported replication closes as `MISSING_CAPABILITY` and stays closed (3 tests). Reopening when a dependency changes is not implemented. | Confirm no retries occur for those rows. |
| 9 | Dashboard distinctions (processing, evidence, usable learning, pending, exhausted, unrecoverable) | NOT_IMPLEMENTED in the UI | The data exists in Decision Evaluation coverage and the settlement-quality summary. | — |

Why 1, 3, 6 and 7 were left: each needs production evidence to find the cause, and the no-contact rule forbids reading Ubuntu. Changing trading-adjacent engines without the cause would be a guess. They need Codex's consent and evidence before code.
