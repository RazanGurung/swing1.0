"""A reference implementation of the RUNNER side of reasoning-provider-contract-v1, for tests and as an executable specification Codex can compare their isolated Ollama runner against.
It is not an inference service: it wraps a backend callable and implements the contract's request checking, truncation, digest and release semantics."""
import json
from pathlib import Path

import common  # noqa: F401
import reasoning_contract as RC
from reasoning_models import canonical


class ReferenceRunner:
    def __init__(self, installed, backend, resident=()):
        self.installed, self.backend, self.res = dict(installed), backend, list(resident)
        self.calls = []
        self.answered = {}

    def _fail(self, req, kind, detail=""):
        return dict(contract=RC.CONTRACT, request_id=req.get("request_id"), ok=False, error=dict(kind=kind, detail=detail))

    def handle(self, req):
        self.calls.append(req.get("op"))
        problems = RC.validate_request(req)
        if problems:
            return self._fail(req, "BAD_REQUEST", "; ".join(problems))
        rid = req["request_id"]
        if req["op"] == "generate":
            if rid in self.answered:                       # a retransmission is answered once, with the same bytes
                return self.answered[rid]
        base = dict(contract=RC.CONTRACT, request_id=rid, ok=True)
        op = req["op"]
        if op == "describe":
            name = req["model"]["model"]
            d = self.installed.get(name)
            return dict(base, available=d is not None, **({"digest": d} if d else {}))
        if op == "resident":
            return dict(base, models=list(self.res))
        if op == "release":
            name = req["model"]["model"]
            self.res = [m for m in self.res if m != name]
            return dict(base, released=True)
        name, want = req["model"]["model"], req["model"].get("digest")
        have = self.installed.get(name)
        if have is None:
            return self._fail(req, "MODEL_NOT_INSTALLED", name)
        if want and want != have:
            return self._fail(req, "DIGEST_MISMATCH", "runner holds different weights")
        lim = req["limits"]
        out = self.backend(name, req["system"], req["prompt"], lim)
        text, tokens = out["text"], max(1, len(out["text"]) // 4)
        truncated = tokens > lim["max_output_tokens"]
        if truncated:
            text = text[: lim["max_output_tokens"] * 4]
        if name not in self.res:
            self.res.append(name)
        resp = dict(base, text=text, truncated=truncated, input_tokens=max(1, len(req["prompt"]) // 4), output_tokens=min(tokens, lim["max_output_tokens"]), seconds=out.get("seconds", 1.0),
                    peak_mem_mb=out.get("peak_mem_mb", 2500.0), digest=have)
        self.answered[rid] = resp
        return resp

    def serve_spool(self, directory):
        """Answer every request file that has no response yet (what the isolated runner's loop does)."""
        n = 0
        for rp in sorted(Path(directory, "requests").glob("*.json")):
            out = Path(directory, "responses", rp.name)
            if out.exists():
                continue
            req = json.loads(rp.read_text(encoding="utf-8"))
            tmp = out.with_suffix(".tmp")
            tmp.write_text(canonical(self.handle(req)), encoding="utf-8")
            tmp.replace(out)
            n += 1
        return n


def echo_backend(model, system, prompt, lim):
    if "very long" in prompt:
        return dict(text=json.dumps({f"k{i}": i for i in range(300)}))
    return dict(text=json.dumps(dict(market_interpretation="mixed", observations=[], uncertainty="high")))
