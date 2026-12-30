# Central Brain — Phase 0 architecture and reuse audit

Branch `feature/jev-autonomous-central-brain`, created from `f43e4ce`. Local only. Nothing here is deployed, pushed or merged.

**Rule for this upgrade:** extend what exists. No new lab, daemon, scheduler, portfolio platform, market-data archive, correction lifecycle or competing central intelligence.

## How the statuses were established

This audit read source and READMEs. It did **not** inspect Ubuntu, so no row below is `verified on real data` or `autonomous in production` unless an existing document says so. Those two columns are shown as `UNKNOWN (Codex)` rather than guessed.
Rows marked *skimmed* were read from the README and file list only; their internals were not traced.

## Reuse matrix

| Component | Responsibility | Inputs | Outputs | Consumers | Learns? | Limitation relevant to the brain | Proposed extension | New storage | Back-compat |
|---|---|---|---|---|---|---|---|---|---|
| **fusion-lab** `pipeline.decide` | 22-stage pure decision; evaluates NO_TRADE and 1x-20x | `ctx` (forecasts, `inputs{engine: Input}`, market, portfolio) | decision record with stages, alternatives, engine usage | `engine.observe`, replay-lab, receiver | No (pure function; params are versioned policies) | `members = proto["decision"]["model_members"]` is a **frozen list of six**. `p_f` is a convex combination, so it cannot oppose unanimous members | Optional effective-member resolution (Phase 1). Optional independent judgment as a *separate* evaluated policy (Phase 6) | none for resolution | Registry disabled gives the byte-identical frozen list |
| fusion-lab `adapters.py` | Wrap each engine snapshot as an `Input` with explicit status (AVAILABLE, MISSING, STALE, INVALID, FUTURE_DATED, MISMATCH, FALLBACK_REQUIRED, UNKNOWN_REGIME) | engine snapshot dirs | `Input` | `pipeline`, `engine.observe` | No | Only weighting, risk, execution, rehabilitation, regime, knowledge adapters exist. No adapter for per-specialist reports | Specialist-report adapter reusing the same status vocabulary | none | additive |
| fusion-lab `engine.py` | Observer: gathers forecasts and inputs, runs `decide` per active portfolio, records, settles | ML and structure DBs, Central ledger, feeds | `fusion_decisions`, positions, equity | publish, evaluator, correction | `learned_context` (correlation and regime skill, from its own settled decisions) | Forecasts come from `cv.forecasts(ml, st, ...)`, so membership is implicit in the read-only views | Pass registry-resolved members into `ctx` | none | additive |
| fusion-lab `fusion_predecision.py` | **Codex's** pre-decision risk and execution integration | execution DB | per-portfolio risk and execution snapshots | `engine.observe` | No | Deployed on Ubuntu; must not be overwritten | Leave untouched; document boundary | none | preserved |
| fusion-lab `correction.py`, `receiver.py` | Mistake categories, candidate generation, policy receiver and promotion routing | settled decisions, proposals | candidates, promotion requests | promotion-lab | Yes (bounded param mutation) | Multi-category candidates (e.g. `cand-001`) are unsupported by the router. Deployed Fusion lacks newer proposal-inbox adapters | Do not alter routing. Brain proposals use the existing proposal event stream | reuse `fusion_proposal_events` | preserved |
| fusion-lab `evaluator.py` | Matched comparison against frozen baseline; conclusion vocabulary | decisions, results | `fusion_reviews` | dashboard, promotion | No | Conclusion needs 100 matched, 16 prospective weeks | Reuse for brain-vs-frozen comparison | none | preserved |
| **decision-evaluation** | Grades every decision; quality is separate from financial outcome; root causes, patterns, research questions; append-only revisions | Fusion, Central, leverage scenarios (read-only) | evaluations, `questions.json` | promotion-lab | Yes (pattern and question generation) | Reads decisions, but a decision record has no explicit "reflection" or "what I expected" fields | Extend with a structured reflection record built from existing fields (Phase 7) | extend DE tables via its migration mechanism | additive revision |
| **promotion-lab** | Closed-loop evolution: experiment registry, executor, autonomy, integrity audit, gate, candidate lifecycle | DE questions, replay results | experiments, candidates, gate verdicts | controller `tick` | Yes | Floors: 100 matched, 16 prospective weeks, 30 post-promotion. OFF unless `autonomy_enabled`=1. Verified on synthetic data only | Skills, specialist improvements and brain policies become *candidate kinds* in the existing lifecycle (Phase 4, 8, 9) | reuse `ev_*` | additive |
| **replay-lab** | Runs the real Fusion pipeline on history, isolated portfolios | canonical archives (read-only) | experiment results, 7 forecast configurations | promotion executor | Via experiments | Cannot reconstruct every original decision dimension | Reuse as the independent-test substrate for specialists and skills | none | preserved |
| **leverage-lab** | Settles every alternative leverage and margin | Fusion and Central opportunities | counterfactual scenarios | DE, Fusion learning | Yes | Only CONFIRMED_SIMULATION and POSITION_SPECIFIC_ESTIMATE rows are usable | Reuse for position-specific counterfactuals | none | preserved |
| **weighting-lab** (DMWE) | Learns how much to trust each of six inputs | verified outcomes | shadow weights | Fusion `weighting` adapter | Yes (shadow only) | Promotion level 3 disabled by DB CHECK | Specialist registry must not bypass; weights keyed by member id | none | preserved |
| **rehabilitation-lab** (AMRE) | Diagnoses weak models, generates candidates from an approved library | model evidence | eligibility levels, candidate evidence | Fusion `rehab_levels` | Yes | A rejected model keeps zero influence. Candidate forecasts are not published as decision-time inputs | The per-specialist improvement lifecycle should *reuse* these levels, not add a second one | none | preserved |
| **regime-lab** (MRI) | Causal regime classification and transitions | 4h bars | `regime-v1` snapshots | weighting, risk, execution, Fusion | Yes | Unknown regime is never treated as sideways | Experience retrieval uses regime as one validity dimension | none | preserved |
| **risk-lab**, **execution-lab** | Shadow risk, leverage and entry/exit research | Central ledger | recommendations | Fusion pre-decision | Yes (shadow) | Never exceed 20x | None; consumed through existing adapters | none | preserved |
| **economics-lab** | Net-value cost estimation | settled positions | cost models | Fusion `economics_core` | Partly | Calibration parameters lack a supported frozen-V1 promotion route | None in the first phases | none | preserved |
| **central-lab** | Original Central paper portfolio, kept as independent benchmark | six forecasts per slot | ledger, trials | Fusion (read-only) | Adaptive sizing | Must not be changed | None | none | preserved |
| **knowledge-lab** | Admits rules from independent tests, shadow veto | closed paper positions | policy file | Fusion `knowledge_input` | Yes | Only vetoes; no new orders or leverage increases | Skills are a *different* artifact from rules; keep both | none | preserved |
| **hypothesis-lab** | Deterministic hypothesis worker | market data | hypotheses | knowledge-lab | No (cron, no network, bounded) | **No LLM anywhere in Python** | Shows the resource envelope a brain tick must fit in | none | preserved |
| `internal/research/ollama.go` | Server-side loopback probe of Ollama | `PEZ_RESEARCH_OLLAMA_URL` | health status | dashboard | n/a | Probe only; no inference path | Python LLM interface is new code (Phase 5), disabled by default | none | n/a |
| ml-evaluation, analytical-evaluation, jev-lab registry | Independent model evaluation and model registry | model outputs | scores, registry rows | dashboard | No | *skimmed* | Registry vocabulary should be reused for specialist ids | none | preserved |

## Status vocabulary per capability (honest, before any brain code)

| Capability | In source | Enabled by config | Exercised by tests | Verified on real data | Autonomous in production | Supported for promotion | Contributes to decisions |
|---|---|---|---|---|---|---|---|
| Six fixed members fused by Fusion | yes | yes (protocol) | yes | UNKNOWN (Codex) | UNKNOWN (Codex) | via param candidates | yes |
| Interchangeable specialists | **no** | no | no | no | no | no | no |
| Specialist-level accountability | partial (rehab levels, DMWE) | shadow | yes | UNKNOWN (Codex) | UNKNOWN (Codex) | no | rehab factor only |
| Decision grading separate from outcome | yes (DE) | yes | yes | UNKNOWN (Codex) | UNKNOWN (Codex) | n/a | no (research only) |
| Success-driven learning | partial (dispositions exist) | yes | partial | no | no | no | no |
| Experience retrieval | **no** | no | no | no | no | no | no |
| Versioned skills | **no** | no | no | no | no | no | no |
| LLM deliberation | **no** | no | no | no | no | no | no |
| Independent directional judgment | **no** (convex combination only) | no | no | no | no | no | no |
| Closed-loop correction | yes (promotion-lab) | OFF by default | synthetic only | no | no | gated | no |

## Seven integration restrictions that must not be weakened

1. Deployed Fusion lacks the newer evolution and economics proposal-inbox adapters.
2. `cand-001` combines min-edge and hurdle changes and is unsupported by the router. It is never retrospectively made eligible.
3. Paired Central-vs-Fusion research runs through an Ubuntu-specific adapter that is not in this tree. Boundary documented, not recreated.
4. Replay cannot reconstruct every original decision dimension.
5. Missing evidence can look resolved unless protected. Unavailable must never become zero or neutral.
6. Some specialist improvements cannot reach Fusion today. The registry work makes this visible rather than hiding it.
7. Economics calibration parameters have no supported frozen-V1 promotion route.

## Design consequences for Phase 1

* The frozen `model_members` list is a protocol constant. It is never edited. An *effective* member list is resolved from a registry; when the registry is absent or disabled the result is exactly the frozen list.
* Families and priors (`families`, `family_prior_weight`, `prior_correlation`) are keyed by member name. A new specialist therefore needs a declared family and a conservative prior, or it stays SHADOW and cannot influence a decision.
* Status semantics reuse `adapters.py`: a specialist that is missing, stale or invalid is *reported as such* and excluded with a recorded reason. It is never replaced by 0.5.
