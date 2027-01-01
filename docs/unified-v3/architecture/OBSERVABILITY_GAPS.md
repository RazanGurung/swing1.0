# Observability gaps

Information the dashboard cannot show because no existing publication carries it. None was added: adding it would touch engine code, which this assignment excludes.

| Missing field | Owner | Why it matters | Equivalent today |
|---|---|---|---|
| Per-connection last-consumed timestamp | each consuming engine | Required to animate activity honestly and to prove *recent* consumption | Fusion per-decision usage rows give counts, not times per connection |
| Scheduler state (running now, next run, last attempt, last failure) per engine | Ubuntu systemd timers | Running can only be HEALTHY_IDLE or STALE; RUNNING, SCHEDULED, DEFERRED, FAILED cannot be shown | publication freshness only |
| Usage rows for anything other than regime, rehabilitation, weighting, risk, execution, knowledge | fusion-lab | Economics, leverage and reasoning consumption cannot be confirmed | economics integration report (mode only) |
| Per-decision effect of an input (did it change the action or size?) | fusion-lab | Contribution cannot be stated beyond "consulted" | free-text `influence` per decision |
| Operator switch state (specialist feedback intake) | rehabilitation-lab | Cannot tell whether the feedback path is on | none |
| Reasoning-layer enablement flag | fusion-lab | "No model has run" is visible; "switched off" is not | `has_run` |
| Specialist-level paper portfolios and matched ablations | not built | Specialist contribution to P&L | Fusion-level ablations only |
| Decision-level correction and learning lineage | promotion-lab | Decision journey stages 8-9 | shown per pattern, not per decision |
| Unrealized P&L, full equity series | paper portfolios | Executive portfolio panel | realized P&L and published curves |

## Update after the production reconciliation
See the evidence table in `CODEX_HANDOFF.md` (20 items). Closed by existing publications: source lists for regime (c02), member records (c07), weighting integration (c06), lineage identities (c23, c24). The paired-effect counts are implemented in this branch (`contributions.effects`) and await a deliberate port to the deployed Fusion.
