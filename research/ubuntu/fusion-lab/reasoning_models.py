"""Interchangeable reasoning models: declarative configuration, versioned identity, a provider contract and resource-aware admission.

DISABLED and SHADOW_ONLY by default. Nothing here calls a model unless the configuration enables it AND a provider is passed in explicitly; importing this module performs no I/O.
A model's identity is `id@digest`. A changed digest is a different identity with no inherited trust. Limits can only be tightened from the defaults, never raised: the defaults are
the ceiling until Codex verifies Ubuntu and changes them deliberately in code.

Providers: only `ollama` (loopback endpoints only) and `fake` (deterministic, for tests). Any other provider is refused; external services are not supported by this build.
This module has no network capability: the only network-capable code is `reasoning_providers/ollama.py`, deliberately outside the Fusion engine modules (see the static safety tests)."""
import hashlib
import json
import re

CONFIG_SCHEMA = "reasoning-config-v1"
MODES = ("SHADOW_ONLY",)                 # no mode permits influencing a decision in this build
ROLES = ("analyst", "critic", "investigator")
ALLOWED_PROVIDERS = ("ollama", "fake")
LOOPBACK = re.compile(r"^http://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?/?$")
CEILING = dict(max_concurrent_inferences=1, max_participating_models=3, max_independent_rounds=1, max_additional_challenges=1, max_total_inferences=4, max_retries_per_inference=1,
               max_deliberations_per_cycle=1, max_total_wall_seconds=600, max_inference_seconds=150, max_input_tokens=2048, max_output_tokens=384, max_queue_depth=20, max_parallel_experiments=1)
RESERVE_MEM_MB = 600                     # kept free for everything else on the host
MEM_FACTOR = 1.25                        # heuristic: resident memory of a CPU model is about 1.25x its installed size plus context. A measurement, not a guarantee.
DEFAULT_CONFIG = dict(
    schema=CONFIG_SCHEMA, enabled=False, mode="SHADOW_ONLY", provider="ollama", endpoint="http://127.0.0.1:11434", execution="sequential", limits=dict(CEILING),
    models=[dict(id="qwen35_4b", model="qwen3.5:4b", family="qwen", preferred_role="analyst", enabled=True, digest=None, size_mb=3300, num_ctx=4096),
            dict(id="phi4_mini", model="phi4-mini:3.8b", family="phi", preferred_role="critic", enabled=True, digest=None, size_mb=2500, num_ctx=4096),
            dict(id="qwen35_2b", model="qwen3.5:2b", family="qwen", preferred_role="investigator", enabled=True, digest=None, size_mb=2700, num_ctx=4096)])


class ConfigError(ValueError):
    pass


def canonical(o):
    return json.dumps(o, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha(o):
    return hashlib.sha256((o if isinstance(o, bytes) else canonical(o).encode())).hexdigest()


def check_config(cfg):
    """Raise ConfigError for anything unsafe; never repairs. Returns the config."""
    if not isinstance(cfg, dict) or cfg.get("schema") != CONFIG_SCHEMA:
        raise ConfigError("unsupported reasoning configuration schema")
    if cfg.get("mode") not in MODES:
        raise ConfigError(f"mode must be one of {MODES}: this build cannot let a model influence a decision")
    if cfg.get("provider") not in ALLOWED_PROVIDERS:
        raise ConfigError(f"provider {cfg.get('provider')!r} is not supported; external providers are disabled")
    if cfg["provider"] == "ollama" and not LOOPBACK.match(str(cfg.get("endpoint", ""))):
        raise ConfigError("the ollama endpoint must be a loopback address")
    if cfg.get("execution") != "sequential":
        raise ConfigError("execution must be sequential")
    lim = cfg.get("limits") or {}
    for k, ceil in CEILING.items():
        v = lim.get(k)
        if not isinstance(v, int) or isinstance(v, bool) or v < 1 or v > ceil:
            raise ConfigError(f"limit {k} must be an integer in 1..{ceil} (limits can be tightened, never raised)")
    if lim["max_concurrent_inferences"] != 1:
        raise ConfigError("max_concurrent_inferences must be 1")
    seen = set()
    for m in cfg.get("models") or []:
        if not re.fullmatch(r"[a-z0-9_]{1,40}", str(m.get("id", ""))) or m["id"] in seen:
            raise ConfigError(f"invalid or duplicate model id {m.get('id')!r}")
        seen.add(m["id"])
        if m.get("preferred_role") not in ROLES:
            raise ConfigError(f"{m['id']}: preferred_role must be one of {ROLES}")
        if not isinstance(m.get("model"), str) or not m["model"] or not isinstance(m.get("family"), str):
            raise ConfigError(f"{m['id']}: model and family are required")
        for k in ("size_mb", "num_ctx"):
            if not isinstance(m.get(k), int) or m[k] < 1:
                raise ConfigError(f"{m['id']}: {k} must be a positive integer")
        if m["num_ctx"] < lim["max_input_tokens"] + lim["max_output_tokens"] + 256:
            raise ConfigError(f"{m['id']}: num_ctx too small for the input, output and provider overhead")
        if not isinstance(m.get("enabled"), bool):
            raise ConfigError(f"{m['id']}: enabled must be a boolean")
    return cfg


def config_digest(cfg):
    """Digest of everything that changes behaviour. Digests are runtime facts, so they are excluded: they enter through `model_key`."""
    c = json.loads(canonical(cfg))
    for m in c["models"]:
        m.pop("digest", None)
    return sha(c)


def model_key(model_id, digest):
    return f"{model_id}@{digest}"


def roster(cfg, provider):
    """The models that exist and are enabled right now, each with its resolved identity. Missing or erroring models are reported with a reason, never skipped silently.
    Returns (usable, unavailable)."""
    check_config(cfg)
    usable, unavailable = [], {}
    if not cfg["enabled"]:
        return usable, {m["id"]: "REASONING_DISABLED" for m in cfg["models"]}
    for m in cfg["models"]:
        if not m["enabled"]:
            unavailable[m["id"]] = "MODEL_DISABLED"
            continue
        try:
            d = provider.describe(m["model"])
        except Exception as e:                       # a provider failure is an availability fact, not a crash
            unavailable[m["id"]] = f"PROVIDER_ERROR:{type(e).__name__}"
            continue
        if not d or not d.get("available") or not d.get("digest"):
            unavailable[m["id"]] = "MODEL_NOT_INSTALLED" if d and not d.get("available") else "DIGEST_UNKNOWN"
            continue
        if m.get("digest") and m["digest"] != d["digest"]:
            pass                                      # a different installed digest is allowed: it simply becomes a new identity below
        usable.append(dict(m, digest=d["digest"], model_key=model_key(m["id"], d["digest"]), role=m["preferred_role"]))
    return usable[: cfg["limits"]["max_participating_models"]], unavailable


# ---- resource-aware admission -------------------------------------------------------------------------------------------------------------------------------------
def admit(model, sample, limits, now_ms, deadline_ms=None, critical_busy=False, other_resident=(), wall_left_s=None):
    """(ok, status). `sample` is a dict from the host (free_mem_mb, swap_used_mb, loadavg, cpus); every value may be None (unknown). Unknown is treated as insufficient for the checks
    that need it, because admitting on a guess is the unsafe direction. A client-side limit does not constrain a separate Ollama server, so this checks the host, not the caller."""
    if critical_busy:
        return False, "DEFERRED_CRITICAL_WORKLOAD"
    if other_resident:
        return False, "DEFERRED_CRITICAL_WORKLOAD"   # another model is resident (possibly another worker's): never unload or coexist
    need_s = limits["max_inference_seconds"]
    if wall_left_s is not None and wall_left_s < need_s:
        return False, "DEFERRED_DEADLINE"
    if deadline_ms is not None and now_ms + need_s * 1000 > deadline_ms:
        return False, "DEFERRED_DEADLINE"
    free, load, cpus, swap = sample.get("free_mem_mb"), sample.get("loadavg"), sample.get("cpus") or 1, sample.get("swap_used_mb")
    if free is None or free < model["size_mb"] * MEM_FACTOR + RESERVE_MEM_MB:
        return False, "DEFERRED_RESOURCE_PRESSURE"
    if load is not None and load > 0.75 * cpus:
        return False, "DEFERRED_RESOURCE_PRESSURE"
    if swap is not None and swap > 512:
        return False, "DEFERRED_RESOURCE_PRESSURE"
    return True, "ADMITTED"


# ---- providers ----------------------------------------------------------------------------------------------------------------------------------------------------
class InferenceError(Exception):
    def __init__(self, kind, detail=""):
        super().__init__(f"{kind}: {detail}")
        self.kind, self.detail = kind, detail


class FakeProvider:
    """Deterministic provider for tests. `script(model, call_index, prompt)` returns text or a dict(text=, truncated=, input_tokens=, output_tokens=) or raises InferenceError.
    `installed` maps model name -> digest. `resident_models` is what `resident()` reports. `release_confirms` False simulates a model that does not unload."""
    name = "fake"

    def __init__(self, installed, script, resident_models=(), release_confirms=True):
        self.installed, self.script, self.resident_models, self.release_confirms = dict(installed), script, list(resident_models), release_confirms
        self.calls, self.releases, self.loaded, self.max_loaded = [], [], set(), 0

    def describe(self, model):
        d = self.installed.get(model)
        return dict(available=d is not None, digest=d)

    def generate(self, model, system, prompt, num_ctx, max_tokens, timeout_s):
        self.loaded.add(model["model"])
        self.max_loaded = max(self.max_loaded, len(self.loaded))
        self.calls.append(dict(model=model["model"], prompt=prompt, system=system, num_ctx=num_ctx, max_tokens=max_tokens, timeout_s=timeout_s))
        out = self.script(model["model"], len(self.calls) - 1, prompt)
        if isinstance(out, str):
            out = dict(text=out)
        out.setdefault("truncated", False)
        out.setdefault("input_tokens", max(1, len(prompt) // 4))
        out.setdefault("output_tokens", max(1, len(out["text"]) // 4))
        out.setdefault("seconds", 1.0)
        return out

    def release(self, model):
        self.releases.append(model["model"])
        if self.release_confirms:
            self.loaded.discard(model["model"])
        return self.release_confirms

    def resident(self):
        return list(self.resident_models) + sorted(self.loaded)
