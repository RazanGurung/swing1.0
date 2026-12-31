# reasoning-provider-contract-v2 — the boundary between Fusion and the isolated model runner

For Codex. This is the only interface between JEV's reasoning layer and whatever runs a model. Fusion implements the **client** side (`reasoning_contract.py`). It does not implement, and must not become, an inference service: the runner is the isolated Ollama infrastructure Codex has prepared (private network, read-only weights, CPU and memory limits, sequential execution, Track A protection).

Fusion's engine process never opens a socket (`SystemCallFilter=~@network-io` stays). The contract crosses the boundary through an injected **transport**: any callable `transport(request: dict) -> dict`. Two ways to supply one:

* **File spool (provided, no network capability).** `reasoning_providers/spool.py` writes `<spool>/requests/<request_id>.json` atomically (unique temp name, then rename) and waits for `<spool>/responses/<request_id>.json`, which the runner writes atomically. A response that is corrupt, for another request id, or already expired is moved to `<spool>/quarantine/` and never trusted. `prune()` bounds retention: observation files expire in an hour, generation files in seven days, quarantine is kept for inspection, and the directory is capped at 5000 files.
* **Any other transport Codex defines** that carries the same JSON objects. Nothing in Fusion changes.

**Version policy.** A request or response whose `contract` is not exactly `reasoning-provider-contract-v2` is refused by both sides. Any change to a field below is a new contract version. v1 is retired; there is no compatibility shim, because v1 could not prove an answer was fresh (see `PROVIDER_STATE_FRESHNESS.md`).

## Operations

Every object carries `contract` and `request_id`. For `describe`, `resident`, `release` and `admit` the id is derived from the body **and** a unique observation id, so an old answer can never satisfy a new request. For `generate` the id is derived from an **idempotency key** built from immutable facts (deliberation, packet digest, model identity, role, round, prompt version, logical attempt), so a retransmission is recognisable and a different attempt is not mistaken for it. `meta` (issued time, expiry, lease id) is excluded from the id.

| op | request body | success response (in addition to the provenance fields) |
|---|---|---|
| `describe` | `model: {model}` | `available: bool`, `digest` (required when available) |
| `generate` | `model: {model, digest}`, `system`, `prompt`, `limits`, `nonce`, `idempotency_key` | `text`, `truncated`, `input_tokens`, `output_tokens`, `seconds`, `peak_mem_mb`, **`digest`** |
| `resident` | — | `models: [str]`, `owned_by_jev: [str]`, `leased: [str]` |
| `release` | `model: {model}` | `released: bool` |
| `admit` | `model: {model}`, `need_mb`, `lease_id` | `admitted: bool`, `available_mb`, `lease_id`, `reason` when refused |

**Provenance fields on every response** (the freshness guarantee):

* `observation_id` — echoes the request's unique observation id. A response for any other id is refused.
* `observed_ms` — when the runner actually looked. It must fall inside the observation's validity window (`issued_ms` .. `issued_ms + ttl_ms`, ±2 s clock skew). An answer observed before the request was issued, or after it expired, is refused as stale.
* `request_digest` — digest of the exact request the runner answered. A mismatch is refused.
* `runner_id` — identifies the runner instance, so a restart is visible.

`limits` = `{num_ctx, max_output_tokens, timeout_s, temperature, seed}`; `temperature` must be `0`. Ceiling: `max_output_tokens ≤ 384`, `timeout_s ≤ 150`, `num_ctx ≤ 16384`. Failure: `{ok: false, error: {kind, detail}}` with `kind` ∈ `TIMEOUT`, `PROVIDER_UNAVAILABLE`, `MODEL_NOT_INSTALLED`, `OUT_OF_MEMORY`, `REFUSED_BY_POLICY`, `DIGEST_MISMATCH`, `BAD_REQUEST`, `PROVIDER_ERROR`, `EXPIRED`, `NOT_ADMITTED`. A stale or mismatched observation is refused by the client itself, not reported by the runner.

## Semantics the runner must honour

1. **Observe, never replay.** `describe`, `resident`, `release` and `admit` must reflect the state at `observed_ms`, read from the live backend. A cached answer is a contract violation; the client cannot detect a runner that stamps `observed_ms` honestly on a cached value, so this is on the runner (and on Codex's conformance run).
2. **Digest honesty.** `generate.digest` is the digest of the weights that produced `text`. The client refuses a mismatch with the registered identity (`DIGEST_MISMATCH`, recorded against that model only). A runner must never echo the requested digest while using other weights. This is the one property the client cannot verify.
3. **Idempotent inference.** A `generate` retransmitted with the same `idempotency_key` is answered once, with the same response; the model is not run twice. A new logical attempt carries a new key and may run again.
4. **Exclusive admission.** `admit` grants a lease. While a lease is live, a second `admit` for another worker is refused. The runner is the authority on memory and **re-checks it at `generate`**; a model that no longer fits is refused with `OUT_OF_MEMORY`, whatever the earlier admission said.
5. **Ownership.** `resident` distinguishes models JEV loaded (`owned_by_jev`) from others, and which of ours hold a live lease (`leased`). A model JEV loaded with no live lease is an orphan and may be released by the next worker. The runner never unloads a model it did not load, and never changes global Ollama settings, pulls or deletes models.
6. **Release.** `release` unloads a model the runner loaded and frees its lease **even when the model never finished loading**. `resident` must then not list it. The client will not start the next model until release is confirmed from a fresh `resident`.
7. **Sequential.** One generation at a time; reject, do not queue, a concurrent generate.
8. **Truncation** is `true` exactly when generation stopped at `max_output_tokens`.
9. **Output is data.** The client parses and validates `text` as untrusted; the runner must not repair it.
10. **Validation.** The runner should apply `reasoning_contract.validate_request` (pure, importable) and answer `BAD_REQUEST` for any problems it lists.

## Crash window — what is and is not guaranteed

Not exactly-once. The guarantee is: **at most one recorded result per identity, at-least-once execution in the crash window.** If a worker dies after the runner finished inference but before Fusion recorded the answer, the identity is unfinished; the restart retransmits the same `idempotency_key`; a conforming runner returns the stored response without running the model again. If the runner itself lost that response, the model runs once more and the result is recorded once. An interrupted attempt keeps its identity; only a finished attempt advances it. A model whose digest changed between sessions yields a recorded `DIGEST_MISMATCH` assessment for that model only; the other models continue.

## Conformance procedure for Codex

```python
import reasoning_contract as RC
from reasoning_providers.spool import SpoolTransport
t = SpoolTransport("/path/to/spool")
report = RC.conformance(t, "qwen3.5:4b", expect_digest="<digest Codex pinned>")
assert all(c["passed"] for c in report), [c for c in report if not c["passed"]]
```

Twelve checks: (1) installed model described with a digest; (2) a missing model reported unavailable, not an error; (3) generation returns valid JSON with an honest `truncated`; (4) truncation reported past the token cap; (5) a request for different weights refused; (6) release confirmed and the model absent from a fresh `resident`; (7) empty prompt rejected with `BAD_REQUEST`; (8) a retransmitted generate answered identically without a second run; (9) provenance fields present and consistent; (10) an answer observed before it was asked for is refused; (11) an expired observation is refused; (12) admission is exclusive while a lease is live.

Run it **three times**: once on an idle runner, once with a second JEV worker holding a lease, and once after restarting the runner (a new `runner_id`). Then, by hand, on the real host: leave an owned model resident with no lease and confirm the next worker releases it; start a generation, kill the worker after inference, restart, and confirm the model is not run a second time; fill memory with a non-JEV model and confirm `admit` and the `generate` re-check both refuse. Passing says nothing about model quality, speed or peak memory, and nothing about Track A isolation, which Codex verifies independently. `tests/contract_runner.py` (`ReferenceRunner`) is an executable specification against a fake backend; it is not production code.

## Wiring

```python
from reasoning_contract import ContractProvider
from reasoning_providers.spool import SpoolTransport
provider = ContractProvider(SpoolTransport("/path/to/spool"))
did = reasoning_run.open_deliberation(db, cfg, packet, now, provider)
status = reasoning_run.run(db, did, cfg, provider, sampler, clock)     # bounded, sequential, resumable
```

`reasoning_run.run` is to be called from a unit Codex defines (guard + `jevlabs.slice`) once per tick. Nothing here enables reasoning: `enabled` stays `false` until Codex verifies Ubuntu and Track A's observation ends.

## Not covered

Model downloads, Ollama configuration, CPU/GPU placement, measured per-model memory (the admission heuristic `size × 1.25 + 600 MB` remains an estimate), authentication to any external service (none exists, none allowed), and the runner's own scheduling. All of those are Codex's. **No real Ollama inference has been run against this contract**; every result so far is against the reference runner.
