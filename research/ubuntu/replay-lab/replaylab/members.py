"""The six frozen forecast members, reproduced under a historical clock from point-in-time candles.

Fusion consumes six member probabilities for every 4h slot: `price`, `activity`, `combined` (Track B direction ML) and `structure`, `levels`, `volume_reference` (Track B structure).
Their models are trained by the production engines' own functions, loaded UNMODIFIED:
  trackb-ml/ml/engine.py       features, label, samples, cycle (fit + select), predict
  trackb-structure/structure.py describe, train, predict
What this module adds is only the glue the production workers do around those functions (ported from trackb-ml/ml/worker.py `process` and trackb-structure/worker.py `asset`, without
their SQLite and wall clock): per-bar availability slots, building labelled rows only once a label has matured, refitting after 42 newly matured rows (12 when degraded), and the
degradation rule over the latest 84 outcomes. A decision for slot i sees bars up to i and labels that matured by the cutoff, and nothing else.

Live members are read from the engines' own ledgers by Fusion; replay members are computed here. They are the same procedure on different inputs, which is exactly what Mode B parity
checks (same training digest => same probability)."""
import hashlib
import importlib.util
import json
import sys
from contextlib import contextmanager
from pathlib import Path

ML_MEMBERS = ("price", "activity", "combined")
STRUCTURE_MEMBERS = ("structure", "levels", "volume_reference")
MEMBERS = ML_MEMBERS + STRUCTURE_MEMBERS
BAR = 14_400_000
_GENERIC = ("audit", "moves", "regime", "technical", "run", "structure", "engine")


class MembersUnavailable(Exception):
    pass


@contextmanager
def _isolated(paths):
    """Import reused modules without leaving their generic names (audit, moves, run ...) behind or clobbering anyone else's."""
    saved = {n: sys.modules.pop(n) for n in _GENERIC if n in sys.modules}
    sys.path[:0] = [str(p) for p in paths]
    try:
        yield
    finally:
        for p in paths:
            try:
                sys.path.remove(str(p))
            except ValueError:
                pass
        for n in _GENERIC:
            sys.modules.pop(n, None)
        sys.modules.update(saved)


def _exec(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def canonical(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=False)


class Reused:
    """The production modules, loaded once from a Track B ML directory and a Track B structure directory."""

    def __init__(self, ml_dir, structure_dir):
        ml_dir, structure_dir = Path(ml_dir), Path(structure_dir)
        for p in (ml_dir / "ml" / "engine.py", ml_dir / "audit.py", ml_dir / "moves.py", structure_dir / "structure.py", structure_dir / "audit.py"):
            if not p.is_file():
                raise MembersUnavailable(f"{p} not found; the member engines are not available to replay")
        with _isolated([ml_dir / "ml", ml_dir]):
            self.ml_audit = _exec(ml_dir / "audit.py", "replay_reused_ml_audit")
            sys.modules["audit"] = self.ml_audit
            self.ml = _exec(ml_dir / "ml" / "engine.py", "replay_reused_ml_engine")
        with _isolated([structure_dir]):
            self.st_audit = _exec(structure_dir / "audit.py", "replay_reused_structure_audit")
            sys.modules["audit"] = self.st_audit
            self.st = _exec(structure_dir / "structure.py", "replay_reused_structure")
        if self.ml_audit.BAR != BAR or self.st_audit.BAR != BAR:
            raise MembersUnavailable("the member engines no longer use 4h bars")
        self.delay = self.ml_audit.DELAY
        if self.st_audit.DELAY != self.delay:
            raise MembersUnavailable("the two member engines disagree about the availability delay")
        self.versions = dict(ml_engine=hashlib.sha256((ml_dir / "ml" / "engine.py").read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:16],
                             ml_design=hashlib.sha256((ml_dir / "ml" / "design.json").read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:16],
                             structure=hashlib.sha256((structure_dir / "structure.py").read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:16])


def _window(data, i, n, deadline):
    entries = [data.get(j) for j in range(i - n + 1, i + 1)]
    if all(entries) and all(t <= deadline for b, t in entries):
        return [b for b, t in entries]


class _AssetState:
    """Everything one asset's members have learned so far. Rows are only ever appended, in index order, once their label has matured."""

    def __init__(self):
        self.ml_next = None             # first bar index not yet turned into an ML row
        self.ml_rows = []               # (i, x, y)
        self.ml_model = None
        self.ml_version = 0
        self.ml_forecasts = {}          # slot -> (choice, probs)
        self.ml_outcomes = {}           # slot -> {key: squared error}
        self.st_next = None
        self.st_rows = {k: [] for k in STRUCTURE_MEMBERS}
        self.st_models = {k: None for k in STRUCTURE_MEMBERS}
        self.st_version = {k: 0 for k in STRUCTURE_MEMBERS}
        self.cand = {}                  # slot -> {'ml': {candidates, choice}, 'structure': {member: {candidates, selected}}}: the full candidate sets behind the six probabilities (for the forecast configurations)


class MemberProvider:
    def __init__(self, reused):
        self.r = reused
        self.state = {}

    # ---- helpers ------------------------------------------------------------------------------------------------------------------
    @staticmethod
    def _data(bars, Bar):
        """{index: (Bar, availability slot)}; a bar is usable from the slot after its own close (the 30 minute delay never crosses a slot)."""
        return {b["open_ms"] // BAR: (Bar(b["open_ms"], b["o"], b["h"], b["l"], b["c"], b["v"], b["n"]), b["open_ms"] // BAR + 1) for b in bars}

    def _degraded(self, s):
        """trackb-ml/ml/worker.py settle(): the 84 most recent scored forecasts; mean excess squared error over the base frequency model above 0.02."""
        base = self.r.ml.BASE
        done = sorted(s.ml_outcomes, reverse=True)[:84]
        errors = [s.ml_outcomes[i][s.ml_forecasts[i][0]] - s.ml_outcomes[i][base] for i in done]
        return len(errors) == 84 and sum(errors) / len(errors) > 0.02

    # ---- ML members ---------------------------------------------------------------------------------------------------------------
    def _ml(self, s, d, cut, slot):
        ml = self.r.ml
        # `ml.samples(d, cut)` yields every index with label and features and i + 4 <= cut; here the same test is applied only to indices that have newly matured
        start = min(d) if s.ml_next is None else s.ml_next
        for i in range(start, cut - 3):
            if i in d:
                y = ml.label(d, i)
                x = ml.features(d, i) if y is not None else None
                if y is not None and x:
                    s.ml_rows.append((i, x, y))
        s.ml_next = max(start, cut - 3)
        for i, (choice, probs) in s.ml_forecasts.items():
            if i + 4 <= cut and i not in s.ml_outcomes:
                y = ml.label(d, i)
                if y is not None:
                    s.ml_outcomes[i] = {k: (q - y) ** 2 for k, q in probs.items()}
        degraded = self._degraded(s)
        due = 12 if degraded else 42
        refit = s.ml_model is None or sum(r[0] > s.ml_model["last"] for r in s.ml_rows[-due - 1:]) >= due
        if refit:
            model = ml.cycle(s.ml_rows, degraded)             # ValueError('Insufficient fold') until a year of matured rows exists
            model["training_digest"] = hashlib.sha256(canonical([[i, x, y] for i, x, y in s.ml_rows]).encode()).hexdigest()
            s.ml_model = model
            s.ml_version += 1
        choice = ml.BASE if degraded else s.ml_model["selected"]
        x = ml.features(d, slot)
        if not x:
            raise ValueError("missing or late ML features")
        probs = ml.predict(s.ml_model["models"], x)
        s.ml_forecasts[slot] = (choice, probs)
        s.cand.setdefault(slot, {})["ml"] = dict(candidates={k: float(v) for k, v in probs.items()}, choice=choice)
        return ({k: float(probs[k]) for k in ML_MEMBERS},
                dict(version=s.ml_version, choice=choice, degraded=degraded, refit=refit, training_digest=s.ml_model["training_digest"], rows=len(s.ml_rows)))

    # ---- structure members --------------------------------------------------------------------------------------------------------
    def _structure(self, s, d, cut, slot):
        st = self.r.st
        start = min(d) if s.st_next is None else s.st_next
        for i in range(start, cut - 3):                        # i + 4 <= cut: the label has matured
            w = _window(d, i, 48, i + 1) if i in d else None
            if not w:
                continue
            x = st.describe(w)
            outcome = self._truth(d, i, x, cut)
            if outcome is None:
                continue
            for k in STRUCTURE_MEMBERS:
                s.st_rows[k].append((i, x["direction"], *x["groups"][k], outcome[0]))
        s.st_next = max(start, cut - 3)
        w = _window(d, cut - 1, 48, cut)
        if not w:
            raise ValueError("missing or late structure window")
        current = st.describe(w)
        out, info = {}, {}
        for k in STRUCTURE_MEMBERS:
            rows = s.st_rows[k]
            if s.st_models[k] is None or sum(r[0] > s.st_models[k]["last"] for r in rows[-43:]) >= 42:
                model = st.train(rows, k)                      # ValueError('Insufficient history') until a year of rows exists
                model["digest"] = hashlib.sha256(canonical(rows).encode()).hexdigest()
                s.st_models[k] = model
                s.st_version[k] += 1
            p = st.predict(s.st_models[k]["model"], current["direction"], *current["groups"][k], False)
            out[k] = float(p["detailed"])
            s.cand.setdefault(slot, {}).setdefault("structure", {})[k] = dict(candidates={c: float(v) for c, v in p.items()}, selected=s.st_models[k]["selected"])
            info[k] = dict(version=s.st_version[k], selected=s.st_models[k]["selected"], digest=s.st_models[k]["digest"], rows=len(rows))
        return out, info

    def _truth(self, data, i, context, cut):
        """trackb-structure/worker.py truth(): (next-bar direction, did the state change), known only once bar i+3 is closed and available."""
        if cut < i + 4:
            return None
        bars = _window(data, i + 3, 43, i + 4)
        if bars:
            st = self.r.st
            return int(bars[-1].c > bars[-2].o), int(st.state(st.normalized(bars)) != context["state"])

    # ---- public -------------------------------------------------------------------------------------------------------------------
    def forecast(self, pit, asset, slot):
        """Six member probabilities for `slot` using only what `pit` may read. Returns dict(status, p|None, issued_ms, members, versions, detail)."""
        bars = pit.candles(asset, "4h")
        out = dict(asset=asset, slot=slot, p=None, status="OK", detail=None, versions=dict(self.r.versions), members={})
        if not bars or bars[-1]["open_ms"] // BAR != slot:
            out.update(status="STALE_OR_MISSING_CANDLE", detail="the newest available closed 4h candle is not the slot's own")
            return out
        cut = slot + 1
        out["issued_ms"] = cut * BAR + self.r.delay
        out["training_cutoff_ms"] = cut * BAR
        s = self.state.setdefault(asset, _AssetState())
        p = {}
        for name, call, data in (("ml", self._ml, self._data(bars, self.r.ml_audit.Bar)), ("structure", self._structure, self._data(bars, self.r.st_audit.Bar))):
            try:
                values, info = call(s, data, cut, slot)
                p.update(values)
                out["members"][name] = info
            except IndexError:
                # the engine's own fold slicing runs off the end of a short history (production never reaches it: it is warm before it forecasts)
                out["members"][name] = dict(status="UNAVAILABLE", reason="Insufficient history for the engine's walk-forward folds")
            except ValueError as e:
                out["members"][name] = dict(status="UNAVAILABLE", reason=str(e))
        if all(m in p for m in MEMBERS):
            out["p"] = {m: p[m] for m in MEMBERS}
            out["candidates"] = s.cand.get(slot)
            for old in [x for x in s.cand if x < slot - 400]:
                del s.cand[old]
        else:
            out.update(status="MEMBERS_UNAVAILABLE", detail="; ".join(f"{k}: {v.get('reason')}" for k, v in out["members"].items() if v.get("status") == "UNAVAILABLE"))
            out["partial"] = p
        return out
