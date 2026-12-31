"""Versioned input/output contract between the reasoning layer and whatever infrastructure actually runs a model.

Fusion's engine process never opens a socket. Codex's isolated runner (private network, read-only weights, CPU and memory limits, sequential execution) sits on the other side of a
`transport`: any callable `transport(request: dict) -> dict` that the deployment supplies. `reasoning_providers/spool.py` holds a file-based transport that needs no network capability;
a deployment may instead inject a different one. This module is pure (no I/O, no network, no file writes) and implements the CLIENT side only. It is not an inference service.

Four operations cross the boundary, each one JSON request and one JSON response, both carrying `contract` and `request_id`:
  describe  {model}                       -> {available, digest}
  generate  {model, system, prompt, limits} -> {ok, text, truncated, input_tokens, output_tokens, seconds, peak_mem_mb, digest, error}
  resident  {}                            -> {models: [...]}
  release   {model}                       -> {released}
Anything that does not satisfy the contract is a provider failure, recorded and counted; it never becomes a model assessment."""
import hashlib
import json

import reasoning_models as RM
from reasoning_models import InferenceError, canonical

CONTRACT = "reasoning-provider-contract-v1"
OPS = ("describe", "generate", "resident", "release")
ERROR_KINDS = ("TIMEOUT", "PROVIDER_UNAVAILABLE", "MODEL_NOT_INSTALLED", "OUT_OF_MEMORY", "REFUSED_BY_POLICY", "DIGEST_MISMATCH", "BAD_REQUEST", "PROVIDER_ERROR")
MAX_TEXT = 64 * 1024
LIMIT_KEYS = ("num_ctx", "max_output_tokens", "timeout_s", "temperature", "seed")
RESPONSE_WAIT_S = 5.0            # a transport waits at most this long beyond the request's own timeout; a runner that never answers is a PROVIDER_UNAVAILABLE


class ContractError(ValueError):
    pass


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and x == x and abs(x) != float("inf")


def request_id(op, body):
    """Deterministic: the same operation on the same body has the same id, so a retransmitted request can be recognised and answered once by the runner."""
    return hashlib.sha256((op + "|" + canonical(body)).encode()).hexdigest()[:24]


def make_request(op, body=None, *, nonce=None):
    if op not in OPS:
        raise ContractError(f"unknown operation {op!r}")
    body = dict(body or {})
    if nonce is not None:
        body["nonce"] = nonce                       # distinguishes a deliberate second call (a retry) from a retransmission
    return dict(contract=CONTRACT, op=op, request_id=request_id(op, body), **body)


def validate_request(req):
    """What the RUNNER should check before acting. Returns a list of problems (empty = valid)."""
    p = []
    if not isinstance(req, dict) or req.get("contract") != CONTRACT:
        return ["unsupported contract version"]
    if req.get("op") not in OPS:
        p.append("unknown operation")
    if not isinstance(req.get("request_id"), str) or not req["request_id"]:
        p.append("missing request_id")
    if req.get("op") in ("describe", "generate", "release"):
        m = req.get("model")
        if not isinstance(m, dict) or not isinstance(m.get("model"), str) or not m["model"] or len(m["model"]) > 100:
            p.append("model.model is required")
    if req.get("op") == "generate":
        if not isinstance(req.get("prompt"), str) or not req["prompt"] or len(req["prompt"]) > MAX_TEXT:
            p.append("prompt must be a non-empty string within the size limit")
        if not isinstance(req.get("system"), str) or len(req["system"]) > MAX_TEXT:
            p.append("system must be a string within the size limit")
        lim = req.get("limits")
        if not isinstance(lim, dict) or any(k not in lim or not _num(lim[k]) for k in LIMIT_KEYS):
            p.append("limits must carry numeric " + ",".join(LIMIT_KEYS))
        elif lim["temperature"] != 0:
            p.append("temperature must be 0 (reproducible reasoning)")
        elif lim["max_output_tokens"] > RM.CEILING["max_output_tokens"] or lim["timeout_s"] > RM.CEILING["max_inference_seconds"] or lim["num_ctx"] > 16384:
            p.append("limits exceed the contract ceiling")
    return p


def validate_response(resp, req):
    """What the CLIENT checks before believing anything. Returns (ok, problems)."""
    p = []
    if not isinstance(resp, dict) or resp.get("contract") != CONTRACT:
        return False, ["unsupported contract version in the response"]
    if resp.get("request_id") != req.get("request_id"):
        p.append("response answers a different request")
    if not isinstance(resp.get("ok"), bool):
        p.append("ok must be a boolean")
        return False, p
    if not resp["ok"]:
        e = resp.get("error")
        if not isinstance(e, dict) or e.get("kind") not in ERROR_KINDS:
            p.append("a failure must carry error.kind from the contract")
        return not p, p
    op = req["op"]
    if op == "describe":
        if not isinstance(resp.get("available"), bool) or (resp["available"] and not (isinstance(resp.get("digest"), str) and resp["digest"])):
            p.append("describe needs available and, when available, a digest")
    elif op == "generate":
        if not isinstance(resp.get("text"), str) or len(resp["text"]) > MAX_TEXT:
            p.append("text must be a string within the size limit")
        if not isinstance(resp.get("truncated"), bool):
            p.append("truncated must be a boolean")
        for k in ("input_tokens", "output_tokens"):
            if resp.get(k) is not None and not (isinstance(resp[k], int) and not isinstance(resp[k], bool) and resp[k] >= 0):
                p.append(f"{k} must be a non-negative integer or null")
        for k in ("seconds", "peak_mem_mb"):
            if resp.get(k) is not None and not (_num(resp[k]) and resp[k] >= 0):
                p.append(f"{k} must be a non-negative number or null")
        if not isinstance(resp.get("digest"), str) or not resp["digest"]:
            p.append("generate must report the digest of the weights that produced the text")
    elif op == "resident":
        if not isinstance(resp.get("models"), list) or not all(isinstance(x, str) for x in resp["models"]):
            p.append("resident needs a list of model names")
    elif op == "release":
        if not isinstance(resp.get("released"), bool):
            p.append("release needs a boolean")
    return not p, p


class ContractProvider:
    """Adapts a contract `transport` to the provider interface the reasoning layer already uses (describe / generate / resident / release). It adds the checks that make a remote
    runner trustworthy to the caller: the response must answer THIS request, satisfy the schema, and report the digest of the weights that actually produced the text. A response
    produced by weights other than the ones the identity was registered under is refused (DIGEST_MISMATCH), so a silently replaced model can never be credited as the old one."""
    name = "contract"

    def __init__(self, transport):
        self.transport = transport
        self._digests = {}
        self._n = 0

    def _call(self, op, body=None, *, nonce=None):
        req = make_request(op, body, nonce=nonce)
        try:
            resp = self.transport(req)
        except InferenceError:
            raise
        except Exception as e:
            raise InferenceError("PROVIDER_UNAVAILABLE", type(e).__name__)
        ok, problems = validate_response(resp, req)
        if not ok:
            raise InferenceError("PROVIDER_ERROR", "; ".join(problems)[:200])
        if not resp["ok"]:
            raise InferenceError(resp["error"]["kind"], str(resp["error"].get("detail", ""))[:200])
        return resp

    def describe(self, model):
        try:
            r = self._call("describe", dict(model=dict(model=model)))
        except InferenceError as e:
            if e.kind == "MODEL_NOT_INSTALLED":
                return dict(available=False, digest=None)
            raise
        self._digests[model] = r.get("digest")
        return dict(available=r["available"], digest=r.get("digest"))

    def generate(self, model, system, prompt, num_ctx, max_tokens, timeout_s):
        self._n += 1
        r = self._call("generate", dict(model=dict(model=model["model"], digest=model.get("digest")), system=system, prompt=prompt,
                                        limits=dict(num_ctx=num_ctx, max_output_tokens=max_tokens, timeout_s=timeout_s, temperature=0, seed=7)), nonce=self._n)
        want = model.get("digest")
        if want and r["digest"] != want:
            raise InferenceError("DIGEST_MISMATCH", f"expected {want[:12]}, runner used {r['digest'][:12]}")
        return dict(text=r["text"], truncated=r["truncated"], input_tokens=r.get("input_tokens"), output_tokens=r.get("output_tokens"), seconds=r.get("seconds"),
                    peak_mem_mb=r.get("peak_mem_mb"))

    def resident(self):
        return list(self._call("resident", nonce=self._n + 1)["models"])

    def release(self, model):
        return bool(self._call("release", dict(model=dict(model=model["model"])), nonce=self._n)["released"])


# ---- conformance battery (Codex runs this against the real runner) --------------------------------------------------------------------------------------------------
def conformance(transport, model_name, *, expect_digest=None):
    """Runs the contract's acceptance checks through `transport` against a real or simulated runner. Returns a list of {check, passed, detail}. It exercises only the contract;
    it makes no claim about the quality of any model. A runner is ready for Fusion only if every check passes."""
    out = []

    def check(name, fn):
        try:
            ok, detail = fn()
        except InferenceError as e:
            ok, detail = False, f"{e.kind}: {e.detail}"
        except Exception as e:
            ok, detail = False, f"{type(e).__name__}: {e}"
        out.append(dict(check=name, passed=bool(ok), detail=str(detail)[:200]))
    prov = ContractProvider(transport)
    state = {}

    def c_describe():
        d = prov.describe(model_name)
        state["digest"] = d.get("digest")
        return d["available"] and bool(d["digest"]) and (expect_digest is None or d["digest"] == expect_digest), d

    def c_missing():
        d = prov.describe("no-such-model:0b")
        return d["available"] is False, d

    def c_generate():
        m = dict(model=model_name, digest=state.get("digest"))
        r = prov.generate(m, "Reply with one JSON object and nothing else.", '{"say":"ok"} Echo this object.', 2048, 64, 60)
        try:
            json.loads(r["text"])
            parsed = True
        except ValueError:
            parsed = False
        return isinstance(r["truncated"], bool) and parsed, dict(truncated=r["truncated"], seconds=r.get("seconds"), peak_mem_mb=r.get("peak_mem_mb"))

    def c_truncation():
        m = dict(model=model_name, digest=state.get("digest"))
        r = prov.generate(m, "Reply with one JSON object.", "Write a very long JSON object with at least 200 distinct keys.", 2048, 8, 60)
        return r["truncated"] is True, dict(truncated=r["truncated"], output_tokens=r.get("output_tokens"))

    def c_digest():
        m = dict(model=model_name, digest="0" * 64)
        try:
            prov.generate(m, "x", "y", 2048, 8, 30)
        except InferenceError as e:
            return e.kind == "DIGEST_MISMATCH", e.kind
        return False, "a request for different weights was served without complaint"

    def c_release():
        ok = prov.release(dict(model=model_name))
        return ok is True and model_name not in prov.resident(), "model unloaded and absent from the resident list"

    def c_bad_request():
        req = make_request("generate", dict(model=dict(model=model_name), system="s", prompt="", limits=dict(num_ctx=1, max_output_tokens=1, timeout_s=1, temperature=0, seed=1)))
        try:
            resp = transport(req)
        except InferenceError as e:
            return e.kind in ("BAD_REQUEST", "PROVIDER_ERROR"), e.kind
        return resp.get("ok") is False and (resp.get("error") or {}).get("kind") == "BAD_REQUEST", resp.get("error")

    def c_idempotent():
        req = make_request("describe", dict(model=dict(model=model_name)))
        a, b = transport(req), transport(req)
        return a == b, "a retransmitted request returned the same answer"
    for n, f in (("describe_installed_model", c_describe), ("describe_missing_model", c_missing), ("generate_valid_json", c_generate), ("truncation_reported", c_truncation),
                 ("digest_mismatch_refused", c_digest), ("release_confirmed", c_release), ("empty_prompt_rejected", c_bad_request), ("retransmission_idempotent", c_idempotent)):
        check(n, f)
    return out
