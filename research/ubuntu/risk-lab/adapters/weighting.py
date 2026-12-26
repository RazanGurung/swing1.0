"""Dynamic Model Weighting integration, contract `weighting-v1` (optional, read-only).

The weighting engine publishes ~/jev-lab/research/runtime/weighting/current.json:
  data.assets[BTC|ETH].incumbent.slot            the Central decision slot the snapshot describes
  data.assets[BTC|ETH].policies[<id>].disagreement_class, effective_models
It is only ever read at decision time and only for the slot this opportunity belongs to (decision slot = start/4h - 2); anything else, or any missing
or stale snapshot, is a recorded fallback. The classification is used by ONE registered, reduce-only hypothesis (policy `weighting_aware`): it can only
lower exposure. Whether agreement deserves more or less risk is something the risk engine tests; it is not assumed."""
from adapters import contracts
from configuration import B

NAME = "current.json"
MULTIPLIER = {"STRONG_AGREEMENT": 1.0, "MODERATE_AGREEMENT": 1.0, "MIXED": 0.75, "HIGH_DISAGREEMENT": 0.5, "EXTREME_DISAGREEMENT": 0.25}
REFERENCE_POLICY = "central_replica@1"


class WeightingSnapshot:
    def __init__(self, data, health):
        self.data, self.health = data, health

    @property
    def available(self):
        return self.health["status"] == "available" and bool(self.data)

    def disagreement_for(self, asset, start_ms):
        """(class, effective_models) for the opportunity's decision slot, or (None, None) when the snapshot does not describe that slot."""
        if not self.available:
            return None, None
        a = (self.data.get("assets") or {}).get(asset) or {}
        if (a.get("incumbent") or {}).get("slot") != start_ms // B - 2:
            return None, None
        p = (a.get("policies") or {}).get(REFERENCE_POLICY) or {}
        return p.get("disagreement_class"), p.get("effective_models")

    def multiplier_for(self, asset, start_ms):
        cls, _ = self.disagreement_for(asset, start_ms)
        return MULTIPLIER.get(cls)


def load(paths, now_ms, max_age_ms=2 * 3600 * 1000):
    data, health = contracts.read_snapshot(paths.weighting_dir, NAME, now_ms, max_age_ms)
    return WeightingSnapshot(data, health)
