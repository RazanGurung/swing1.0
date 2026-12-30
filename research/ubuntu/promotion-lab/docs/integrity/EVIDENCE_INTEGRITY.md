# Evidence integrity: JEV questioning its own evidence

Branch `feature/autonomous-closed-loop-evolution`. Local only; nothing is deployed, merged or pushed by this document.
Everything here is **PAPER / RESEARCH ONLY**. No source code, validation rule, security control, promotion permission or live policy is ever changed by the mechanism.

## 1. What was built, and where (no new engine, lab, scheduler or database)

| Part | Where | Entry point that exercises it |
|---|---|---|
| Shared identity contract | `promotion-lab/promotionlab/evolution/identity.py` | imported by the audit |
| Duplicate-safe ingestion and learner | `evolution/evidence.py` (previous cycle), used by `adaptive.py`, `studies.py` | `promotionlab tick` |
| Semantic revisions, retry accounting | `decision-evaluation/evaluate.py` (`is_repeat`, `base_revision`) | DE `engine.py --mode evaluate` |
| Usable-evidence eligibility, recovery | `leverage-lab/learn.py`, `portfolios.py` (`reconsider`, `learning_events`, `census`), `database.py` m002 | leverage engine's scheduled run |
| Shared-population detection | `evolution/studies.py` (`ev_study_population`), `evolution/integrity.py` (`census_studies`) | `promotionlab tick` |
| Autonomous detect, investigate, correct, verify, remember | `evolution/integrity.py`, run from `Controller._integrity` at the start of every `tick` | `promotionlab tick` |
| Promotion gate | `gate.py` (mandatory `integrity` requirement) fed by `integrity.gate` | `evaluate_promotions` inside `tick` |
| Reporting | DE `publish.py` (`evaluation_records`), leverage `publish.py` (`opportunities.evidence`), promotion `publish.py` (`integrity.json`), Go `promotionSections`, Research Lab page *Independent improvement verification* | published snapshots |
| Read-only reconciliation | `promotionlab integrity` (dry run by default) | CLI |

Migrations (all additive, append-only, triggers included): promotion-lab **m006** (`ev_integrity_findings`, `ev_integrity_events`, `ev_integrity_census`, `ev_integrity_supersessions`, `ev_study_population`); leverage-lab **m002** (`leverage_learning_supplements`). Decision Evaluation needs no migration.

## 2. The identity contract (`identity.py`)

| Identity | Meaning | Rule |
|---|---|---|
| opportunity | the market event: instrument, venue, slot, horizon, target, resolution, execution assumption | everything measured about it shares one price path |
| observation | one measured or simulated outcome of an opportunity from one source | the same source reporting the same kind twice is one observation |
| experiment | a policy / portfolio / challenger / model / scenario on an opportunity | several per opportunity are legitimate and *matched*, not duplicates |
| revision | a change in what a record **says** | attempt time, revision number, key order and serialisation are never a revision |
| lineage | source, parent, evidence class, versions, assumptions, availability time, digest | digest covers the semantic parts only |
| independence | a **declared** property of a population | never inferred from a unique row id |

Each engine keeps its own primary keys (the audit of them is in `REUSE_AND_COMPATIBILITY_MATRIX.md`); the contract defines how they map onto the six identities so counts can be compared. A field a component cannot supply is `None` and is part of the identity as such, never invented.

## 3. Independence and eligibility definitions

* **Raw records**: all recorded rows. **Unique observations**: deduplicated observation identities. **Unique opportunities**: underlying market events. **Independent evidence** = unique opportunities at most, and **never** larger because a record was repeated, re-exported, re-evaluated or seen through a second study of the same events.
* **Effective sample size**: reported only when a dependence structure is supplied (`overlap_clusters` for overlapping holding periods, study clusters); otherwise `None`. An unknown is never shown as the unadjusted count and never as zero.
* **Leverage example states**: registered, settlement pending, empty (finalised with nothing usable), partial, usable, recovered (empty or short, later completed from a result settled afterwards). Only `CONFIRMED_SIMULATION` and `POSITION_SPECIFIC_ESTIMATE` outcomes are usable (unchanged protocol). An unresolved scenario never implies profitability.
* **Recovered evidence** is available from its **settlement time**, never from the horizon, so no decision can learn from it before it existed; one row per scenario; a cell the example already holds is never added twice, so an outcome reaching us through the original and a depth-based settlement path counts once.
* Historical, reconstructed, synthetic and prospective evidence are kept separate (`identity.keeps_classes_separate`, the gate's `PROSPECTIVE_EVIDENCE_IS_PROSPECTIVE`).

## 4. Root causes of the six audited findings

Established from the code and reproduced on synthetic data. **None was verified against Ubuntu's data by me** (Codex's counts were used only as the specification); Codex should confirm on the real databases with the dry-run command.

| Finding | Root cause | Repair | Status |
|---|---|---|---|
| A adaptive learner 52 -> 104 | the learner consumed blocks without an identity check; only ingestion paths were guarded | `evidence.clean` applied inside `adaptive.run` and `CampaignV1`; conflicting versions all quarantined with a reason | COMPLETE_AND_TESTED (100x repeat, shuffle, restart: identical training digests, parameters, method selection, scores) |
| B 432 revisions / 196 contents / 185 decisions | `evaluate.run` re-queues every `PARTIALLY_EVALUATED` decision on each run (its status is not in the exclusion list) and `_write` appended a revision unconditionally. `patterns.mark_recurring` overlays a `RECURRING_WEAKNESS` revision; the next retry then writes a base revision again, so the two **take turns** (this is the 95-revision decision) | `_write` compares the fresh evaluation with the **base** revision (the latest non-overlay one) and writes nothing if the semantic content, links included, is equal; the attempt is still counted in `review_status.attempts`; the overlay stays the effective revision | COMPLETE_AND_TESTED: 100 identical attempts -> 1 revision (without the fix: 100), 30 retries after an overlay write nothing, a genuine change still creates a revision and old rows are untouched |
| C 46 examples / 24 empty / 22 usable, published `ready` 46 | `build_examples` finalises an example when the queue drains whatever it settled to; `Learner.add` incremented the example counter for empty cells; `publish` counted all rows; `analysis.replay` fed `historical_min_opportunities` with empty ones | learner skips empty examples and counts distinct usable opportunities; `ready` is the usable count; a full census is published; m002 appends recovered outcomes; replay and evaluator ignore empty examples | COMPLETE_AND_TESTED on a synthetic 46/22/24 population; five recoveries -> 27, repeated runs stay 27. Learned cell statistics were never affected (an empty example adds nothing); claims made from the count were |
| D V1 and V2 share 3,472 opportunities | `studies.independence` only recognised an identical digest; nothing stopped two studies being counted | exact keys stored per study; `FULL`/`PARTIAL` overlap detected, union reported as the independent population, matched comparison still available (`identity.pair_matches`), gate `STUDIES_INDEPENDENT` refuses overlapping or key-less studies as replications | COMPLETE_AND_TESTED (synthetic 50-opportunity pair: raw 100, unique 50, independent studies claimable 0). A study registered before this change gets its keys on its next registration call |
| E raw counts hide actual evidence | no component declared how many records per opportunity are legitimate | a component declares `multiplicity`; only `raw > unique x multiplicity` is a violation | PARTIALLY_IMPLEMENTED: the mechanism and three providers exist; **Fusion, Dynamic Weighting, Risk, Entry & Exit and Trade Economics providers are NOT_IMPLEMENTED** (`register_provider` is the extension point). The multiple policies, portfolios and leverage scenarios per opportunity are intentional and are not flagged |
| F discovered manually | nothing questioned the evidence | the scheduled audit | see section 5 |

## 5. The autonomous loop (`integrity.py`)

`promotionlab tick` -> `Controller._integrity` (before anything is promoted) -> census of every registered provider (read-only; a missing source is *unavailable*, not zero) -> deterministic invariants -> findings.

Invariants implemented: redundant revisions; empty examples reported as usable; recovered evidence earlier than its settlement; overlapping studies; conflicting versions in the learner's quarantine; confirmation experiments evaluated inside the population that chose the hypothesis; raw records beyond a declared multiplicity.

Not implemented as automatic detectors (honest list): anomaly discovery on raw-versus-unique growth *rates*, "confidence rising without independent evidence", "significance jumps without new evidence", "disappearing evidence", "improvement claims relying on excluded evidence" (the gate covers claims it is *given*; nothing scans existing claims). They are NOT_IMPLEMENTED.

Each finding is one record: detection time, component, population, evidence identities, expected, observed, severity, estimated statistical impact (standard-error understatement if the raw count were used as evidence), competing explanations each with the test that supports or refutes it, affected areas, whether it is material, and the verification required.

Lifecycle (append-only events): `DETECTED -> INVESTIGATED -> CORRECTED | GATE_BLOCKED -> VERIFIED -> CLOSED`, or `REOPENED`, or `ESCALATED`.

* Correction ladder, safest first: (1) append a corrected interpretation as a superseding row that names the original, (2) block the affected evidence from promotion. Both are append-only; neither edits evidence, code, rules or permissions.
* **Verification** needs a *later* run: the corrected figures must be reproduced and the violation must not have grown.
* A violation that grows after a correction means it did not work: remembered as `FAILED` in `ev_memory`, the same action is never retried for that finding, the next action is tried, and when none is left (or three attempts are spent) the finding is `ESCALATED` for a person; nothing more is attempted automatically.
* A finding is identified by (component, kind, subject): a problem that returns **reopens the same finding**.
* Memory: actions that were verified for an earlier finding of the same kind are tried first for a related finding of another component (tested with a second independently registered provider).

Gate: a *material* finding (touches training populations, learned parameters, forecast selection, statistical confidence, candidate rejection or promotion, paper decisions or improvement claims) blocks promotion until verified; a reporting-only finding does not. The gate is a mandatory argument: an absent or unassessable integrity state is a failed requirement. Existing candidates keep their original result; the gate refuses while a finding is open and records every evaluation as a check (`pm_checks`), which is the superseding assessment; nothing is rewritten. The 100 matched / 16 prospective-week requirements, the 20x ceiling and the frozen protocol are unchanged.

## 6. Safety boundaries

* Reads other engines only through read-only handles (`open_db(readonly=True)` including its stale-journal snapshot fallback). Writes only this lab's append-only tables. A dry run (`promotionlab integrity`) builds no controller, opens the controller database read-only (or an empty in-memory schema) and is verified byte-identical before and after.
* `integrity_enabled`=0 in the controller meta is the kill switch. A failure of the audit is an incident and never stops the tick.
* The sealed holdout (slot 123894) is never read: the audit reads counts and registered keys, and study ingestion still refuses holdout rows.
* No promotion, rollback, policy, mode or Track A interface is touched. Active-policy rollback still uses the existing authorised protocol.

## 7. Resource measurements (this machine, synthetic worst case: 200,000 revisions over 20,000 decisions, 20,000 leverage opportunities)

| Measure | Result |
|---|---|
| audit wall / CPU time | 3.5 s (grouped scan in SQLite; the first, row-by-row Python version measured 22 s under a memory profiler and was replaced) |
| peak Python memory | 6.8 MiB |
| scheduled tick, nothing new | about 1.4 s; **zero** additional rows or bytes (snapshots are appended only when a census changes) |
| promotion migration v5 -> v6 | 0.005 s on an empty copy; idempotent |
| today's production size (432 revisions, 52 opportunities) | milliseconds |
Limits: oscillation sequence checks are capped at 2,000 decisions per run; the leverage census loads the examples' cell JSON (fine at today's scale; revisit if it grows to the hundreds of thousands).

## 8. Reconciliation command for Codex (read-only)

```
python -m promotionlab --root <promotion-lab> --home <home> integrity            # dry run: census + findings + proposed correction, writes nothing
python -m promotionlab --root <promotion-lab> --home <home> integrity --apply    # records the census and advances investigations in the controller database only
```
Default paths read: `decision-evaluation/state/evaluation.db`, `leverage-lab/state/leverage.db`, `jev-lab/research/runtime/leverage-intelligence/summary.json` (what the engine publishes, compared with what the database holds). Verify them against Ubuntu before relying on the output. Output is JSON with `dry_run: true` and `writes: "none"`.

## 9. Deployment and rollback (for Codex; none performed)

1. Back up `promotion.db`, the leverage database and the DE database (the DE and the promotion changes are additive; leverage m002 is additive).
2. Run the dry run above on the live copies and compare with Codex's audit (432 / 196 / 185; 46 / 22 / 24; 3,472 / 6,944).
3. Deploy leverage-lab and decision-evaluation code (their next scheduled runs apply m002 and stop creating redundant revisions); deploy promotion-lab (m006 applies on its next run).
4. Existing redundant rows and empty examples remain (nothing is deleted); the audit records a corrected interpretation and closes the finding after a later run reproduces it. A violation that keeps growing escalates.
5. Rollback: restore the backups and the previous code; the new tables are unused by older code.
No live trading policy change is required. Track A is untouched.

## 10. Status matrix

| Capability | Status |
|---|---|
| Identity contract | COMPLETE_AND_TESTED (pure functions; engines keep their own keys) |
| Learner duplicate protection | COMPLETE_AND_TESTED |
| DE semantic revisions | COMPLETE_AND_TESTED locally; not run on production data |
| Leverage eligibility and recovery | COMPLETE_AND_TESTED locally; recovery needs a late settlement to exist (none observed in production) |
| Study overlap and gate | COMPLETE_AND_TESTED on synthetic studies; the real V1 and V2 readers were not run here |
| Autonomous audit through `promotionlab tick` | COMPLETE_AND_TESTED on planted sources; IMPLEMENTED_AWAITING_REAL_EVIDENCE on Ubuntu |
| Providers for Fusion, Weighting, Risk, Entry & Exit, Economics, Regime, Rehabilitation | NOT_IMPLEMENTED (extension point exists) |
| Statistical anomaly discovery (rates, confidence without evidence) | NOT_IMPLEMENTED |
| Research Lab page | COMPLETE_AND_TESTED (render tests, route policy and inventory); other pages (Executive, Data & Infrastructure Health, Historical Campaign, Engine & Model Registry) were not changed |
| Ubuntu deployment, production verification | not done, by instruction |
| Scientifically established improvement | none claimed |
