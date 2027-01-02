# JEV Brain naming and benchmark architecture

Commit: `e5599f6` (a separate, reviewable commit on `fix/jev-v3-production-alignment`).

## What changed
The product name of Decision Fusion is now **JEV Brain**; Original Central Intelligence is **Original CI — Benchmark**. The change is presentation-time only: `web/src/research-lab/format.js` (`brand`, `portfolioLabel`, `brandDom`) is applied to the rendered panel, toolbar and navigation in `research-lab.js`. It is the existing display-name helper module; no naming engine, registry or database was added.

| Was | Shown as |
|---|---|
| Decision Fusion, Central Decision Fusion, Fusion Intelligence/Engine/Model, JEV Central Brain | JEV Brain |
| Fusion Dashboard / Decisions / Portfolio / Paper Trading / Performance / Learning / Evaluation / Challengers / Champion / Frozen Baseline / Investigations | JEV Brain … (same suffix) |
| Original Central Intelligence, Original Central (benchmark) | Original CI — Benchmark |
| Central Intelligence Portfolio | Original CI Benchmark Portfolio |
| Central vs Fusion, Central versus Fusion | Original CI vs JEV Brain |
| `fusion-primary` | JEV Brain — Primary Portfolio (default Paper Trading portfolio) |
| `fusion-frozen-baseline`, `fusion-challenger-*`, `fusion-ablation-*`, `central` | JEV Brain Frozen Baseline, JEV Brain Challenger …, JEV Brain ablation — …, Original CI — Benchmark |

A portfolio id shown in a table cell keeps the identifier as a secondary "Technical identifier: …" tooltip. Explicit portfolio selections, bookmarks and deep links use the unchanged ids; no portfolio, ledger or result was reset or combined.

## What was deliberately not renamed
Every technical identifier: `fusion-lab/`, `fusion.db`, `fusion_*` tables, `fusion-primary` and other portfolio/policy/experiment ids, `fusion-engine-*.timer`, `/api/research/fusion/…`, schemas, migration histories, publication directories, manifest keys, digests, sandbox permissions, receiver contracts. The resolver skips `code`, `pre`, `[data-tech]`, option `value`s and the mathematical sense of the word (forecast / probability / sensor fusion). It is idempotent.

## Terminology scan (heuristic, by file location and line content)
`git ls-files`, excluding `web/dist` and dependencies. Counts are lines, not distinct strings.

| Class | Lines |
|---|---|
| INTERNAL_IDENTIFIER | 1222 |
| BACKWARD_COMPATIBILITY | 614 |
| DOCUMENTED_LEGACY_REFERENCE (docs/markdown) | 591 |
| TEST_FIXTURE_OR_ASSERTION | 984 |
| MATHEMATICAL_TERMINOLOGY | 11 |
| RENDERED_AND_BRANDED_AT_RUNTIME (Research Lab UI strings, renamed when drawn) | 142 |
| IMMUTABLE_HISTORICAL_RECORD | not counted separately; historical records are read-only publications whose text is branded only at display |
| UNRESOLVED_USER_FACING_LABEL | none found outside the branded paths |

Limits of this scan: it classifies by path and simple patterns, not by reading every line. Text that the server publishes inside a publication is branded when drawn, so it is covered only where it is drawn through the Research Lab panel, toolbar or navigation. The Research Lab has no export, toast or file-download path (checked), so none needed branding. The main trading app outside the Research Lab does not mention either name.

## Benchmark isolation
`research/ubuntu/fusion-lab/tests/test_benchmark_isolation.py` (5 tests, passing). With the six members `price, activity, combined, structure, levels, volume_reference`, the tests vary the Original CI (long, short, no trade, weak consensus, family disagreement, missing, changed final probability, changed leverage) and assert that every JEV Brain output is unchanged; that the CI value is recorded but is not an input or a seventh member; and that the `CENTRAL_CONTEXT` stage cannot gate a decision.

### Indirect same-opportunity dependency (documented, not changed)
The isolation above covers the Brain's own pipeline. Three specialists read Central's own records, and their outputs reach the Brain through adapters:
* Risk (`risk-lab/engine.py ingest`) ingests Central opportunities, including side, p, leverage, cap, policy and margin. Its recommendations reach the Brain through the risk adapter.
* Entry & Exit ingests Central trades and results.
* Weighting stores `central_p` and `central_decision` as its baseline.

So Original CI is independent of the Brain's own decision path but is not fully independent of the Brain's inputs. A naming change must not alter this; removing it is an architecture decision for Codex and the owner.

## Workflow and dashboard
* Connection `c38` keeps its id; its label is now "Benchmark context — comparison only".
* In "Follow one decision", the specialist stage no longer lists the benchmark probability as a specialist input. It appears as a separate "Original CI — benchmark path" row, stated as comparison-only.
* Specialist participation (running / available / received / eligible / consulted / applied / changed a decision / unavailable / bypassed / shadow-only) is not newly implemented here. The existing engine-usage rows distinguish available, consulted and influential; no counts are hard-coded.

## Deployment coordination
Frontend only. No database, schema, route, timer or publication change. The private regime reference and calendar reference are unaffected. Ubuntu needs the rebuilt `web/dist` from this revision; nothing else.
