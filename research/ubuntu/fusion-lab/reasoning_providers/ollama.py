"""Loopback Ollama provider (standard library only). The ONLY network-capable code of the reasoning layer; Fusion's engine modules never import it. A deployment that runs
inference needs a unit that permits loopback networking: engine ticks run under a filter that blocks it. That unit is Codex's to define; nothing here creates one."""
import json
import time
import urllib.error
import urllib.request

from reasoning_models import LOOPBACK, ConfigError, InferenceError


class OllamaProvider:
    """Loopback Ollama over HTTP using the standard library. Request-scoped options only (num_ctx, num_predict, temperature, seed, keep_alive); it never changes global Ollama
    settings, never pulls or deletes a model and never unloads a model it did not load. NOT exercised against a real server in this build: Codex verifies it on Ubuntu."""
    name = "ollama"

    def __init__(self, endpoint, opener=None):
        if not LOOPBACK.match(endpoint):
            raise ConfigError("the ollama endpoint must be a loopback address")
        self.base, self.opener = endpoint.rstrip("/"), opener or urllib.request.build_opener(urllib.request.ProxyHandler({}))   # no proxy: loopback only

    def _call(self, path, body=None, timeout=10):
        req = urllib.request.Request(self.base + path, data=None if body is None else json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        try:
            with self.opener.open(req, timeout=timeout) as r:
                return json.loads(r.read(8 * 1024 * 1024))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            raise InferenceError("TIMEOUT" if isinstance(e, TimeoutError) or "timed out" in str(e) else "PROVIDER_UNAVAILABLE", type(e).__name__)

    def describe(self, model):
        for m in self._call("/api/tags").get("models", []):
            if m.get("name") == model or m.get("model") == model:
                return dict(available=True, digest=m.get("digest"))
        return dict(available=False, digest=None)

    def resident(self):
        return [m.get("name") or m.get("model") for m in self._call("/api/ps").get("models", [])]

    def generate(self, model, system, prompt, num_ctx, max_tokens, timeout_s):
        t = time.monotonic()
        r = self._call("/api/generate", dict(model=model["model"], system=system, prompt=prompt, stream=False, format="json", keep_alive=0,
                                              options=dict(num_ctx=num_ctx, num_predict=max_tokens, temperature=0, seed=7)), timeout=timeout_s)
        return dict(text=r.get("response", ""), truncated=r.get("done_reason") == "length", input_tokens=r.get("prompt_eval_count"), output_tokens=r.get("eval_count"),
                    seconds=time.monotonic() - t)

    def release(self, model):
        return model["model"] not in self.resident()      # keep_alive=0 asks Ollama to unload; this only CONFIRMS it, and a False is recorded, not assumed away
