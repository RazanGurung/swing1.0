"""A reference implementation of the RUNNER side of reasoning-provider-contract-v2, for tests and as an executable specification Codex can compare their isolated Ollama runner against.
It is not an inference service: it wraps a backend callable and implements the contract's request checking, truncation, digest, freshness, ownership, lease and release semantics.

What a conforming runner must do that a v1 runner did not:
  * answer every observation from the CURRENT state at the moment it is asked (`observed_ms`), echoing the observation id and the digest of the exact request;
  * admit at most one JEV-controlled model at a time through a lease that survives across workers (here: an exclusive lease file; Codex's runner may use flock or a database row);
  * refuse admission while a model it does not own is resident, or while memory is short, and re-check memory when the generation actually starts;
  * unload only models it loaded itself; confirm or deny release honestly;
  * refuse expired requests; answer a retransmitted generation with the recorded result."""
import json
import os
import tempfile
import time
import uuid
from pathlib import Path

import common  # noqa: F401
import reasoning_contract as RC
from reasoning_models import canonical


class ReferenceRunner:
    def __init__(self, installed, backend, resident=(), *, runner_id="reference-runner", clock=None, memory_mb=lambda: 6000.0, lease_dir=None, release_fails=False, external=(),
                 require_lease=False):
        self.installed, self.backend = dict(installed), backend
        self.res = list(resident) + list(external)
        self.owned = set(resident)
        self.external = set(external)
        self.runner_id = runner_id
        self.clock = clock or (lambda: int(time.time() * 1000))
        self.memory_mb = memory_mb
        self.lease_dir = Path(lease_dir) if lease_dir else Path(tempfile.mkdtemp(prefix="leases-"))
        self.lease_dir.mkdir(parents=True, exist_ok=True)
        self.release_fails, self.require_lease = release_fails, require_lease
        self.calls, self.answered, self.generations = [], {}, 0

    # ---- helpers ---------------------------------------------------------------------------------------------------------------------------------------
    def _fail(self, req, kind, detail=""):
        return dict(contract=RC.CONTRACT, request_id=req.get("request_id"), ok=False, error=dict(kind=kind, detail=detail))

    def _base(self, req):
        d = dict(contract=RC.CONTRACT, request_id=req["request_id"], ok=True, runner_id=self.runner_id, request_digest=RC.request_digest(req))
        if req["op"] in RC.OBSERVATION_OPS:
            d.update(observation_id=req["observation"]["id"], observed_ms=int(self.clock()))
        return d

    @property
    def _lease_path(self):
        return self.lease_dir / "lease.json"

    def _lease(self):
        try:
            doc = json.loads(self._lease_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if doc["expires_ms"] <= self.clock():
            self._lease_path.unlink(missing_ok=True)                 # an expired lease (a crashed worker) is reclaimed, never held forever
            return None
        return doc

    def _take(self, model, need_mb, ttl_s):
        doc = dict(lease_id=uuid.uuid4().hex, model=model, need_mb=need_mb, expires_ms=int(self.clock() + ttl_s * 1000))
        try:
            fd = os.open(self._lease_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)       # exclusive create: two workers cannot both win
        except FileExistsError:
            return None
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(canonical(doc))
        return doc

    # ---- operations --------------------------------------------------------------------------------------------------------------------------------------
    def handle(self, req):
        self.calls.append(req.get("op") if isinstance(req, dict) else None)
        problems = RC.validate_request(req)
        if problems:
            return self._fail(req if isinstance(req, dict) else {}, "BAD_REQUEST", "; ".join(problems))
        op, now = req["op"], int(self.clock())
        if op in RC.OBSERVATION_OPS and now > req["observation"]["issued_ms"] + req["observation"]["ttl_ms"]:
            return self._fail(req, "EXPIRED", "the observation request outlived its validity window")
        if op == "generate":
            exp = (req.get("meta") or {}).get("expires_ms")
            if req["request_id"] in self.answered:                    # a retransmission is answered once, with the same bytes, even after it expired
                return self.answered[req["request_id"]]
            if exp is not None and now > exp:
                return self._fail(req, "EXPIRED", "the generation request expired before it was started")
        base = self._base(req)
        if op == "describe":
            name = req["model"]["model"]
            d = self.installed.get(name)
            return dict(base, available=d is not None, **({"digest": d} if d else {}))
        if op == "resident":
            lease = self._lease()
            return dict(base, models=list(self.res), owned_by_jev=sorted(self.owned & set(self.res)), leased=[lease["model"]] if lease else [])
        if op == "admit":
            return self._admit(req, base)
        if op == "release":
            name = req["model"]["model"]
            if name in self.owned and not self.release_fails:
                self.res = [m for m in self.res if m != name]
                self.owned.discard(name)
            lease = self._lease()
            if lease and lease["model"] == name and not self.release_fails:
                self._lease_path.unlink(missing_ok=True)                 # the lease is freed whether or not the model ever loaded
            return dict(base, released=name not in self.res)           # a model this runner does not own is never unloaded; absent means released
        return self._generate(req, base)

    def _admit(self, req, base):
        name, need = req["model"]["model"], req["need_mb"]
        view = dict(base, resident=list(self.res), memory_available_mb=float(self.memory_mb()))
        have = self.installed.get(name)
        if have is None or (req["model"].get("digest") and req["model"]["digest"] != have):
            return dict(view, admitted=False, reason="MODEL_CHANGED_OR_MISSING")
        if any(m not in self.owned for m in self.res):
            return dict(view, admitted=False, reason="EXTERNAL_MODEL_RESIDENT")      # never coexist with, or unload, a workload this runner does not own
        if any(m != name for m in self.res):
            return dict(view, admitted=False, reason="ANOTHER_JEV_MODEL_RESIDENT")
        if self.memory_mb() < need:
            return dict(view, admitted=False, reason="INSUFFICIENT_MEMORY")
        if self._lease() is not None:
            return dict(view, admitted=False, reason="LEASE_HELD")
        doc = self._take(name, need, req["lease_ttl_s"])
        if doc is None:
            return dict(view, admitted=False, reason="LEASE_HELD")
        return dict(view, admitted=True, reason="ADMITTED", lease_id=doc["lease_id"], lease_expires_ms=doc["expires_ms"])

    def _generate(self, req, base):
        name, want = req["model"]["model"], req["model"].get("digest")
        have = self.installed.get(name)
        if have is None:
            return self._fail(req, "MODEL_NOT_INSTALLED", name)
        if want and want != have:
            return self._fail(req, "DIGEST_MISMATCH", "runner holds different weights")
        lease, lid = self._lease(), (req.get("meta") or {}).get("lease_id")
        if self.require_lease or lid:
            if lease is None or lease["lease_id"] != lid or lease["model"] != name:
                return self._fail(req, "NOT_ADMITTED", "no valid admission lease for this model")
            if self.memory_mb() < lease["need_mb"]:
                return self._fail(req, "OUT_OF_MEMORY", "memory fell below the admitted requirement before the model loaded")      # the final check
        lim = req["limits"]
        self.generations += 1
        out = self.backend(name, req["system"], req["prompt"], lim)
        text, tokens = out["text"], max(1, len(out["text"]) // 4)
        truncated = tokens > lim["max_output_tokens"]
        if truncated:
            text = text[: lim["max_output_tokens"] * 4]
        if name not in self.res:
            self.res.append(name)
            self.owned.add(name)
        resp = dict(base, text=text, truncated=truncated, input_tokens=max(1, len(req["prompt"]) // 4), output_tokens=min(tokens, lim["max_output_tokens"]), seconds=out.get("seconds", 1.0),
                    peak_mem_mb=out.get("peak_mem_mb", 2500.0), digest=have)
        self.answered[req["request_id"]] = resp
        return resp

    def serve_spool(self, directory):
        """Answer every request file that has no response yet (what the isolated runner's loop does)."""
        n = 0
        for rp in sorted(Path(directory, "requests").glob("*.json")):
            out = Path(directory, "responses", rp.name)
            if out.exists():
                continue
            req = json.loads(rp.read_text(encoding="utf-8"))
            tmp = out.with_name(f".{out.name}.{uuid.uuid4().hex[:8]}.tmp")
            tmp.write_text(canonical(self.handle(req)), encoding="utf-8")
            tmp.replace(out)
            n += 1
        return n


def echo_backend(model, system, prompt, lim):
    if "very long" in prompt:
        return dict(text=json.dumps({f"k{i}": i for i in range(300)}))
    return dict(text=json.dumps(dict(market_interpretation="mixed", observations=[], uncertainty="high")))
