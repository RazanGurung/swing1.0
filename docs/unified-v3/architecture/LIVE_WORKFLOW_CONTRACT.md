# Live workflow contract

`web/src/research-lab/architecture.js` is the single model. The dashboard makes no request the workflow needs that the existing pages did not already make: it reads the existing research publications listed in `WF_NEEDS`. No new route, service, database, scheduler or write path was added.

## Four independent statuses
| Dimension | Values | Derived from |
|---|---|---|
| Running | RUNNING, HEALTHY_IDLE, SCHEDULED, DEFERRED, STALE, DEGRADED, FAILED, DISABLED, UNKNOWN | The component's own publication: unread -> UNKNOWN; past freshness -> STALE; Fusion with unresolved incidents -> DEGRADED; else HEALTHY_IDLE. RUNNING, SCHEDULED, DEFERRED and FAILED are never emitted because no publication carries them. |
| Connected | CONSUMPTION_CONFIRMED, CONFIGURED, AVAILABLE_UNCONFIRMED, SHADOW_ONLY, DISCONNECTED, STALE_INPUT, INCOMPATIBLE, UNKNOWN | Fusion's per-decision engine-usage rows (used > 0 -> CONFIRMED; read but unused -> CONFIGURED or STALE_INPUT), the economics integration report (SHADOW_ONLY), else the source audit. |
| Contributing | see `architecture.js` | Only NOT_MEASURABLE, SHADOW_ONLY and (for a consulted input) NOT_MEASURABLE-with-counts are emitted. No effect is claimed from aggregate data. |
| Improving | see `architecture.js` | Only an independent conclusion: Fusion verification, a matched ablation, or the promotion verdict. Otherwise NOT_EVALUATED. |

Running never implies connected; connected never implies contributing; contributing never implies improving. There is no combined score.

## Honesty rules enforced in code
- A missing publication is UNKNOWN or NOT_EVALUATED, never zero and never healthy.
- A fresh publication is HEALTHY_IDLE with the note that a run in progress is not observable.
- Connection lines are never animated: no publication records when a connection last carried data.
- The "Actual" view hides connections with no consumer or no audit conclusion; the "Intended" view draws them dotted.
- A historical decision is drawn from its own recorded engine-usage rows. Today's configuration is never assumed for it.
- Decision-to-review linkage uses the canonical portfolio, asset and slot; otherwise LINKAGE_UNVERIFIED. Stages not recorded per decision are NOT_RECORDED.

## Adding a component
Append to `COMPONENTS` (id, dept, name, does, page, pub keys, optional `engine` usage key) and any intended links to `CONNECTIONS` with a `source` audit state. Registered specialist families appear automatically under Specialist Agents from the model registry summary.
