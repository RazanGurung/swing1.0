# Codex handoff: architecture alignment

Branch `feature/jev-architecture-alignment`, created from `release/jev-central-brain-v3` (`da004b7`). First increment pushed as `29a9fe7`; the second increment below is local. Nothing is merged or deployed. **Testing was frozen for this assignment; nothing below has been run through the test suites.** The bundle compiles (`node build.mjs`, output restored) and the new page renders without errors against the repository fixtures in a one-off script. That is all that was executed.

## What changed (frontend and docs only)
| File | Change |
|---|---|
| `web/src/research-lab/architecture.js` | component and connection model; status derivation; per-decision availability vs consultation |
| `web/src/research-lab/pages-workflow.js` | Live Intelligence Workflow, inspector, decision journey (stages 8 and 9 now follow explicit identities) |
| `web/src/research-lab/pages-overview.js` | new Executive Overview: sections A to F, the older nine-question view kept under a disclosure |
| `web/src/research-lab/pages-specialists.js` | new Specialist Profiles: Fusion forecast members and registered models kept apart |
| `web/src/research-lab/pages-lifecycle.js` | new Correction Pipeline, Research to Knowledge, and decision lineage |
| `web/src/research-lab/nav.js`, `pages.js`, `research-lab.js` | twelve sections, 145 pages (all earlier ids kept); generic `data-rl-ui` selection handler |
| `web/styles.css` | workflow, grid and disclosure styles; no animation |
| `docs/unified-v3/architecture/` | this folder; page mapping regenerated |

No Go, Python, route, policy, migration, schedule or Ubuntu change. `route-inventory-v3.json` is unchanged. No new dependency. Browser-side aggregation was sufficient for every view, so no API route was added.

## How Ubuntu's audit is represented (nothing is hard-coded)
Each condition you observed maps to a generic rule that activates from the runtime data:

| Condition you observed | How the dashboard expresses it | Field it needs |
|---|---|---|
| 16 registered models vs six Fusion members | two separate tables; a link only where registry id equals member name | registry `items[].id`; Fusion `members` keys |
| Zero executed trades | shown as 0 only when the portfolio publishes zero; otherwise "Not published" | `portfolios[].metrics.resolved` |
| Risk / execution available but never consulted | connection AVAILABLE_UNCONFIRMED, "available in A of N, consulted in 0" | per-decision `engines[].status` and `used` |
| Knowledge consulted with zero active rules | CONFIGURED or consulted-not-influential; active-rule count requires the publication below | see item 10 |
| Dynamic Weighting had no eligible champion | weighting connection shows its real usage row, not a champion claim | `engines.weighting`, weighting `current` |
| Rehabilitation changed 30 forecasts; ablations changed forecasts, not actions | cannot be shown: no aggregate effect publication exists | item 3 |
| 11 unresolved replays | Attention table from Decision Evaluation health findings | `deHealth.health.findings` |
| 70 / 26 / 44 leverage examples | cannot be shown | item 13 |
| 16 correction proposals, all rejected | correction pipeline counts states from lineage; promotion transition shows rejections as records | lineage `states` |
| Automatic promotion disabled | transition classified DISABLED only when no records exist for it | `promotion_authorised` or promotion `mode` |

## Production reconciliation incorporated (Codex audit of 2027-01-01)
The audit compared `29a9fe7` against deployed Ubuntu. What changed in the dashboard as a result. All figures below are historical reference; the dashboard reads current publications and carries none of them.

| Finding | Change made |
|---|---|
| Fixture statuses do not match production (weighting 0/68, risk and execution 0/68, regime 40/68, knowledge 68/68) | The fixtures are synthetic and were never a statement about production. The derivation now names the reason instead of a single colour: a fallback code is translated (for example "no eligible champion; a conservative baseline was used", "the decision never reached this stage", "policy missing, stale or empty"), and input status counts (available, mismatched, fallback) are shown next to consultation counts |
| Available is not consulted (risk 43, execution 44, never reached) | Connection AVAILABLE_UNCONFIRMED: "input status across N listed decisions: available A, mismatch M, fallback F. Consulted in 0 of N." |
| Rehabilitation changed 30 forecasts; ablations changed uncertainty but no action | Contribution now has FORECAST_CHANGED, UNCERTAINTY_CHANGED, DECISION_CHANGED, RISK_CHANGED from paired-comparison counts. An effect on a path that used a fallback is captioned "reflects the fallback path, not a working component" (so a weighting uncertainty change is not read as a working champion) |
| Contribution counts already exist in Fusion's database | **Publication extension in this branch**: `fusion-lab/publish.py` adds `contributions.effects`, computed from existing paired decisions (no new decision, no new job). It is additive and read-only. It is **not** in the deployed Fusion (`abe34a3-pre1`); Codex must port it deliberately and must not overwrite the deployed Fusion |
| Decision Evaluation degraded while its timer succeeds | Application health now outranks the timer: a `health.state` other than OK makes the component DEGRADED, with the finding codes and any published diagnosis (including that rejections can still be evaluated from leverage scenarios) |
| 68 recorded decisions vs 26 independently evaluated comparison opportunities | Executive section C shows "Independently matched vs Central" as a separate tile with a note that it is a different population |
| c02, c06, c07, c19 to c24, c29 | Now confirmed from records rather than source: regime's own source list, the weighting integration report, Fusion members, rejected decisions, identity-matched reviews, question patterns, proposal-to-question links, promotion mode. c25 and c26 stay unconfirmed; c31 is marked as present in this branch but unverified on the deployed rehabilitation release |
| Two knowledge systems | Split into two components: "Knowledge Policy (Fusion veto)" (what Fusion reads) and "Promotion Research Findings" (what the controller retains), joined by an explicitly unconfirmed transfer link (c40). Promotion findings never imply active policy |
| Nine additional relationships | Added as c32 to c39 with their evidence basis; no new component or engine |
| Decision lineage via pattern membership | Stage 8 labels the association "through pattern evidence; it does not show this decision caused the proposal", shows Fusion's receipt of each proposal, and the correction page shows how many proposal ids appear in both the Decision Evaluation and Fusion publications |
| Evidence integrity (registered, recorded, usable, empty, settled scenarios) | Correction page reads an `integrity` object if any publication carries it and shows the usable proportion; settled scenarios are never presented as independent opportunities. It is "not published" today (see item 13 below) |
| Deployed releases differ from this branch | Source-only connections say "present in this source branch ... the deployed release is not verified to contain it". Inspector shows a release string only if the publication carries one |

Counts after this increment: 25 components, 40 connections, 145 pages.

## Missing production evidence (for Codex to collect)
Type: **O** = observability gap (the behaviour may exist; nothing publishes it). **I** = integration gap (no consumer or step found). Items closed by the reconciliation are removed; changed items say so.

| # | Component | Required information | Existing production source (if known) | Expected publication | Required fields | Purpose | Type |
|---|---|---|---|---|---|---|---|
| 1 | Fusion | When each input was last available and last consulted | `fusion_engine_usage` with `fusion_decisions.target_ms` | fusion `contributions` | `engines[e].last_available_at`, `last_consulted_at` | recency of connections; honest activity display | O |
| 2 | Fusion | Input status breakdown and consultation over **all** primary decisions, not the listed 200 | `fusion_engine_usage.status`, `.used`, `.fallback` | fusion `contributions` | `engines[e].by_status{}`, `.consulted`, `.fallbacks{}` | "available is not consulted" over the full record | O |
| 3 | Fusion | Deploy the `effects` extension (or equivalent) | paired primary and comparison decisions | fusion `contributions.effects` (implemented in this branch, not deployed) | per comparison portfolio: `matched`, `forecast_changed`, `uncertainty_changed`, `action_changed`, `size_changed` | contribution beyond "consulted" | O |
| 4 | Fusion members | Mean weight when eligible, effective weight after rehabilitation and regime factors, agreement and dissent with the fused forecast, decisions where a member changed the output | `fusion_decision_inputs`, stage `WEIGHTING` | fusion `contributions.members` (currently `decisions`, `mean_weight`, `excluded`) | `mean_weight_eligible`, `mean_final_weight`, `mean_rehab_factor`, `agree_n`, `dissent_n`, `changed_output_n` | specialist profile; the current page derives weight-when-eligible and labels the assumption | O |
| 5 | Members and registry | Explicit mapping from each Fusion member to registry model ids and versions | central-lab member definitions, analytical registry | specialists publication | `member`, `registry_ids[]`, `versions[]`, `basis` | the two populations are unlinked | O |
| 6 | Rehabilitation | Per-member rehabilitation history | rehabilitation DB | rehabilitation `models` | `model_id`, `member`, `state_history[]`, `forecasts_changed` | profile | O |
| 7 | Specialist feedback | Deployed rehabilitation release lacks the module and the flag file | deployed `1.0.0-ea87b4f90820` | rehabilitation `status` | `feedback.enabled`, `intake_n`, `routed`, `excluded`, `expired` | c31 is absent in production until the module is deployed and switched on | **I** |
| 8 | All engines | Scheduler state | systemd user timers and services | ops publication | `engine`, `unit`, `state`, `last_start`, `last_exit_code`, `next_run`, `expected_cadence_s` | RUNNING, SCHEDULED, DEFERRED, FAILED cannot be shown | O |
| 9 | LLM reasoning | Enabled flag, last attempt, resource deferrals; confirm no deployed Fusion integration | Ollama spool and benchmark state | `brain_reasoning` | `enabled`, `last_attempt_at`, `deferrals[]` | tell "off" from "never ran" | O and I |
| 10 | Knowledge Policy | Active and shadow rule counts and studies behind each consultation | `~/knowledge-lab/state/public/policy.json` | fusion `contributions` or a knowledge-policy publication | `policy_digest`, `as_of`, `studies_n`, `active_n`, `shadow_n` | "consulted with zero active rules" is currently only inferable from a fallback code | O |
| 11 | Correction pipeline | Failure investigations and alternative corrections as records | DE `root_cause_analyses`, `improvement_classifications`, `proposal_events` | DE `lineage` | `investigation_id`, `proposal_id`, `alternative_of`, `failure_reason`, `classification` | two pipeline transitions are unsupported; the tables exist in the database, so this is likely observability | O |
| 12 | Correction pipeline | Counts for historical screening, shadow test and independent review | DE evolution stages, correction job journal | DE `evolution` | numeric `count` (null means not run); standard experiment requests and how many need a new capability | c25 is partial in production; the dashboard cannot show the split | O |
| 13 | Evidence integrity | Registered opportunities, recorded and usable and empty learning examples, settled scenarios | correction integrity journal | DE `evolution.integrity` or fusion `corrections.integrity` | `registered_opportunities`, `recorded_examples`, `usable_examples`, `empty_examples`, `settled_scenarios` | exposes the usable proportion without reading logs | O |
| 14 | Decision linkage | Confirm `(portfolio_id, asset, slot)` identifies one Fusion decision and one review; expose pattern membership per decision | DE `decision_reviews`, `pattern_members` | DE `decisions` | `decision_id` and `pattern_ids[]` on each review | stages 6 to 9 currently rely on the question's decision references | O |
| 15 | Decision knowledge | Whether a retained finding or active rule was applied to a given decision | Fusion decision record | fusion `decisions` | `knowledge_applied[]`, `rule_ids` | journey stage 9 | O |
| 16 | Paper portfolios | Unrealized P&L and full equity series | paper portfolio tables | fusion `overview` | `unrealized_usd`, `curve[]` | Executive section C | O |
| 17 | Trade economics | Whether the deployed Fusion contains the economics parameters | deployed Fusion `abe34a3-pre1` | economics `integration` | `deployed_fusion_supports`, `decisions_using_economics` | c13 is source-only | O and I |
| 18 | Leverage exploration | Confirm no Fusion module reads it on the deployed build | deployed source | none | none | the audit found no consumer | I |
| 19 | Untraced links | c26 (replay to shadow transfer), c40 (finding to active policy), and c30 promotion-to-knowledge transfer | deployed code and records | none | a record showing a transfer happened | drawn as unknown | I |
| 20 | Release identity | Deployed release per engine | service metadata | each engine's status publication | `release` | inspector can show it; today only some publications carry it | O |

## Compatibility
All 141 earlier page ids remain reachable; 145 pages now. A saved collapsed-group preference keyed by an old group name will not match and defaults to expanded.

## Later verification (when the freeze lifts)
1. Frontend suite: the edited nav tests, `pages-workflow.test.js` and `pages-alignment.test.js`.
2. Real browser at desktop and iPhone widths: workflow, inspector, specialist profile selection, correction pipeline, decision journey.
3. Against Ubuntu: confirm CONSUMPTION_CONFIRMED only where usage rows show `used > 0`, and that risk and execution show AVAILABLE_UNCONFIRMED if they are available but unused.

## Not done, stated plainly
- The `effects` publication extension compiles but has not been run against any database or test; it needs a deliberate port onto the deployed Fusion.
- The runtime-confirmed architecture diagram needs your evidence.
- Recommendation history per specialist (only the latest forecast is published in aggregate).
- Rehabilitation history per Fusion member (no member-to-model mapping is published).
- Correction pipeline: failure investigations and alternative corrections are UNSUPPORTED_BY_PUBLICATIONS.
- Decision journey stage 9 (knowledge application) can only state what is missing.
- Nothing in this release has been run through a test suite or a browser.
