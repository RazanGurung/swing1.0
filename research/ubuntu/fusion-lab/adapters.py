"""Decision-time inputs from the five sibling engines and the knowledge layer, read ONLY from their published, atomic, read-only snapshots.

Every adapter returns an `Input` whose `status` says exactly what happened: AVAILABLE, MISSING, STALE, INVALID, FUTURE_DATED, MISMATCH, FALLBACK_REQUIRED or UNKNOWN_REGIME.
Nothing here guesses: a missing, stale, corrupt, future-dated or mismatched input is reported and the caller records an explicit fallback. An engine that only exports
retrospective analytics gives no decision-time recommendation and is reported as such (never presented as a prospective recommendation)."""
import datetime as dt
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from configuration import MAX_LEVERAGE, LeverageError, check_leverage

MAX_BYTES = 8 * 1024 * 1024
FUTURE_SKEW_MS = 300_000
AVAILABLE, MISSING, STALE, INVALID, FUTURE, MISMATCH, FALLBACK, UNKNOWN_REGIME = ("AVAILABLE", "MISSING", "STALE", "INVALID", "FUTURE_DATED", "MISMATCH", "FALLBACK_REQUIRED", "UNKNOWN_REGIME")


@dataclass
class Input:
    engine: str
    status: str
    reason: str = ""
    generated_ms: int = None
    snapshot_id: str = None
    data: dict = field(default_factory=dict)

    @property
    def ok(self):
        return self.status == AVAILABLE

    def row(self):
        return dict(engine=self.engine, status=self.status, detail=self.reason, generated_ms=self.generated_ms, snapshot_id=self.snapshot_id)


def parse_iso(s):
    try:
        return int(dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp() * 1000)
    except (TypeError, ValueError):
        return None


def read_envelope(path, now, max_age_ms, engine):
    """Validate one published document. Returns (Input-with-data or failure Input)."""
    p = Path(path)
    try:
        if p.stat().st_size > MAX_BYTES:
            return Input(engine, INVALID, f"{p.name} larger than {MAX_BYTES} bytes")
        raw = p.read_bytes()
    except FileNotFoundError:
        return Input(engine, MISSING, f"{p.name} not published")
    except OSError as e:
        return Input(engine, MISSING, f"{p.name} unreadable: {type(e).__name__}")
    try:
        doc = json.loads(raw)
    except ValueError:
        return Input(engine, INVALID, f"{p.name} is not valid JSON")
    if not isinstance(doc, dict) or doc.get("schema_version") != 1:
        return Input(engine, INVALID, f"{p.name} has an unsupported schema")
    gen = parse_iso(doc.get("generated_at"))
    if gen is None:
        return Input(engine, INVALID, f"{p.name} has no valid generated_at")
    if gen > now + FUTURE_SKEW_MS:
        return Input(engine, FUTURE, f"{p.name} is dated after the decision time", generated_ms=gen)
    if now - gen > max_age_ms:
        return Input(engine, STALE, f"{p.name} is {(now - gen) // 60000} minutes old", generated_ms=gen, snapshot_id=doc.get("snapshot_id"))
    exp = parse_iso(doc.get("expires_at")) if doc.get("expires_at") else None
    if exp is not None and now > exp + FUTURE_SKEW_MS:
        return Input(engine, STALE, f"{p.name} expired", generated_ms=gen, snapshot_id=doc.get("snapshot_id"))
    mode = str(doc.get("mode", "SHADOW_ONLY"))
    if "SHADOW" not in mode.upper() and "PAPER" not in mode.upper():
        return Input(engine, INVALID, f"{p.name} is not a shadow/paper publication")
    if doc.get("production_activation") not in (None, False):
        return Input(engine, INVALID, f"{p.name} claims production activation")
    return Input(engine, AVAILABLE, "", generated_ms=gen, snapshot_id=doc.get("snapshot_id"), data=doc.get("data") if "data" in doc else {"items": doc.get("items")})


def manifest_ok(directory, now, max_age_ms, engine):
    return read_envelope(Path(directory) / "manifest.json", now, max_age_ms, engine)


# ---- regime ---------------------------------------------------------------
class Regime:
    """`regime-v1` labels. A label is usable at t only if start <= t and available <= t and it is not older than the file's 12 h freshness. 'unknown' is an
    abstention: it is returned as such and is NEVER treated as sideways or as an older label."""
    MAX_LABEL_AGE_MS = 12 * 3_600_000

    def __init__(self, directory):
        self.dir = Path(directory)

    def at(self, asset, t, now, max_age_ms):
        inp = read_envelope(self.dir / "labels.json", now, max_age_ms, "regime")
        if not inp.ok:
            return inp
        try:
            labels = inp.data["assets"][asset]["labels"]
            known = set(inp.data["taxonomy"]["regimes"])
        except (KeyError, TypeError):
            return Input("regime", INVALID, "labels.json has no label list for the asset", generated_ms=inp.generated_ms)
        best = None
        for L in labels:
            try:
                s, a, r = int(L["start_ms"]), int(L["available_ms"]), str(L["regime"])
            except (KeyError, TypeError, ValueError):
                continue
            if a < s or r not in known:
                continue                              # a label that claims to exist before it could be classified is rejected, never repaired
            if s <= t and a <= t and (best is None or s > best[0]):
                best = (s, a, r)
        if best is None:
            return Input("regime", MISSING, "no label was available at decision time", generated_ms=inp.generated_ms, snapshot_id=inp.snapshot_id)
        if t - best[1] > self.MAX_LABEL_AGE_MS:
            return Input("regime", STALE, f"newest label is {(t - best[1]) // 3_600_000} h old", generated_ms=inp.generated_ms, snapshot_id=inp.snapshot_id)
        if best[2] == "unknown":
            return Input("regime", UNKNOWN_REGIME, "the regime engine abstained (unknown)", generated_ms=inp.generated_ms, snapshot_id=inp.snapshot_id, data=dict(regime=None, label_start=best[0]))
        return Input("regime", AVAILABLE, "", generated_ms=inp.generated_ms, snapshot_id=inp.snapshot_id, data=dict(regime=best[2], label_start=best[0], available_ms=best[1]))


# ---- weighting ------------------------------------------------------------
def weighting_input(directory, asset, slot, now, max_age_ms, members):
    inp = read_envelope(Path(directory) / "integration" / "central-weighting-shadow.json", now, max_age_ms, "weighting")
    if not inp.ok:
        return inp
    entry = ((inp.data or {}).get("entries") or {}).get(asset)
    if not entry:
        return Input("weighting", MISSING, "the weighting champion published no entry for this asset", generated_ms=inp.generated_ms, snapshot_id=inp.snapshot_id)
    if entry.get("decision_identity") != f"{asset}:{slot}":
        return Input("weighting", MISMATCH, f"entry is for {entry.get('decision_identity')}, not {asset}:{slot}", generated_ms=inp.generated_ms, snapshot_id=inp.snapshot_id)
    if entry.get("evidence_status") != "PROSPECTIVE_TESTING":
        return Input("weighting", INVALID, "entry is not prospective evidence", generated_ms=inp.generated_ms, snapshot_id=inp.snapshot_id)
    if entry.get("fallback_required"):
        return Input("weighting", FALLBACK, "the weighting engine itself required its fallback", generated_ms=inp.generated_ms, snapshot_id=inp.snapshot_id)
    w = entry.get("weights")
    p = entry.get("combined_probability")
    if not isinstance(w, dict) or not isinstance(p, (int, float)) or isinstance(p, bool) or not 0 <= p <= 1:
        return Input("weighting", INVALID, "malformed weights or probability", generated_ms=inp.generated_ms, snapshot_id=inp.snapshot_id)
    clean = {}
    for m in members:
        v = w.get(m)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0 or v != v or v == float("inf"):
            return Input("weighting", INVALID, f"weight for {m} is missing or invalid", generated_ms=inp.generated_ms, snapshot_id=inp.snapshot_id)
        clean[m] = float(v)
    if sum(clean.values()) <= 0:
        return Input("weighting", INVALID, "weights sum to zero", generated_ms=inp.generated_ms, snapshot_id=inp.snapshot_id)
    return Input("weighting", AVAILABLE, "", generated_ms=inp.generated_ms, snapshot_id=inp.snapshot_id, data=dict(weights=clean, policy_id=entry.get("policy_id"), p=float(p)))


# ---- risk -----------------------------------------------------------------
def risk_input(directory, asset, target_ms, now, max_age_ms):
    inp = read_envelope(Path(directory) / "integration" / "central-risk-shadow.json", now, max_age_ms, "risk")
    if not inp.ok:
        return inp
    for d in (inp.data or {}).get("decisions") or []:
        if d.get("asset") != asset:
            continue
        if parse_iso(d.get("target_open")) != target_ms:
            return Input("risk", MISMATCH, "the risk engine's newest decision is for another target", generated_ms=inp.generated_ms, snapshot_id=inp.snapshot_id)
        try:
            lev = check_leverage(d.get("recommended_leverage"))
            feasible = check_leverage(d.get("maximum_feasible_leverage"))
        except LeverageError as e:
            return Input("risk", INVALID, f"leverage rejected: {e}", generated_ms=inp.generated_ms, snapshot_id=inp.snapshot_id)
        if d.get("evidence_status") not in ("PROSPECTIVE_TESTING", "PROSPECTIVE"):
            return Input("risk", INVALID, "risk decision is reconstructed, not prospective", generated_ms=inp.generated_ms, snapshot_id=inp.snapshot_id)
        return Input("risk", AVAILABLE, "", generated_ms=inp.generated_ms, snapshot_id=inp.snapshot_id,
                     data=dict(decision=d.get("decision"), recommended_leverage=lev, maximum_feasible_leverage=feasible, risk_budget_usd=d.get("risk_budget_usd"), policy_id=d.get("policy_id")))
    return Input("risk", MISSING, "the risk engine published nothing for this asset", generated_ms=inp.generated_ms, snapshot_id=inp.snapshot_id)


# ---- execution ------------------------------------------------------------
EXEC_ENTRIES = ("immediate", "delay", "reduced", "staged", "skip")


def execution_input(directory, asset, target_ms, now, max_age_ms):
    inp = read_envelope(Path(directory) / "integration" / "central-execution-shadow.json", now, max_age_ms, "execution")
    if not inp.ok:
        return inp
    for d in (inp.data or {}).get("decisions") or []:
        if d.get("asset") != asset:
            continue
        if f"{asset}-{target_ms}" not in str(d.get("evidence_ref", "")):
            return Input("execution", MISMATCH, "the execution engine's newest plan is for another opportunity", generated_ms=inp.generated_ms, snapshot_id=inp.snapshot_id)
        try:
            lev = check_leverage(d.get("leverage"))
        except LeverageError as e:
            return Input("execution", INVALID, f"leverage rejected: {e}", generated_ms=inp.generated_ms, snapshot_id=inp.snapshot_id)
        if d.get("evidence_status") not in ("PROSPECTIVE_TESTING", "PROSPECTIVE"):
            return Input("execution", INVALID, "execution plan is reconstructed, not prospective", generated_ms=inp.generated_ms, snapshot_id=inp.snapshot_id)
        return Input("execution", AVAILABLE, "", generated_ms=inp.generated_ms, snapshot_id=inp.snapshot_id,
                     data=dict(entry_action=d.get("entry_action"), entry_policy=d.get("entry_policy"), exit_policy=d.get("exit_policy"), leverage=lev, risk_source=d.get("risk_policy")))
    return Input("execution", MISSING, "the execution engine published nothing for this asset", generated_ms=inp.generated_ms, snapshot_id=inp.snapshot_id)


# ---- rehabilitation -------------------------------------------------------
def _tokens(s):
    return set(re.split(r"[_:\-/ .]+", str(s).lower()))


def rehab_levels(directory, asset, members, now, max_age_ms, proto):
    """Eligibility level per member, from the rehabilitation engine's own published classification. Unknown models are UNAVAILABLE (neutral, recorded)."""
    inp = read_envelope(Path(directory) / "models.json", now, max_age_ms, "rehabilitation")
    mapping = proto["rehabilitation_levels"]["classification_map"]
    if not inp.ok:
        return inp, {m: "UNAVAILABLE" for m in members}
    items = (inp.data or {}).get("items") or []
    out = {}
    for m in members:
        level = "UNAVAILABLE"
        for it in items:
            if not isinstance(it, dict):
                continue
            if it.get("asset", asset) != asset:
                continue
            # Do not join adjusted, transition or other models on a partial token.
            key = str(it.get("id","")).lower()
            exact = (f"ml-direction-{asset.lower()}:{m}" if m in ("price","activity","combined")
                     else f"analytical-{m.replace('_','-')}-{asset.lower()}")
            if key in (exact, f"{m}_{asset.lower()}"):
                level = mapping.get(str(it.get("classification")), "UNAVAILABLE")
                # a successful, prospectively reviewed rehabilitation of THIS model raises the level; nothing else does
                if str(it.get("cycle_outcome")) == "REHABILITATION_SUCCESSFUL" and level != "REJECTED":
                    level = "PROSPECTIVELY_VALIDATED"
                break
        out[m] = level
    return inp, out


# ---- knowledge (validated hypotheses) -----------------------------------
def knowledge_input(policy_file, asset, slot, action, now, bar_ms):
    """The same fail-open contract Central uses (a missing, stale or invalid permission never vetoes). Only an ACTIVE, qualified, enabled rule can veto;
    SHADOW rules are informational. Hypotheses and backtests are not in this file at all."""
    try:
        p = json.loads(Path(policy_file).read_text())
    except (OSError, ValueError):
        return Input("knowledge", MISSING, "knowledge policy not published")
    try:
        if p["version"] != 1 or not 0 <= now - p["at"] <= 150_000 or not 0 <= now - p["validation_at"] <= 720_000:
            return Input("knowledge", STALE, "knowledge policy is stale")
        signals = p["signals"]
    except (KeyError, TypeError):
        return Input("knowledge", INVALID, "malformed knowledge policy")
    target = (slot + 2) * bar_ms
    if action not in ("long", "short") or not (target - bar_ms <= now < target + 300_000):
        return Input("knowledge", AVAILABLE, "", data=dict(active=[], shadow=[]))
    active, shadow = [], []
    for x in signals.get(f"{asset}:{slot}", []):
        try:
            if not (x["opposes"] == action and x["since"] < slot * bar_ms and x["detected"] <= now and x["qualified"] is True):
                continue
            if x["state"] == "active" and x["count"] >= 24 and x["passed"] is True and x["enabled"] < slot * bar_ms:
                active.append(dict(test=x["test"], key=x["key"]))
            elif x["state"] == "shadow":
                shadow.append(dict(test=x["test"], key=x["key"]))
        except (KeyError, TypeError):
            continue
    return Input("knowledge", AVAILABLE, "", data=dict(active=active, shadow=shadow))


def gather(paths, proto, asset, slot, target_ms, now):
    """All engine inputs for one (asset, slot) at decision time `now`. Never raises."""
    age = proto["decision"]["engine_input_max_age_ms"]
    members = proto["decision"]["model_members"]
    out = {}
    try:
        out["regime"] = Regime(paths.engine_dirs["regime"]).at(asset, now, now, age)
    except Exception as e:                                   # an adapter failure is an input failure, never a crash
        out["regime"] = Input("regime", INVALID, f"adapter error {type(e).__name__}")
    for name, fn in (("weighting", lambda: weighting_input(paths.engine_dirs["weighting"], asset, slot, now, age, members)),
                     ("risk", lambda: risk_input(paths.engine_dirs["risk"], asset, target_ms, now, age)),
                     ("execution", lambda: execution_input(paths.engine_dirs["execution"], asset, target_ms, now, age))):
        try:
            out[name] = fn()
        except Exception as e:
            out[name] = Input(name, INVALID, f"adapter error {type(e).__name__}")
    try:
        inp, levels = rehab_levels(paths.engine_dirs["rehabilitation"], asset, members, now, age, proto)
        inp.data = dict(levels=levels)
        out["rehabilitation"] = inp if inp.status != AVAILABLE else Input("rehabilitation", AVAILABLE, "", inp.generated_ms, inp.snapshot_id, dict(levels=levels))
        out["rehabilitation"].data = dict(levels=levels)
    except Exception as e:
        out["rehabilitation"] = Input("rehabilitation", INVALID, f"adapter error {type(e).__name__}", data=dict(levels={m: "UNAVAILABLE" for m in members}))
    return out
