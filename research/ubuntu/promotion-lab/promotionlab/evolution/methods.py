"""Competing forecast-correction methods. Every method is a pure pair (fit on PAST rows only -> parameters, apply parameters to one row -> corrected probability) so a block's correction can be frozen,
committed and re-derived. Rows are dicts: slot, asset, p (probability the target moves up), up (1/0 outcome), optional regime.

The shared guard rails: a correction never moves a probability by more than CAP (the V1 rule's 0.02), never leaves [0, 1], and with too little evidence every method returns the identity.
`pooled-bias-1` is a byte-for-byte reproduction of the rule the running campaign uses, so V2 can be compared with V1 on identical inputs."""
import math
from collections import defaultdict

CAP = 0.02
PRIOR = 168                      # V1's number of zero-bias pseudo observations
MIN_SEGMENT = 20                 # fewer rows than this in a segment: that segment falls back to the pooled estimate

COMPLEXITY = {"incumbent": 0, "pooled-bias-1": 1, "asset-bias-1": 2, "hier-asset-bias-1": 3, "rolling-bias-1": 2, "recency-bias-1": 2, "regime-bias-1": 3, "confidence-bias-1": 3,
              "logistic-1": 4, "economics-calibration-1": 4}


def _clip(x):
    return min(1.0, max(0.0, x))


def _cap(a, cap=CAP):
    return min(cap, max(-cap, a))


def _bias(rows, prior=PRIOR, weights=None):
    if weights is None:
        return sum(r["up"] - r["p"] for r in rows) / (len(rows) + prior) if rows else 0.0
    n = sum(weights)
    return sum(w * (r["up"] - r["p"]) for r, w in zip(rows, weights)) / (n + prior) if rows else 0.0


class Method:
    id = ""
    needs_regime = False

    def fit(self, rows, ctx):
        return {}

    def apply(self, params, row):
        return row["p"]

    def describe(self):
        return self.id


class Incumbent(Method):
    id = "incumbent"


class PooledBias(Method):
    """V1's rule: one pooled adjustment, shrunk by 168 zero-bias pseudo observations, capped at +-0.02."""
    id = "pooled-bias-1"

    def fit(self, rows, ctx):
        return dict(adj=_cap(_bias(rows)), n=len(rows))

    def apply(self, params, row):
        return _clip(row["p"] + params["adj"])


class AssetBias(Method):
    id = "asset-bias-1"

    def fit(self, rows, ctx):
        by = defaultdict(list)
        for r in rows:
            by[r["asset"]].append(r)
        pooled = _cap(_bias(rows))
        return dict(adj={a: (_cap(_bias(v)) if len(v) >= MIN_SEGMENT else pooled) for a, v in by.items()}, fallback=pooled, n={a: len(v) for a, v in by.items()})

    def apply(self, params, row):
        return _clip(row["p"] + params["adj"].get(row["asset"], params["fallback"]))


class HierAssetBias(Method):
    """Asset estimates that borrow strength from the pooled estimate: sparse assets stay near the pool, well-observed assets move away from it."""
    id = "hier-asset-bias-1"
    TAU = 84

    def fit(self, rows, ctx):
        pooled = _bias(rows)
        by = defaultdict(list)
        for r in rows:
            by[r["asset"]].append(r)
        adj = {a: _cap((sum(r["up"] - r["p"] for r in v) + self.TAU * pooled) / (len(v) + self.TAU + PRIOR)) for a, v in by.items()}
        return dict(adj=adj, fallback=_cap(pooled * len(rows) / (len(rows) + PRIOR)), n={a: len(v) for a, v in by.items()})

    def apply(self, params, row):
        return _clip(row["p"] + params["adj"].get(row["asset"], params["fallback"]))


class RollingBias(Method):
    """Only the most recent WINDOW rows: stale history stops influencing the correction."""
    id = "rolling-bias-1"
    WINDOW = 336

    def fit(self, rows, ctx):
        recent = sorted(rows, key=lambda r: r["slot"])[-self.WINDOW:]
        return dict(adj=_cap(_bias(recent)), n=len(recent))

    def apply(self, params, row):
        return _clip(row["p"] + params["adj"])


class RecencyBias(Method):
    """Exponentially down-weighted history (half-life of 252 rows, about three weeks of BTC and ETH slots)."""
    id = "recency-bias-1"
    HALF_LIFE = 252

    def fit(self, rows, ctx):
        rows = sorted(rows, key=lambda r: r["slot"])
        n = len(rows)
        w = [0.5 ** ((n - 1 - i) / self.HALF_LIFE) for i in range(n)]
        return dict(adj=_cap(_bias(rows, weights=w)), n=n)

    def apply(self, params, row):
        return _clip(row["p"] + params["adj"])


class RegimeBias(Method):
    """A correction per market regime when the regime label is known at decision time; unknown or sparse regimes use the pooled correction."""
    id = "regime-bias-1"
    needs_regime = True

    def fit(self, rows, ctx):
        by = defaultdict(list)
        for r in rows:
            g = r.get("regime")
            if g and g != "UNKNOWN":
                by[g].append(r)
        pooled = _cap(_bias(rows))
        return dict(adj={g: _cap(_bias(v)) for g, v in by.items() if len(v) >= MIN_SEGMENT}, fallback=pooled, n={g: len(v) for g, v in by.items()})

    def apply(self, params, row):
        g = row.get("regime")
        return _clip(row["p"] + params["adj"].get(g, params["fallback"]))


class ConfidenceBias(Method):
    """A correction per confidence tercile (distance of p from 0.5), the edges taken from the training rows only."""
    id = "confidence-bias-1"

    def fit(self, rows, ctx):
        d = sorted(abs(r["p"] - 0.5) for r in rows)
        if len(d) < 3 * MIN_SEGMENT:
            return dict(edges=[], adj=[], fallback=_cap(_bias(rows)))
        edges = [d[len(d) // 3], d[2 * len(d) // 3]]
        bins = [[], [], []]
        for r in rows:
            x = abs(r["p"] - 0.5)
            bins[0 if x < edges[0] else 1 if x < edges[1] else 2].append(r)
        pooled = _cap(_bias(rows))
        return dict(edges=edges, adj=[_cap(_bias(b)) if len(b) >= MIN_SEGMENT else pooled for b in bins], fallback=pooled)

    def apply(self, params, row):
        if not params["edges"]:
            return _clip(row["p"] + params["fallback"])
        x = abs(row["p"] - 0.5)
        i = 0 if x < params["edges"][0] else 1 if x < params["edges"][1] else 2
        return _clip(row["p"] + params["adj"][i])


class Logistic(Method):
    """Slope and intercept of the outcome on logit(p), pulled toward identity by the economics engine's own ridge (its implementation, reused), then capped."""
    id = "logistic-1"
    RIDGE = 10.0
    MIN_ROWS = 80

    def fit(self, rows, ctx):
        if len(rows) < self.MIN_ROWS or len({r["up"] for r in rows}) < 2:
            return dict(a=0.0, b=1.0, n=len(rows))
        cal = ctx["kit"].calibration
        a, b = cal._fit_logistic([(r["slot"], min(1 - 1e-6, max(1e-6, r["p"])), r["up"]) for r in rows], self.RIDGE)
        return dict(a=a, b=min(4.0, max(0.25, b)), n=len(rows))

    def apply(self, params, row):
        p = min(1 - 1e-6, max(1e-6, row["p"]))
        z = params["a"] + params["b"] * math.log(p / (1 - p))
        q = 1 / (1 + math.exp(-z))
        return _clip(row["p"] + _cap(q - row["p"]))


class EconomicsCalibration(Method):
    """The economics engine's chronological, embargoed model selection (identity unless a calibration beats it out of sample), applied symmetrically around 0.5."""
    id = "economics-calibration-1"

    def fit(self, rows, ctx):
        kit = ctx["kit"]
        proto = ctx["economics_protocol"]["calibration"]
        samples = [(r["slot"], max(r["p"], 1 - r["p"]), 1 if (r["up"] == 1) == (r["p"] >= 0.5) else 0) for r in rows]
        sel = kit.calibration.select(samples, proto)
        return dict(model=sel["model"], status=sel["status"], n=len(rows))

    def apply(self, params, row):
        if params["model"]["method"] == "IDENTITY":
            return row["p"]
        cal = _CAL[0]
        hi = max(row["p"], 1 - row["p"])
        q = cal.apply(params["model"], hi)
        out = q if row["p"] >= 0.5 else 1 - q
        return _clip(row["p"] + _cap(out - row["p"]))


_CAL = [None]


def registry():
    return [Incumbent(), PooledBias(), AssetBias(), HierAssetBias(), RollingBias(), RecencyBias(), RegimeBias(), ConfidenceBias(), Logistic(), EconomicsCalibration()]


def bind(kit):
    """The economics calibration module must be reachable from `apply`, which has no context argument by design (apply is a pure function of stored parameters)."""
    _CAL[0] = kit.calibration
