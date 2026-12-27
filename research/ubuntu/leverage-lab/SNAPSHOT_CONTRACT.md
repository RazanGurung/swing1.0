# Snapshot contract

Folder: `~/jev-lab/research/runtime/leverage-intelligence/`. Written atomically (temp file + rename); `manifest.json` is written last and is the commit marker. The Go API
(`internal/research/leverage.go`) serves only files named in an allowlist, only for keys that match the patterns below, and marks a snapshot stale after 90 minutes.

## Envelope (every file)

```json
{"schema_version":1,"snapshot_id":"...","generated_at":"ISO-8601 UTC","expires_at":"ISO-8601 UTC","mode":"ISOLATED_RESEARCH_ONLY","production_activation":false,
 "banner":"ISOLATED RESEARCH ONLY / NO PRIMARY PORTFOLIO INFLUENCE / MAXIMUM LEVERAGE 20x","source_freshness":{},"note":"...","data":{}}
```

All files of one publication share `generated_at` and `snapshot_id`. A reader that finds a mixed set reports `degraded` instead of showing a blend.

## Files

`summary, opportunities, portfolios, equity, health` (light ticks refresh these) and `heatmap, leverage-performance, margin-performance, fixed-notional, equal-risk, liquidations, regimes,
coverage, learning, mistakes, challengers, experiments, promotions, rollbacks, evaluation, versions` (evaluator ticks). Details:
`opportunities/O-<24 hex>.json` (the latest 80 opportunities: context, every leverage's best and worst margin, per-portfolio decisions) and `replay/O-<24 hex>.json` (the latest 24: price path, entry,
exit and liquidation markers for the dashboard's replay).

## Routes (all `GET`, authenticated, read-only; 24 under `/api/research/leverage/`: 22 sections and 2 detail routes)

`summary`, `opportunities` (paged: `asset`, `provenance`, `limit` <= 300), `opportunity/:key`, `trade-replay/:key`, `portfolios`, `portfolio-comparison`, `equity`, `health`, `heatmap`,
`leverage-performance`, `margin-performance`, `fixed-notional`, `equal-risk`, `liquidations`, `regimes`, `coverage`, `learning`, `mistakes`, `challengers`, `experiments`, `promotions`, `rollbacks`,
`evaluation`, `versions`, plus `opportunity/:key` and `trade-replay/:key`. Unknown keys return 404; a missing or empty folder returns `unavailable`, never an error page.

## Evidence honesty fields

`coverage.json` carries `leverages_with_settled_evidence` and a generated `coverage_claim`. The dashboard repeats the claim verbatim: it never says "all leverages explored" unless every leverage from 1 to 20
has settled evidence.
