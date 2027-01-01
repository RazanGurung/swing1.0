"""The seven forecast configurations a model-selection question may ask the historical replay to compare. Each turns the SAME recorded candidate sets of the six members into six member probabilities for
Fusion's unchanged pipeline, using only information available at the forecast time. None selects a winner: the replay reports each configuration next to the incumbent, and a comparison on the
population that raised the question is selection-exposed.

  RAW_MEMBERS                      the incumbent: the raw probabilities Fusion consumes today
  SELECTED_FORECASTS               every family's independently selected forecast (the engines' own recorded choice)
  BASELINES_ONLY                   the declared frequency baselines only (the reference that carries no model skill)
  SELECTED_ML_DETAILED_STRUCTURE   the ML engine's selected forecast, the structure engines' detailed forecast
  RAW_ML_SELECTED_STRUCTURE        the ML engine's raw forecasts, the structure engines' selected forecast
  RELIABILITY_CONDITIONED          a member's raw forecast only while its trailing matured Brier score beats its own baseline's (insufficient evidence means the baseline is used)
  INCREMENTAL_CONTRIBUTION_WEIGHTED  all six members carry one ensemble forecast weighted by each member's trailing marginal Brier reduction (equal weights without evidence); Fusion's
                                   disagreement penalty is therefore inactive in this configuration, a property of the comparison and reported as such

A configuration that cannot be built (no candidate sets recorded for the slot) yields no forecast; it never falls back to the raw members silently."""
import copy

B = 14_400_000
ML = ("price", "activity", "combined")
STRUCTURE = ("structure", "levels", "volume_reference")
MEMBERS = ML + STRUCTURE
BASELINE = "frequency"
CONFIGURATIONS = ("RAW_MEMBERS", "SELECTED_FORECASTS", "BASELINES_ONLY", "SELECTED_ML_DETAILED_STRUCTURE", "RAW_ML_SELECTED_STRUCTURE", "RELIABILITY_CONDITIONED", "INCREMENTAL_CONTRIBUTION_WEIGHTED")
WINDOW, MIN_MATURED = 168, 84


class Shared:
    """One base provider, asked once per (asset, slot), shared by every configuration of one comparison so the expensive member models are trained once."""

    def __init__(self, base):
        self.base, self.memo = base, {}

    def forecast(self, pit, asset, slot):
        key = (asset, slot)
        if key not in self.memo:
            self.memo[key] = self.base.forecast(pit, asset, slot)
        return copy.deepcopy(self.memo[key])


def _sets(full):
    """(raw, selected, baseline) member dicts from one recorded forecast, or None when the candidate sets are not recorded."""
    c = full.get("candidates")
    if not c or "ml" not in c or "structure" not in c or set(c["structure"]) != set(STRUCTURE):
        return None
    ml = c["ml"]
    raw = dict(full["p"])
    sel = {m: ml["candidates"][ml["choice"]] for m in ML}
    base = {m: ml["candidates"][BASELINE] for m in ML}
    for k in STRUCTURE:
        s = c["structure"][k]
        sel[k] = s["candidates"][s["selected"]]
        base[k] = s["candidates"][BASELINE]
    return raw, sel, base


def outcome(bars, slot):
    """The label the members are trained and scored on (trackb-ml `label`): the 4h bar two slots later closes above its open. None until both bars are available."""
    by = {b["open_ms"] // B: b for b in bars}
    a, b = by.get(slot + 2), by.get(slot + 3)
    return None if a is None or b is None else int(b["c"] > a["o"])


class Variant:
    def __init__(self, shared, configuration, window=WINDOW, min_matured=MIN_MATURED):
        if configuration not in CONFIGURATIONS:
            raise ValueError(f"unknown forecast configuration {configuration}")
        self.shared, self.cfg, self.window, self.min = shared, configuration, window, min_matured
        self.history = {}                                   # asset -> [(slot, raw, baseline)]

    def _matured(self, asset, bars, slot):
        out = []
        for s, raw, base in self.history.get(asset, []):
            if s + 4 <= slot + 1:
                y = outcome(bars, s)
                if y is not None:
                    out.append((raw, base, y))
        return out[-self.window:]

    def forecast(self, pit, asset, slot):
        full = self.shared.forecast(pit, asset, slot)
        if self.cfg == "RAW_MEMBERS" or full.get("p") is None:
            full["versions"] = dict(full.get("versions") or {}, forecast_configuration=self.cfg)
            return full
        sets = _sets(full)
        if sets is None:
            return dict(full, p=None, status="CANDIDATES_UNAVAILABLE", detail="the candidate sets behind the six probabilities are not recorded for this slot, so the configuration cannot be built (no fallback to the raw members)")
        raw, sel, base = sets
        bars = pit.candles(asset, "4h")
        matured = self._matured(asset, bars, slot)
        self.history.setdefault(asset, []).append((slot, raw, base))
        p = {
            "SELECTED_FORECASTS": lambda: sel,
            "BASELINES_ONLY": lambda: base,
            "SELECTED_ML_DETAILED_STRUCTURE": lambda: {m: (sel[m] if m in ML else raw[m]) for m in MEMBERS},
            "RAW_ML_SELECTED_STRUCTURE": lambda: {m: (raw[m] if m in ML else sel[m]) for m in MEMBERS},
            "RELIABILITY_CONDITIONED": lambda: self._reliable(raw, base, matured),
            "INCREMENTAL_CONTRIBUTION_WEIGHTED": lambda: self._weighted(raw, matured),
        }[self.cfg]()
        full["p"] = {m: float(p[m]) for m in MEMBERS}
        full["versions"] = dict(full.get("versions") or {}, forecast_configuration=self.cfg)
        return full

    def _reliable(self, raw, base, matured):
        if len(matured) < self.min:
            return dict(base)                              # no evidence that the member is reliable: not included
        out = {}
        for m in MEMBERS:
            br = sum((r[m] - y) ** 2 for r, _, y in matured) / len(matured)
            bb = sum((b[m] - y) ** 2 for _, b, y in matured) / len(matured)
            out[m] = raw[m] if br < bb else base[m]
        return out

    def _weighted(self, raw, matured):
        w = {m: 1.0 / len(MEMBERS) for m in MEMBERS}
        if len(matured) >= self.min:
            full = sum((sum(r.values()) / len(MEMBERS) - y) ** 2 for r, _, y in matured)
            gain = {}
            for m in MEMBERS:
                keep = [k for k in MEMBERS if k != m]
                gain[m] = max(0.0, sum((sum(r[k] for k in keep) / len(keep) - y) ** 2 for r, _, y in matured) - full)
            total = sum(gain.values())
            if total > 0:
                w = {m: gain[m] / total for m in MEMBERS}
        p = sum(w[m] * raw[m] for m in MEMBERS)
        return {m: p for m in MEMBERS}
