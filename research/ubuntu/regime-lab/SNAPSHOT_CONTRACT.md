# `regime-v1` snapshot contract

Directory `~/jev-lab/research/runtime/regime/`. Every file is `{schema_version:1, snapshot_id, generated_at, expires_at, mode:"SHADOW", production_activation:false, banner, source_freshness, data}`.
`manifest.json` is written last and is the commit marker; all files of one publication share `generated_at` (a reader that sees a different generation treats it as degraded).

## `labels.json` (consumed by the sibling engines)
`data.taxonomy = {version, regimes:[9 names + "unknown"]}`, `data.assets.{BTC,ETH}.labels = [{start_ms, available_ms, regime}]`.
Limits honoured: schema 1, <= 8 MiB, <= 50,000 labels per file, <= 24 names each <= 40 chars, `available_ms >= start_ms`, newest label per asset last.
`unknown` is an explicit abstention: a consumer must not carry an earlier label across it. Consumers reject files older than 12 h; MRI publishes `freshness_ms` = 5 h.

## Dashboard snapshots
summary, current, timeline, transitions, forecasts, performance, model-context, risk-context, execution-context, learning, experiments, evaluation, versions, integrations, health.
The Go API serves them under `/api/research/regime/<section>` (read-only, token-protected, consistency-checked); `labels.json` and `manifest.json` are deliberately not served.
