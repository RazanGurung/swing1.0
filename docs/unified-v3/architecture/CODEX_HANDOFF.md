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

## Missing production evidence (for Codex to collect)
Type: **O** = observability gap (the behaviour may exist; nothing publishes it). **I** = integration gap (no consumer or step found).

| # | Component | Required information | Existing production source (if known) | Expected publication | Required fields | Purpose | Type |
|---|---|---|---|---|---|---|---|
| 1 | Fusion | When each input was last available and last consulted | `fusion_engine_usage` joined to `fusion_decisions.target_ms` | fusion `contributions` | `engines[e].last_available_at`, `last_consulted_at` | recency of connections; honest activity display | O |
| 2 | Fusion | Available vs consulted counts over **all** primary decisions, not the listed 200 | `fusion_engine_usage.status`, `.used` | fusion `contributions` | `engines[e].available`, `.consulted`, `.fallbacks` | "available is not consulted" over the full record | O |
| 3 | Fusion | What each input changed: forecasts, uncertainty, action, size | WEIGHTING and EXPECTED_VALUE stage bodies; ablation portfolios | fusion `contributions` | `effects[e]`: `n`, `forecast_changed`, `uncertainty_changed`, `action_changed`, `size_changed` | separates consulted from influential | O |
| 4 | Fusion members | Aggregate effective weight after rehabilitation and regime factors; agreement and dissent with the fused forecast | `fusion_decision_inputs`, stage `WEIGHTING` | fusion `contributions.members` | `mean_final_weight`, `mean_rehab_factor`, `agree_n`, `dissent_n` | specialist profile: actual influence and agreement | O |
| 5 | Members and registry | Explicit mapping from each Fusion member to registry model ids and versions | central-lab member definitions, analytical registry | specialists publication | `member`, `registry_ids[]`, `versions[]`, `basis` | stop the two populations being unlinked; versions per member | O |
| 6 | Rehabilitation | Per-member rehabilitation history and the forecasts it changed | rehabilitation DB | rehabilitation `models` | `model_id`, `member`, `state_history[]`, `forecasts_changed` | profile and audit cross-check | O |
| 7 | Specialist feedback | Whether intake is enabled, and intake/routing counts | `feedback_intake`, `feedback_consumption`; flag `configuration/specialist_feedback.enabled` | rehabilitation `status` | `enabled`, `intake_n`, `routed`, `excluded`, `expired`, `corroborated` | confirm or deny the feedback connection | O |
| 8 | All engines | Scheduler state | systemd timers and services | ops publication | `engine`, `unit`, `state`, `last_start`, `last_exit_code`, `next_run`, `expected_cadence_s` | RUNNING, SCHEDULED, DEFERRED, FAILED cannot be shown today | O |
| 9 | LLM reasoning | Enabled flag, last attempt, resource deferrals | Ollama spool and benchmark state | `brain_reasoning` | `enabled`, `last_attempt_at`, `deferrals[]` | tell "off" from "never ran" | O |
| 10 | Knowledge | Active and shadow rule counts behind each consultation | `knowledge-lab/state/public/policy.json` | fusion `contributions` or promotion `knowledge` | `policy_digest`, `as_of`, `active_n`, `shadow_n` | "consulted with zero active rules" | O |
| 11 | Correction pipeline | Failure investigations and alternative corrections | promotion-lab and Decision Evaluation lineage | DE `lineage` | `investigation_id`, `proposal_id`, `alternative_of`, `failure_reason` | two pipeline transitions are unsupported | O, or I if Ubuntu code has no such step |
| 12 | Correction pipeline | Counts for historical screening, shadow test and independent review | DE evolution stages | DE `evolution` | numeric `count` (null means not run) | these three are CONFIGURED_UNCONFIRMED when null | O |
| 13 | Leverage | Integrity examples: recorded, usable, empty | leverage-lab integrity check | leverage `coverage` | `integrity.recorded`, `.usable`, `.empty` | 70 / 26 / 44 | O |
| 14 | Decision linkage | Confirm `(portfolio_id, asset, slot)` identifies one Fusion decision and one review | Decision Evaluation reviews | DE `decisions` | uniqueness statement, `decision_id` on each review | stages 6 to 9 rely on this match | O |
| 15 | Decision knowledge | Whether a retained finding was applied to a given decision | Fusion decision record | fusion `decisions` | `knowledge_applied[]`, `rule_ids` | journey stage 9 | O |
| 16 | Paper portfolios | Unrealized P&L and full equity series | paper portfolio tables | fusion `overview` | `unrealized_usd`, `curve[]` | Executive section C | O |
| 17 | Trade economics | Runtime mode and whether any decision used economics parameters | Fusion EV stage `economics` body | economics `integration` | `decisions_using_economics` | confirm SHADOW_ONLY vs active | O |
| 18 | Leverage exploration | Confirm no Fusion module reads it | source of the deployed build | none | none | the audit found no consumer | I |
| 19 | LLM reasoning | Confirm it is advisory on the deployed build | deployed `brain_skills` | none | none | audit found no reference in the decision path | I |
| 20 | Untraced links | Follow to a reader or writer: questions to corrections, corrections to replay, replay to shadow, promotion to knowledge, market data to regime | deployed code | none | none | drawn as unknown, not connected | I |

## Compatibility
All 141 earlier page ids remain reachable; 145 pages now. A saved collapsed-group preference keyed by an old group name will not match and defaults to expanded.

## Later verification (when the freeze lifts)
1. Frontend suite: the edited nav tests, `pages-workflow.test.js` and `pages-alignment.test.js`.
2. Real browser at desktop and iPhone widths: workflow, inspector, specialist profile selection, correction pipeline, decision journey.
3. Against Ubuntu: confirm CONSUMPTION_CONFIRMED only where usage rows show `used > 0`, and that risk and execution show AVAILABLE_UNCONFIRMED if they are available but unused.

## Not done, stated plainly
- The runtime-confirmed architecture diagram needs your evidence.
- Recommendation history per specialist (only the latest forecast is published in aggregate).
- Rehabilitation history per Fusion member (no member-to-model mapping is published).
- Correction pipeline: failure investigations and alternative corrections are UNSUPPORTED_BY_PUBLICATIONS.
- Decision journey stage 9 (knowledge application) can only state what is missing.
- Nothing in this release has been run through a test suite or a browser.
