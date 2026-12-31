# reasoning-provider-contract-v1 — the boundary between Fusion and the isolated model runner

For Codex. This is the only interface between JEV's reasoning layer and whatever actually runs a model. Fusion implements the **client** side (`reasoning_contract.py`). It does not implement, and must not become, an inference service: the runner is the isolated Ollama infrastructure (private network, read-only weights, CPU and memory limits, sequential execution, Track A protection) that Codex has already prepared.

Fusion's engine process never opens a socket. Its units run under `SystemCallFilter=~@network-io` and that stays true. The contract crosses the boundary through an injected **transport**: any callable `transport(request: dict) -> dict`. Two ways to supply one:

* **File spool (provided, no network capability).** `reasoning_providers/spool.py` writes `<spool>/requests/<request_id>.json` atomically and waits for `<spool>/responses/<request_id>.json`, which the runner writes atomically (write a temp file, then rename). This works inside the engine's filtered unit. The runner is a separate unit that watches `requests/`.
* **Any other transport Codex defines** (a unix socket outside the filtered unit, a broker, …) as long as it carries the same JSON objects. Nothing in Fusion changes.

Version policy: a request or response whose `contract` is not exactly `reasoning-provider-contract-v1` is refused by both sides. A change to any field below is a new contract version, never an edit.

## Operations

All objects carry `contract` and `request_id`. `request_id` is deterministic (hash of operation and body), so a retransmitted request is recognisable; the runner **must answer a retransmission once, with the same response, and must not run the model twice**.

| op | request body | success response |
|---|---|---|
| `describe` | `model: {model}` | `available: bool`, `digest: str` (required when available) |
| `generate` | `model: {model, digest}`, `system`, `prompt`, `limits`, `nonce` | `text`, `truncated: bool`, `input_tokens`, `output_tokens`, `seconds`, `peak_mem_mb` (nullable numbers), **`digest`** |
| `resident` | — | `models: [str]` (every model currently loaded, including other workers') |
| `release` | `model: {model}` | `released: bool` |

`limits` = `{num_ctx, max_output_tokens, timeout_s, temperature, seed}`, all numeric. `temperature` must be `0`. The ceiling the runner enforces: `max_output_tokens ≤ 384`, `timeout_s ≤ 150`, `num_ctx ≤ 16384`; the runner may enforce lower, never higher. Failure: `{ok: false, error: {kind, detail}}` with `kind` from:
`TIMEOUT`, `PROVIDER_UNAVAILABLE`, `MODEL_NOT_INSTALLED`, `OUT_OF_MEMORY`, `REFUSED_BY_POLICY`, `DIGEST_MISMATCH`, `BAD_REQUEST`, `PROVIDER_ERROR`. Anything else is itself a contract violation.

Example request and response:

```json
{"contract":"reasoning-provider-contract-v1","op":"generate","request_id":"1818a1c0cb18c48bb623683c",
 "model":{"model":"qwen3.5:4b","digest":"sha256:…"},"system":"…","prompt":"…",
 "limits":{"num_ctx":4096,"max_output_tokens":384,"timeout_s":120,"temperature":0,"seed":7},"nonce":1}

{"contract":"reasoning-provider-contract-v1","request_id":"1818a1c0cb18c48bb623683c","ok":true,
 "text":"{…}","truncated":false,"input_tokens":812,"output_tokens":231,"seconds":74.2,"peak_mem_mb":3910.0,"digest":"sha256:…"}
```

## Semantics the runner must honour

1. **Digest honesty.** `generate.digest` is the digest of the weights that actually produced `text`. The client compares it with the digest the model identity was registered under and refuses a mismatch (`DIGEST_MISMATCH`, recorded as a failure, never credited). A runner may itself refuse a request whose `model.digest` differs from what it holds; either behaviour is acceptable, but it must never echo the requested digest while using other weights. This is the one property the client cannot verify.
2. **Truncation.** `truncated` is `true` exactly when generation stopped at `max_output_tokens`. Truncation is recorded separately from wrong reasoning, so it must be reported truthfully.
3. **Release.** `release` unloads the model if the runner loaded it and reports whether it is gone. `resident` must then not list it. The client will not start the next model until release is confirmed. The runner never unloads a model it did not load, and never alters global Ollama settings, pulls, or deletes models.
4. **Sequential.** One generation at a time. The client never sends concurrent requests; the runner should still reject, not queue, a second concurrent generate.
5. **Output is data.** `text` is whatever the model produced. The client parses and validates it as untrusted; the runner must not post-process or "repair" it.
6. **Validation.** The runner should apply `reasoning_contract.validate_request` (importable, pure) and answer `BAD_REQUEST` for any problems it lists.

## Acceptance: run the conformance battery

```python
import reasoning_contract as RC
report = RC.conformance(transport, "qwen3.5:4b", expect_digest="<digest Codex pinned>")
assert all(c["passed"] for c in report)
```

Eight checks: installed model described with a digest; a missing model reported unavailable (not an error); generation returns valid JSON with an honest `truncated`; truncation reported when output exceeds the token cap; a request for different weights is refused; release confirmed and the model absent from `resident`; an empty prompt rejected with `BAD_REQUEST`; a retransmitted request answered identically. It exercises the contract only. Passing says nothing about model quality, speed or memory, and says nothing about Track A isolation, which Codex must verify independently. A reference runner implementing this contract against a fake backend is in `tests/contract_runner.py` (`ReferenceRunner`) as an executable specification; it is not production code and is not shipped.

## Wiring

```python
from reasoning_contract import ContractProvider
from reasoning_providers.spool import SpoolTransport
provider = ContractProvider(SpoolTransport("/path/to/spool"))      # same interface as OllamaProvider
did = reasoning_run.open_deliberation(db, cfg, packet, now, provider)
status = reasoning_run.run(db, did, cfg, provider, sampler, clock)   # bounded, sequential, resumable
```

`reasoning_run.run` is to be called from a unit Codex defines (guard + `jevlabs.slice`) once per tick; Fusion's engine ticks cannot, by design. `cfg["provider"]` currently accepts `ollama` and `fake`; `ContractProvider` is passed to `run` directly and the configuration does not need to name it. Nothing here enables reasoning: `enabled` stays `false` until Codex verifies Ubuntu and Track A's observation ends.

## What this contract does not cover

Model downloads, Ollama's configuration, GPU/CPU placement, per-model memory measurement (the admission heuristic `size × 1.25 + 600 MB` remains an estimate), authentication to any external service (there is none and none is allowed), or the runner's own scheduling. All of those are Codex's.
