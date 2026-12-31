# Central Brain — multi-model reasoning layer (increments 1-2)

Branch `feature/jev-autonomous-central-brain`. Local only: no Ubuntu contact, no inference run, nothing pushed or deployed. Disabled by default; `mode` can only be `SHADOW_ONLY` in this build.

## Reuse audit of existing LLM infrastructure (this worktree)

| Component | Found locally | Reuse decision |
|---|---|---|
| Python Ollama client, prompts, structured-JSON generation | **No.** Only `internal/research/ollama.go`, a Go loopback health probe | New stdlib client, isolated in `reasoning_providers/ollama.py` |
| `jev-lab/research/{benchmarks,memory,results,runtime}`, `baseline_v1.py`, `structured_v1.py`, `reasoning_v1.py`, `knowledge_v1.py`, `evidence_v1.py` | **Not in this worktree** (`jev-lab` has only `history/` and `registry-ops/`) | Integration checklist below for Codex |
| `hypothesis-lab` worker | Present; deterministic, no network, 110 s / 192 MB / 25% CPU | Defines the envelope an LLM tick must be compared against; not reused for inference |
| Resource guard `~/jev-capacity/guard`, `jevlabs.slice` | Referenced by every `launch.sh`; the guard script itself is not in the tree | Admission logic mirrors `decision-evaluation/resources.py` conventions (load, memory, disk); the guard stays Codex's |
| Research questions, experiment registry, failure memory | Present in `promotion-lab` (`experiment.py`, `store.remember/recall`) | LLM experiment proposals are `PROPOSAL_ONLY` records; the registry builds the actual request. No LLM text ever reaches an executor |
| Append-only DB conventions, migrations, immutability triggers | Present in fusion-lab `database.py` | Reused: migration `m004`, five `brain_*` tables |
| Dashboard / API publication | Present (`publish.py`, Go `promotionSections`) | Not yet extended (see status) |

**Finding that shapes the design.** Existing engine units run with `SystemCallFilter=~@network-io`, so no engine tick can reach Ollama even on loopback. Inference therefore needs a unit that permits loopback networking. This build does **not** create one (no new scheduler); it provides a provider package that a Codex-defined, resource-limited unit can call. Fusion's own modules are statically checked to contain no network import and not to import the provider package.

## What exists now

| Module | Purpose |
|---|---|
| `reasoning_models.py` | Declarative config (`reasoning-config-v1`), `id@digest` identity, roster, host-based admission, provider contract, deterministic `FakeProvider` |
| `reasoning_providers/ollama.py` | Loopback-only Ollama client; request-scoped options; never changes global settings, pulls, deletes or unloads others' models |
| `reasoning_packet.py` | Immutable evidence packets (`reasoning-evidence-v1`), prompt templates (`reasoning-prompts-v1`), untrusted-output validation, deterministic comparison |
| `reasoning_run.py` | Sequential, bounded, resumable deliberation; append-only event log; deterministic synthesis |
| `database.py` m004 | `brain_models`, `brain_deliberations`, `brain_inference_events`, `brain_assessments`, `brain_syntheses` (all append-only) |

## Behaviour guaranteed by tests (49 tests, fake providers only)

* Disabled by default; unsafe configs refused (non-loopback endpoint, unknown provider, parallel execution, any limit above its ceiling, a context too small for input + output + overhead). Limits can be tightened, never raised.
* A changed model digest is a new identity and is deliberated afresh; the old assessments stay and nothing is inherited.
* One model at a time; each is released and the release is confirmed before the next loads. An unconfirmed release, another resident model, a critical workload, memory/load/swap pressure, an unknown memory reading or an unreachable deadline defer the work with a named status and make no call.
* Total inference budget (default 4, retries included) is never exceeded. An interrupted attempt stays counted. A completed assessment is never regenerated (the database refuses a second one for the same deliberation, model identity and round).
* The independent round shows each model only the frozen packet. At most one targeted challenge runs, and only when claims genuinely conflict.
* Output is untrusted: fabricated evidence ids, unsupported numbers, future evidence, forbidden fields (leverage, size, probability, shell, code, sql), unknown experiment kinds and over-long output are rejected or downgraded to hypotheses, and each downgrade is recorded. Truncation and format failure are recorded as such, not as bad reasoning.
* Agreement is counted over model **families**: two Qwen models are one family.
* Late pre-decision reasoning is stored but `usable_for_decision = 0`. Every synthesis states `consensus_is_proof: false` and `influences_decision: false`.

## Status

| Phase | Status |
|---|---|
| 1 Configurable registry | `COMPLETE_AND_TESTED` (config, identity, add/remove/disable/replace/role change, 0-3 models). Reliability history per model awaits real evidence |
| 3 Sequential deliberation | `COMPLETE_AND_TESTED` against fakes; `IMPLEMENTED_AWAITING_REAL_EVIDENCE` for real Ollama |
| 4 Resource protection | `PARTIALLY_IMPLEMENTED`: admission, budgets, recovery done. **Peak-memory measurement of the Ollama server is not implemented** (a client limit does not bound the server), and the guard/slice integration needs Codex |
| 6 Evidence packets | `COMPLETE_AND_TESTED` as a builder. Wiring real decision, specialist and experience records into packets is `NOT_IMPLEMENTED` |
| 7 Response contract | `COMPLETE_AND_TESTED` |
| 8 Disagreement / collective | `PARTIALLY_IMPLEMENTED`: deterministic comparison and family-aware agreement. Error correlation, unique-discovery and incremental-contribution measurement are `NOT_IMPLEMENTED` |
| 15 Safety | `PARTIALLY_IMPLEMENTED`: injection withholding, secret-field refusal, allowlisted fields, loopback-only. Not a guarantee against every prompt-injection form |
| 5 Pre/post-decision | Post-decision reflection, specialist accountability and persistent skills: `COMPLETE_AND_TESTED` deterministically (`BRAIN_LEARNING.md`). Feeding reflections and skills into model packets automatically: `NOT_IMPLEMENTED` |
| 9, 10 Skills and learning from success/failure | `COMPLETE_AND_TESTED` on synthetic data; `IMPLEMENTED_AWAITING_REAL_EVIDENCE`. LLM-proposed skills are not accepted: a skill exists only if the numbers earn it |
| 12 Accountability | Specialist accountability `COMPLETE_AND_TESTED`; per-model/role value `NOT_IMPLEMENTED` (reliability counts only) |
| 2, 11, 13, 14, 16, 18 | `NOT_IMPLEMENTED` in this increment (roles are prompt briefs only; no post-decision reflection wiring, skill lifecycle, regression cases, accountability metrics, role selection, comparative experiments, dashboard or end-to-end demonstration yet) |
| Real multi-model inference on Ubuntu | `REQUIRES_EXPLICIT_ACTIVATION`; **not tested** |

## Increment 2 additions (see `REASONING_PROVIDER_CONTRACT.md` and `BRAIN_LEARNING.md`)

* `reasoning_contract.py`: `reasoning-provider-contract-v1`, request/response validation, `ContractProvider` (adapts any injected transport to the provider interface, refuses weights other than the registered digest), and an eight-check `conformance` battery. `reasoning_providers/spool.py`: a file-spool transport with no network capability. `tests/contract_runner.py`: a reference runner as an executable specification (not shipped). Fusion's network isolation is unchanged; there is still no inference service in this repository.
* `database.py` m005, `brain_reflection.py`, `brain_skills.py`, `brain_learning.py`: post-decision reflection, specialist accountability and persistent skills. Off by default.
* `brain_experience.py`: point-in-time experience retrieval, packets from real records, reasoning-model reliability accounting (`value_added` is always `NOT_MEASURED`), open-question agenda. Read-only.

## Codex integration checklist

1. Run `m004` and `m005` on a copy of the Fusion DB first. Both are additive.
2. Ship `reasoning_providers/` (now `ollama.py` and `spool.py`) with the Fusion code; the engine's file list is `*.py` only. Also ship `brain_reflection.py`, `brain_skills.py`, `brain_learning.py` and `reasoning_contract.py` (all `*.py`, picked up by the existing list).
3. Connect the already-prepared isolated Ollama runner through `reasoning-provider-contract-v1` (run `RC.conformance` against it first) and call `reasoning_run.run` once per tick from a unit you define. Engine ticks cannot.
4. Verify `/api/tags` digests, `/api/ps` residency and that `keep_alive=0` unloads on the installed Ollama version. `release` only *confirms* unloading.
5. Measure the Ollama server's real RSS per model; the admission heuristic (`size × 1.25 + 600 MB`) is an estimate, not a measurement.
6. Keep reasoning disabled until Track A's protected observation has ended and coexistence is verified.
7. Locate the `jev-lab/research/benchmarks` implementations on Ubuntu and report whether their JSON contract matches `reasoning-assessment-v1`.
8. The preliminary benchmark scores are small samples. No role authority is assigned from them; authority has to be earned from recorded evidence.

## Rollback

Leave `enabled: false` (the default). The tables are inert when unused. Removing the feature means not calling `reasoning_run.run`; nothing else depends on it.
