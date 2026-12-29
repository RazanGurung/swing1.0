# Historical campaign export contract (read-only)

The Research Lab "Historical Campaign" page and `/api/research/campaign/*` read snapshots that a
separate **read-only exporter** writes. The exporter is **not implemented** in this release: the
campaign directory (`~/historical-campaign-v1/`) could not be inspected (Ubuntu unreachable when
this release was built). Until Codex deploys an exporter that follows this contract, the page shows
"not publishing to this dashboard" and every campaign value stays unavailable. Nothing is invented.

## Location

`<parent of PEZ_RESEARCH_DIR>/campaign/` (override: `PEZ_RESEARCH_CAMPAIGN_DIR`; stale after
`CampaignStaleAfter`, default 12 h).

## Files

Each file is an envelope `{ "schema_version": 1, "generated_at": "<RFC3339 UTC>", "data": {...} }`.
Write section files first and `manifest.json` last (same envelope, same `generated_at`). The API
refuses a section whose generation differs from the manifest.

| File | `data` shape |
|---|---|
| `summary.json` | `batches_total`, `batches_complete`, `batches_failed`, `batches_deferred` (ints), `holdout_from` (ISO date), `eta_utc` (ISO time or null) |
| `batches.json` | `batches: [{batch, status, from, to}]` (`from`/`to` epoch ms or ISO) |
| `accuracy.json` | `rows: [{week_start_ms, asset, n, brier_original, brier_corrected}]` |
| `holdout.json` | free-form description of the protected holdout window (not rendered yet) |

## Rules for the exporter

- Read-only on the campaign: never start, pause or alter it, never open its writable database.
- Never copy market archives; export aggregates only.
- Historical evidence only. Never label campaign results as prospective.
- Omit a value you do not have; do not write zeros or estimates in its place.
- Heavy work (if any) must run through `~/jev-capacity/guard` in `jevlabs.slice`; unit names must not start with `jev-`.
