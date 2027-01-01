# Closed-loop evolution: status for the architectural retrospective

Branch `feature/autonomous-closed-loop-evolution`. Pushed through `2915913` (verified on the remote). Development is paused; this file adds no feature. Test status when paused: promotion-lab 145 tests pass,
fusion-lab 143 passed earlier at the additive inbox patch (not re-run since). Nothing has been deployed, merged, or run against Ubuntu production data except the read-only inspections listed below.

## 1. What exists (code in `promotionlab/evolution/`, tests in `tests/`)

| Capability | Module | State |
|---|---|---|
| Failure consumer over `pm_failures`, grouping, dispositions, lineage, bounded follow-ups, failure memory | `followup`, `taxonomy`, `store`, `behavior`, `diagnose` | COMPLETE_AND_TESTED on synthetic fixtures that reproduce the 12 audited failures; never run on the production database |
| Adaptive historical learning: ten correction methods, past-only selector, commitments, holdout guard, independent verdicts | `methods`, `adaptive`, `improvement` | COMPLETE_AND_TESTED; IMPLEMENTED_AWAITING_REAL_EVIDENCE (not run on real campaign batches) |
| Read-only study ingestion (campaign V1, intelligence V2), registry, pooling refusal, shared-population flag | `studies` (migration 3) | COMPLETE_AND_TESTED; V2 verified against the real study copy |
| Five problem diagnoses, walk-forward removal-rule evaluation, follow-up experiments | `findings`, `studyloop` | COMPLETE_AND_TESTED; real-study result: every correction INSUFFICIENT_EVIDENCE |
| Pattern discovery and ETH audit reconciliation | `episodes`, `reconcile` | COMPLETE_AND_TESTED; 36/36 checks agree on the real study copy |
| Archive-resolved market context, replay-lab counterfactuals | `marketcontext` | IMPLEMENTED on synthetic candles only; no archive available locally |
| Past-only directional-bias scan | `directional` | IMPLEMENTED on synthetic data only |
| Context and member-combination challengers | `challengers` | IMPLEMENTED, walk-forward tested on synthetic data; calibration only |
| Commands | `promotionlab study`, `reconcile`, `directional` | study and reconcile run on the real study copy; directional unrun on a real archive |

## 2. Outstanding phases of the 27-section prompt

NOT_IMPLEMENTED: reuse matrix and integration capability registry (only the promotion, fusion, economics and replay contracts were examined); per-decision classification into the 28 labels with multiple
causes; research-question records and the investigation lifecycle (the 13 questions); model-responsiveness diagnostics; correlated-consensus weighting candidates integrated with Dynamic Weighting; regime and
directional challengers beyond the context logistic; market-shock and repeated-failure adaptation; stateful continuous portfolio replay (equity, margin and open positions carried across weekly boundaries);
availability-versus-reliability uncertainty challengers; engine-contribution classification (INSTALLED ... UNTESTABLE); extended independent verification (episode leave-out across corrections, cost, leverage and
parameter sensitivity, selection-bias accounting across repeated use of one population); Promotion Protocol V2 and capability registry; research prioritisation and budgets beyond the follow-up limits; dashboard and
API; deployment, verification and rollback tooling; HANDOFF.md; the final audit.

PARTIALLY_IMPLEMENTED: failure taxonomy (about 50 classes in `taxonomy.py`, not the prompt's 28 behavioural labels); retry protocol (bounded budgets, material-identity deduplication, memory; no cooldown clock,
no reopening on new evidence, no "different decision stage" logic); independent verification (past-only selector, Holm, block bootstrap, best-block removal; no leave-one-episode-out across candidate corrections).

## 3. Dependencies

- Deployed Ubuntu sources differ from this repository for fusion, decision-evaluation, rehabilitation, regime, leverage, replay and economics (hash comparison done earlier); the deployed Fusion lacks `economics@1`
  and `economics_inbox_dir`. Follow-ups through Fusion's proposal contract therefore end in REQUIRES_NEW_CAPABILITY on the deployed copy until Codex produces a patch against the deployed text.
- Migrations 2 and 3 are additive to `promotion.db`; back it up before the first run. Nothing in the evolution tables is updatable (triggers).
- Reuses: Fusion `correction.decision_path`, `stats`, `economics_core`; economics `calibration`; replay-lab `CandleSource` and `bounded.estimate`; the V1 campaign batch files; the matched study files.
- Audit CSV (`ETH-66-historical-audit.csv`) is a secondary fixture only.
- Codex reports (not verified by me): all six member probabilities exist for every historical opportunity in the archived weekly Fusion databases under `fusion_decisions.stages`, stage `FORECAST_FUSION`, field
  `data.original`; model-selection metadata is in the campaign's weekly JSON. I have not read these. The member-combination comparison and the all-opportunity correlation can be done only after an adapter reads them.

## 4. Assumptions that were made and could be wrong

1. Entry is two slots after the study slot, and a trade belongs to its entry day: verified on the 66 audited trades only.
2. Outcomes of adjacent slots overlap, so the effective independent count halves; used for counts and for the directional scan's standard errors.
3. Decision time is the slot target minus ten minutes and candles need close plus a 30 minute delay: copied from Fusion's recorded values in test fixtures, not re-derived from the archive.
4. Study P&L uses the conservative bound; on the real study low equals high for every trade.
5. Walk-forward uses a two-block lag; chosen so overlapping outcome windows have matured, not tuned.
6. The synthetic fixtures reproduce the SHAPE of the real problems, not their statistics.
7. Corrections that remove recorded trades are the only ones evaluated exactly on study rows; others need the archive-based simulator, which has not been run.

## 5. Known limitations

- Every real-data statement comes from one 42-week population that suggested the hypotheses (SELECTION_EXPOSED); nothing here confirms a correction.
- 69 trades (50 independent) cannot detect an effect of plausible size; the follow-up record says waiting for more such trades is infeasible.
- P&L is a level-1 sensitivity diagnostic of independent overlapping opportunities, not a continuous account; funding, order books and intrabar marks are absent.
- Correlation findings describe 66 selected trades only; the naive error correlation is an artefact and is reported as such.
- Brier gains and profit are kept apart in code, but no economic evaluation of the context or member challengers exists.
- The directional scan and market context have never touched a real archive; the 115/114/52/34 figures remain Codex's.
- Windows-only Go test failures in four untouched packages and an unreviewed Windows/Linux line-ending mix in several promotion-lab files (CRLF) remain.

## 6. Disconnected or unproven integrations

- Nothing in this branch influences any decision. No proposal is published from study evidence; the existing follow-up publisher is OBSERVE_ONLY by default and has not run against the deployed Fusion receiver.
- The consumer of `pm_failures` has never executed on the production database; its dry-run reconciliation command for Codex was planned and not written.
- Dynamic weighting, regime, risk, leverage, execution and knowledge engines are consulted by the historical study only through Codex's reconstruction; none is wired to these modules.
- Promotion V1 is untouched; there is no V2, no capability registry and no tested receiver path for the new candidate types.
- The dashboard shows none of this.

## 7. Open questions for the retrospective

1. Is the recorded-but-not-applied model selection (engines return every candidate model; Fusion reads named probabilities) intended?
2. Should the engine own a per-decision record, or extend Decision Evaluation's existing one, to avoid a second mistake memory?
3. What counts as the unit of independence once two studies share one population?
4. How much selection exposure is acceptable before a population is retired from correction development?
5. Which of the 27 sections is worth building before the six members' probabilities and the archive-based counterfactuals have been run on real data?
