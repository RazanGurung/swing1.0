"""Versioned input/output contract between the reasoning layer and whatever infrastructure actually runs a model.

Fusion's engine process never opens a socket. Codex's isolated runner (private network, read-only weights, CPU and memory limits, sequential execution) sits on the other side of a
`transport`: any callable `transport(request: dict) -> dict` that the deployment supplies. `reasoning_providers/spool.py` holds a file-based transport that needs no network capability;
a deployment may instead inject a different one. This module is pure (no file or network I/O) and implements the CLIENT side only. It is not an inference service.

Five operations cross the boundary, each one JSON request and one JSON response, both carrying `contract` and `request_id`:
  describe  {model}                       -> {available, digest}                                   an OBSERVATION of installed state
  resident  {}                            -> {models, owned_by_jev, leased}                        an OBSERVATION of loaded state (leased: models under a live admission lease)
  release   {model}                       -> {released}                                            an OBSERVATION of a lifecycle action's result
  admit     {model, need_mb, lease_ttl_s} -> {admitted, reason, lease_id, lease_expires_ms, ...}   an OBSERVATION: the runner's own, current, exclusive admission decision
  generate  {model, system, prompt, limits, idempotency_key} -> {ok, text, truncated, ..., digest}  an INFERENCE: idempotent per key

Freshness (v2). The four observations each carry `observation = {id, issued_ms, ttl_ms}` with a collision-resistant id that is new for every logical observation and never reused across
processes, restarts or spool directories, so a response left on disk by an earlier observation can never answer a later one; and a successful observation response must carry `observed_ms`
inside [issued_ms - skew, issued_ms + ttl_ms] and echo the observation id, so even a runner that replays an old answer under a new id is refused. Every successful response also carries
`request_digest` (a digest of the exact request it answers) and `runner_id`: provenance, not decoration.

Identity of inference. A generation is identified by an `idempotency_key` derived from the immutable facts of the logical inference (deliberation, packet digest, model identity, role, round,
prompt version, logical attempt). An exact retransmission has the same id and recovers the recorded result; a new deliberation or a new logical attempt has a new key. Transport metadata
(`meta`: issue time, expiry, lease id) is excluded from the id, so retransmitting later does not look like a new inference.

Anything that does not satisfy the contract is a provider failure, recorded and counted; it never becomes a model assessment."""
import hashlib
import json
import time
import uuid

import reasoning_models as RM
from reasoning_models import InferenceError, canonical

CONTRACT = "reasoning-provider-contract-v2"
LEGACY_CONTRACTS = ("reasoning-provider-contract-v1",)           # v1 identified observations deterministically; a v1 runner is not accepted by this client
OPS = ("describe", "generate", "resident", "release", "admit")
OBSERVATION_OPS = ("describe", "resident", "release", "admit")
ERROR_KINDS = ("TIMEOUT", "PROVIDER_UNAVAILABLE", "MODEL_NOT_INSTALLED", "OUT_OF_MEMORY", "REFUSED_BY_POLICY", "DIGEST_MISMATCH", "BAD_REQUEST", "PROVIDER_ERROR", "EXPIRED", "NOT_ADMITTED")
MAX_TEXT = 64 * 1024
LIMIT_KEYS = ("num_ctx", "max_output_tokens", "timeout_s", "temperature", "seed")
RESPONSE_WAIT_S = 5.0            # a transport waits at most this long beyond the request's own timeout; a runner that never answers is a PROVIDER_UNAVAILABLE
OBSERVATION_TTL_MS = 30_000      # an observation is valid evidence for 30 seconds; admission is re-observed before every inference
CLOCK_SKEW_MS = 2_000


class ContractError(ValueError):
    pass


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and x == x and abs(x) != float("inf")


def request_id(op, body):
    """Deterministic over the logical request: the same operation on the same body has the same id, so a retransmitted request can be recognised and answered once by the runner. `meta`
    (issue time, expiry, lease) is transport information and is excluded, so retransmitting later is still the same request. Observations contain a unique id, so theirs never repeat."""
    return hashlib.sha256((op + "|" + canonical({k: v for k, v in body.items() if k != "meta"})).encode()).hexdigest()[:24]


def request_digest(req):
    """What a runner puts in its response so the client can verify which exact request was answered."""
    return hashlib.sha256(canonical({k: v for k, v in req.items() if k != "meta"}).encode()).hexdigest()[:32]


def make_request(op, body=None, *, observation=None, key=None, meta=None):
    if op not in OPS:
        raise ContractError(f"unknown operation {op!r}")
    body = dict(body or {})
    if op in OBSERVATION_OPS:
        if not observation:
            raise ContractError(f"{op} is an observation: it needs a fresh observation id and issue time")
        body["observation"] = dict(observation)
    if op == "generate":
        if not key:
            raise ContractError("generate needs an idempotency_key")
        body["idempotency_key"] = key
    if meta:
        body["meta"] = dict(meta)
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
    if req.get("op") in OBSERVATION_OPS:
        o = req.get("observation")
        if not (isinstance(o, dict) and isinstance(o.get("id"), str) and 8 <= len(o["id"]) <= 64 and isinstance(o.get("issued_ms"), int) and not isinstance(o.get("issued_ms"), bool)
                and isinstance(o.get("ttl_ms"), int) and 1_000 <= o["ttl_ms"] <= 300_000):
            p.append("an observation needs observation.id (8-64 chars), issued_ms and ttl_ms (1s-300s)")
    if req.get("op") == "generate":
        k = req.get("idempotency_key")
        if not (isinstance(k, str) and 8 <= len(k) <= 64):
            p.append("generate needs an idempotency_key (8-64 chars)")
    if req.get("op") == "admit":
        if not (_num(req.get("need_mb")) and req["need_mb"] > 0 and _num(req.get("lease_ttl_s")) and 1 <= req["lease_ttl_s"] <= RM.CEILING["max_inference_seconds"] + 60):
            p.append("admit needs need_mb > 0 and lease_ttl_s within the inference ceiling")
    if req.get("op") in ("describe", "generate", "release", "admit"):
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
    if resp.get("request_digest") != request_digest(req):
        p.append("response does not carry the digest of this exact request (provenance)")
    if not isinstance(resp.get("runner_id"), str) or not resp["runner_id"]:
        p.append("response must identify its runner")
    if op in OBSERVATION_OPS:
        o, seen = req.get("observation") or {}, resp.get("observed_ms")
        if resp.get("observation_id") != o.get("id"):
            p.append("response answers a different observation")
        elif not (isinstance(seen, int) and not isinstance(seen, bool)):
            p.append("an observation response must carry observed_ms")
        elif seen < o["issued_ms"] - CLOCK_SKEW_MS:
            p.append("stale observation: it was made before this request was issued")
        elif seen > o["issued_ms"] + o["ttl_ms"] + CLOCK_SKEW_MS:
            p.append("observation outside its validity window")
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
    elif op == "admit":
        if not isinstance(resp.get("admitted"), bool) or not isinstance(resp.get("reason"), str):
            p.append("admit needs admitted (boolean) and reason")
        elif resp["admitted"] and not (isinstance(resp.get("lease_id"), str) and resp["lease_id"] and isinstance(resp.get("lease_expires_ms"), int)):
            p.append("an admission needs a lease_id and lease_expires_ms")
        if not isinstance(resp.get("resident"), list):
            p.append("admit must report what the runner sees resident")
    elif op == "resident":
        if not isinstance(resp.get("models"), list) or not all(isinstance(x, str) for x in resp["models"]):
            p.append("resident needs a list of model names")
        for k in ("owned_by_jev", "leased"):
            if k in resp and not (isinstance(resp[k], list) and all(isinstance(x, str) for x in resp[k])):
                p.append(f"{k} must be a list of model names")
    elif op == "release":
        if not isinstance(resp.get("released"), bool):
            p.append("release needs a boolean")
    return not p, p


class ContractProvider:
    """Adapts a contract `transport` to the provider interface the reasoning layer already uses (describe / generate / resident / release / admit). It adds the checks that make a remote
    runner trustworthy to the caller: the response must answer THIS request, satisfy the schema, be provably fresh when it is an observation, and report the digest of the weights that
    actually produced the text. A response produced by weights other than the ones the identity was registered under is refused (DIGEST_MISMATCH), so a silently replaced model can never
    be credited as the old one. `now_ms` and `token` are injectable; the defaults are the wall clock and a random 128-bit id, which cannot repeat across restarts."""
    name = "contract"
    accepts_identity = True

    def __init__(self, transport, *, now_ms=None, token=None, ttl_ms=OBSERVATION_TTL_MS):
        self.transport = transport
        self._digests = {}
        self.now_ms = now_ms or (lambda: int(time.time() * 1000))
        self.token = token or (lambda: uuid.uuid4().hex)
        self.ttl_ms = ttl_ms
        self.leases = {}

    def _call(self, op, body=None, *, key=None, meta=None):
        obs = dict(id=self.token(), issued_ms=int(self.now_ms()), ttl_ms=self.ttl_ms) if op in OBSERVATION_OPS else None
        req = make_request(op, body, observation=obs, key=key, meta=meta)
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

    def admit(self, model, need_mb, lease_ttl_s):
        """The runner's own, current decision to let this model load: exclusive, resource-checked, with a lease that a later generate must present."""
        r = self._call("admit", dict(model=dict(model=model["model"], digest=model.get("digest")), need_mb=need_mb, lease_ttl_s=lease_ttl_s))
        if r["admitted"]:
            self.leases[model["model"]] = r["lease_id"]
        return dict(admitted=r["admitted"], reason=r["reason"], resident=list(r["resident"]), lease_id=r.get("lease_id"), memory_available_mb=r.get("memory_available_mb"))

    def generate(self, model, system, prompt, num_ctx, max_tokens, timeout_s, identity=None):
        """`identity` is the immutable description of the logical inference (the reasoning layer supplies deliberation, packet digest, model identity, role, round, prompt version and logical
        attempt). Without one the key is derived from the content, which is still idempotent but cannot tell two deliberations over identical text apart."""
        limits = dict(num_ctx=num_ctx, max_output_tokens=max_tokens, timeout_s=timeout_s, temperature=0, seed=7)
        base = identity if identity is not None else dict(model=model["model"], digest=model.get("digest"), system=system, prompt=prompt, limits=limits)
        key = hashlib.sha256(canonical(base).encode()).hexdigest()[:40]
        now = int(self.now_ms())
        meta = dict(issued_ms=now, expires_ms=now + int((timeout_s + RESPONSE_WAIT_S) * 1000), lease_id=self.leases.get(model["model"]))
        r = self._call("generate", dict(model=dict(model=model["model"], digest=model.get("digest")), system=system, prompt=prompt, limits=limits), key=key, meta=meta)
        want = model.get("digest")
        if want and r["digest"] != want:
            raise InferenceError("DIGEST_MISMATCH", f"expected {want[:12]}, runner used {r['digest'][:12]}")
        return dict(text=r["text"], truncated=r["truncated"], input_tokens=r.get("input_tokens"), output_tokens=r.get("output_tokens"), seconds=r.get("seconds"),
                    peak_mem_mb=r.get("peak_mem_mb"))

    def resident(self):
        return list(self._call("resident")["models"])

    def resident_state(self):
        """Loaded models with who owns them: `owned_by_jev` were loaded by this runner for JEV, `leased` are under a live admission lease (someone is using them right now)."""
        r = self._call("resident")
        return dict(models=list(r["models"]), owned_by_jev=list(r.get("owned_by_jev") or []), leased=list(r.get("leased") or []))

    def release(self, model):
        out = bool(self._call("release", dict(model=dict(model=model["model"])))["released"])
        if out:
            self.leases.pop(model["model"], None)
        return out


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

    def raw_gen(prompt="y", key="conformance-key-1", **over):
        body = dict(model=dict(model=model_name, digest=state.get("digest")), system="s", prompt=prompt, limits=dict(num_ctx=2048, max_output_tokens=16, timeout_s=30, temperature=0, seed=7))
        body.update(over)
        return make_request("generate", body, key=key)

    def raw_obs(op, body=None, *, issued=None, ttl=OBSERVATION_TTL_MS):
        return make_request(op, body, observation=dict(id=uuid.uuid4().hex, issued_ms=int(time.time() * 1000) if issued is None else issued, ttl_ms=ttl))

    def c_bad_request():
        req = raw_gen(prompt="")
        try:
            resp = transport(req)
        except InferenceError as e:
            return e.kind in ("BAD_REQUEST", "PROVIDER_ERROR"), e.kind
        return resp.get("ok") is False and (resp.get("error") or {}).get("kind") == "BAD_REQUEST", resp.get("error")

    def c_idempotent():
        req = raw_gen(prompt="Reply with one JSON object and nothing else.")
        a, b = transport(req), transport(req)
        return a == b, "a retransmitted generation returned the recorded result"

    def c_provenance():
        req = raw_obs("resident")
        resp = transport(req)
        ok, problems = validate_response(resp, req)
        return ok, problems or "answered this observation, from the current moment, with the request digest and a runner id"

    def c_fresh():
        a, b = raw_obs("resident"), raw_obs("resident")
        ra, rb = transport(a), transport(b)
        ok = a["request_id"] != b["request_id"] and ra.get("request_id") == a["request_id"] and rb.get("request_id") == b["request_id"] and rb.get("observed_ms", 0) >= ra.get("observed_ms", 1)
        return ok, "two observations were answered separately, in order"

    def c_expired():
        req = raw_obs("describe", dict(model=dict(model=model_name)), issued=int(time.time() * 1000) - 600_000, ttl=1_000)
        try:
            resp = transport(req)
        except InferenceError as e:
            return e.kind in ("EXPIRED", "PROVIDER_ERROR", "PROVIDER_UNAVAILABLE"), e.kind
        return resp.get("ok") is False and (resp.get("error") or {}).get("kind") == "EXPIRED", resp.get("error")

    def c_admission():
        adm = dict(model=dict(model=model_name, digest=state.get("digest")), need_mb=64, lease_ttl_s=30)
        first = prov._call("admit", adm)
        second = prov._call("admit", adm)
        released = prov.release(dict(model=model_name))
        third = prov._call("admit", adm)
        prov.release(dict(model=model_name))
        return first["admitted"] and not second["admitted"] and released and third["admitted"], dict(first=first["reason"], second=second["reason"], third=third["reason"])
    for n, f in (("describe_installed_model", c_describe), ("describe_missing_model", c_missing), ("generate_valid_json", c_generate), ("truncation_reported", c_truncation),
                 ("digest_mismatch_refused", c_digest), ("release_confirmed", c_release), ("empty_prompt_rejected", c_bad_request), ("generation_retransmission_idempotent", c_idempotent),
                 ("observation_provenance", c_provenance), ("observations_are_fresh_and_ordered", c_fresh), ("expired_observation_refused", c_expired), ("admission_is_exclusive_and_release_frees_it", c_admission)):
        check(n, f)
    return out
