"""Market Regime Intelligence (MRI) integration, contract `regime-v1` (optional, read-only).

MRI publishes ~/jev-lab/research/runtime/regime/labels.json:
  data = {taxonomy: {version: str, regimes: [str, ...]},
          assets: {BTC|ETH: {labels: [{start_ms, available_ms, regime}, ...]}}}
`start_ms` is the start of the 4h period the label describes; `available_ms` is when MRI could first have known it. A label may be used for a
decision only if available_ms <= the decision's freeze time, so a regime label that was computed later can never leak into an earlier
decision. Anything else (missing, stale, malformed, unsupported schema, unknown regime name) falls back to regime-free risk evidence and is
recorded. The names of the regimes belong to MRI; this engine does not hardcode a taxonomy."""
import configuration as C
from adapters import contracts

NAME = "labels.json"
MAX_LABELS = 50_000
MAX_REGIMES = 24


class RegimeLabels:
    def __init__(self, taxonomy, by_asset, health):
        self.taxonomy, self.by_asset, self.health = taxonomy, by_asset, health

    @property
    def available(self):
        return self.health["status"] == "available" and bool(self.by_asset)

    def label_at(self, asset, at_ms, max_age_ms):
        """Newest label known by `at_ms` whose period has started and is not older than max_age_ms. None when there is none."""
        best = None
        for lab in self.by_asset.get(asset, ()):
            if lab["available_ms"] <= at_ms and lab["start_ms"] <= at_ms and (best is None or lab["start_ms"] > best["start_ms"]):
                best = lab
        if best is None or at_ms - best["start_ms"] > max_age_ms:
            return None
        return best


def load(paths, now_ms, max_age_ms=12 * 3600 * 1000):
    data, health = contracts.read_snapshot(paths.regime_dir, NAME, now_ms, max_age_ms)
    empty = RegimeLabels(None, {}, health)
    if data is None:
        return empty
    try:
        tax = data["taxonomy"]
        names = tax["regimes"]
        version = tax["version"]
        if not (isinstance(version, str) and isinstance(names, list) and 1 <= len(names) <= MAX_REGIMES and all(isinstance(n, str) and 0 < len(n) <= 40 for n in names)):
            raise ValueError("taxonomy malformed")
        known = set(names)
        out = {}
        total = 0
        for asset in C.ASSETS:
            rows = data["assets"].get(asset, {}).get("labels", [])
            clean = []
            for lab in rows:
                s, a, r = lab["start_ms"], lab["available_ms"], lab["regime"]
                if type(s) is not int or type(a) is not int or a < s or r not in known:
                    raise ValueError("label malformed, retroactively available, or outside the taxonomy")
                clean.append(dict(start_ms=s, available_ms=a, regime=r))
            total += len(clean)
            out[asset] = sorted(clean, key=lambda x: x["start_ms"])
        if total > MAX_LABELS:
            raise ValueError("too many labels")
    except (KeyError, TypeError, ValueError, AttributeError) as err:
        return RegimeLabels(None, {}, dict(health, status="invalid", detail=f"rejected: {err}"))
    return RegimeLabels(dict(version=version, regimes=names), out, dict(health, labels=total))
