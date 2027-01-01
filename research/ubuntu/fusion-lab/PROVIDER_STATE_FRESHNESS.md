# Provider state freshness and resource protection (Phase 1)

Branch `feature/jev-autonomous-central-brain`, commit `ba7ab6d`. Local only. Reasoning stays disabled; nothing here contacts Ubuntu or runs a real model.

## Root cause (verified independently, not taken from the audit)

In contract v1 every request id was a hash of `(operation, body)`. `describe`, `resident` and `release` have no distinguishing body, so **every call to `resident` had the same id forever**. The file spool answers a request by reading `responses/<request_id>.json`; a response file left by an earlier run therefore satisfied a later request with the same id, and the client had no way to tell. Consequences (each is now covered by a regression test; I did not keep a separate failing-before record):

* A `resident` answer from before a crash said a model was unloaded when it was loaded (or the reverse), so admission decided on memory that no longer existed.
* A `describe` answer survived a model replacement, so the client believed an old digest.
* A `release` "confirmation" could be a leftover from a previous release.
* Nothing recorded when the runner had actually looked, so there was no way to expire an answer.

The same determinism that makes a `generate` retransmission recognisable is what made observations stale. They need opposite properties and v1 gave them one rule.

## What changed

**Observations are unique per call** (`describe`, `resident`, `release`, `admit`). Each carries `observation {id, issued_ms, ttl_ms}`. The response must echo `observation_id`, carry `observed_ms` inside the validity window (±2 s skew), `request_digest` of the exact request, and `runner_id`. A response failing any of these is refused (`EXPIRED`, or a recorded failure), whatever file it came from. Stale files in an existing spool directory are therefore harmless: their observation ids belong to calls that no longer exist.

**Inference is idempotent on immutable facts.** The `generate` identity is `deliberation, packet digest, model identity (id@digest), role, round, prompt version, logical attempt`. Retransmitting the same key returns the stored answer; a new logical attempt has a new key. An interrupted attempt keeps its identity; only a finished one advances it (`reasoning_run._identity`).

**Sequential admission with one resident JEV model** (`reasoning_run._admission`): fresh `describe` and digest check, orphan release (`_clear_orphans`: owned by JEV with no live lease), then `admit` under an exclusive lease. The runner re-checks memory at `generate`. The next model starts only after a fresh `resident` confirms release. A model JEV did not load is never unloaded.

**Concurrent workers** are coordinated by the lease: a second worker's `admit` is refused while the first holds it, and the deliberation is deferred (`ADMISSION`, `PROVIDER_UNAVAILABLE`, `MODEL_CHANGED`), not failed.

**Spool integrity** (`reasoning_providers/spool.py`): unique temp names, corrupt/mismatched/expired responses moved to `quarantine/` (never deleted), bounded retention via `prune`.

## The crash window, stated honestly

Not exactly-once. **At most one recorded result per identity; at-least-once execution in the crash window.** A worker killed after the runner finished but before Fusion recorded the answer retransmits the same key on restart; a conforming runner returns the stored response without re-running. A runner that lost the response runs once more; Fusion still records once. This is tested with a worker that dies after inference (`test_provider_freshness`), not claimed from design.

## Regression coverage (`tests/test_provider_freshness.py`, 30 tests; `test_contract.py`, 23)

Stale-state behaviour: empty residency followed by a loaded model is seen; a loaded model followed by a release is seen; consecutive observations never share an id or an answer file; a restarted provider over an existing spool cannot reuse an old answer; a repeating id generator still cannot reuse an old answer; a runner replaying an old observation under a new id is refused; an observation with no timestamp or digest is not evidence; an installed-digest change invalidates the old approval.

Idempotence and crash recovery: an identical retransmission recovers the recorded result without a second inference; the runner remembers a completed generation across spool entries; identical text in a new deliberation is a new inference; a worker that dies mid-deliberation resumes without repeating completed or executed inference; an interrupted attempt keeps its identity and a finished one advances it; a worker that keeps dying cannot cause an endless retry loop.

Admission and resources: a failed release blocks the next model; an external resident model defers inference, including one that appears between the residency check and admission; two concurrent workers cannot both be admitted; an abandoned lease expires; memory that falls after admission is caught by the final check; generation without a lease is refused; the whole deliberation is sequential with one model resident at a time; an unavailable runtime ends the deliberation cleanly and Fusion keeps learning.

Spool integrity: a corrupt response is quarantined and the real answer still arrives; a response written for another request is quarantined; a response whose provenance mismatches is a provider error; an expired request is not sent and a late one is refused; temporary files are unique; retention removes old observations, keeps generation records longer, and is capped by file count.

## Limits

* The reference runner (`tests/contract_runner.py`) is the only runner exercised. **No real Ollama inference, no real memory measurement and no real `resident` observation has been tested.**
* A runner that caches state but stamps a fresh `observed_ms` cannot be detected by the client. Codex's conformance run (see `REASONING_PROVIDER_CONTRACT.md`) is the only defence.
* The memory estimate `size × 1.25 + 600 MB` is still a heuristic.
* Exactly-once execution is not claimed and cannot be from this side.

## Verify

```
cd research/ubuntu/fusion-lab
python -B -m unittest discover -s tests -p "test_contract.py"
python -B -m unittest discover -s tests -p "test_provider_freshness.py"
python -B -m unittest discover -s tests -p "test_reasoning*.py"
python -B -m unittest discover -s tests -p "test_publish_safety.py"
```

Rollback: the change is code only (no migration). Reverting `ba7ab6d` restores v1; do not run a v2 client against a v1 runner or the reverse, both refuse by `contract` string.
