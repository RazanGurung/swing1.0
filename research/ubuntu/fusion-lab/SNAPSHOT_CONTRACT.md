# Snapshot contract

Directory `~/jev-lab/research/runtime/fusion/`. Every file shares one envelope and one generation:

```json
{"schema_version":1,"snapshot_id":"...","generated_at":"ISO","expires_at":"ISO","mode":"AUTONOMOUS_PAPER_ONLY","production_activation":false,
 "banner":"AUTONOMOUS PAPER TRADING ONLY / NO REAL FUNDS / NO CONTROL OVER EXISTING CENTRAL","source_freshness":{...},"data":{...}}
```

`manifest.json` is written **last** and lists every file and the generation; a reader that finds a section from a different generation than the manifest treats the page
as degraded. Files are written atomically; stale detail files are pruned. Documents: `status`, `overview`, `portfolios`, `comparison`, `positions`, `trades`, `decisions`,
`contributions`, `leverage`, `missed`, `mistakes`, `learning`, `verification`, `health`, plus `decisions/<id>.json` and `trades/<position id>.json` for the most recent records.

Go API (`/api/research/fusion/...`, GET only, token-protected): the fourteen documents, `decision/:key` and `trade/:key` (keys validated against strict patterns; no path is composed
from a request), `limit` (1..500, default 100), `offset`, `portfolio` and `asset` filters on `positions`, `trades`, `decisions`. Default staleness limit 45 minutes
(positions refresh every 10 minutes). Missing, stale and mixed-generation states are reported, never filled in.

Assumptions to verify on the server: the weighting `decision_identity` slot equals Central's `i`; rehabilitation model ids match forecast members by token; Central's forecasts are issued
shortly after each 4h close.
