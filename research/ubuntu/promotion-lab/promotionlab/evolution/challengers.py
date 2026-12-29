"""Isolated forecasting challengers for the directional and model-combination questions. Each is a `methods.Method` (fit on past rows only, apply to one row) so the existing walk-forward
machinery (`adaptive.run`: past-only selection, commitments, holdout guard, independent verdict) evaluates them unchanged. Calibration only: a better Brier here is NOT an economic claim.

Why some of them can say what the incumbent cannot: Fusion's dynamic weighting is a convex combination (non-negative weights summing to 1) of the members' probabilities, so its output always lies between
the smallest and largest member probability. When every member is bullish it can never be bearish, whatever the weights. A challenger that adds an intercept, a slope below 1 or a market-context term is
not so bounded, and may turn a unanimous bullish consensus into a bearish forecast if the evidence supports it. Whether that helps is decided by out-of-sample evidence only."""
import math
import statistics

from .methods import Method, _clip

MIN_ROWS = 150
RIDGE = 10.0
CLIP = (0.02, 0.98)


def logit(p):
    p = min(1 - 1e-6, max(1e-6, p))
    return math.log(p / (1 - p))


def sig(z):
    return 1 / (1 + math.exp(-max(-30, min(30, z))))


def _solve(a, b):
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for i in range(n):
        piv = max(range(i, n), key=lambda r: abs(m[r][i]))
        if abs(m[piv][i]) < 1e-12:
            return None
        m[i], m[piv] = m[piv], m[i]
        for r in range(n):
            if r != i:
                f = m[r][i] / m[i][i]
                for c in range(i, n + 1):
                    m[r][c] -= f * m[i][c]
    return [m[i][n] / m[i][i] for i in range(n)]


def ridge_logistic(X, y, lam=RIDGE, iters=30):
    """Newton's method on the penalised log likelihood; X rows start with the constant 1 (not penalised). Returns the coefficients or None when the problem is degenerate."""
    k = len(X[0])
    w = [0.0] * k
    for _ in range(iters):
        grad, hess = [0.0] * k, [[0.0] * k for _ in range(k)]
        for xi, yi in zip(X, y):
            p = sig(sum(a * b for a, b in zip(w, xi)))
            for i in range(k):
                grad[i] += (p - yi) * xi[i]
                for j in range(k):
                    hess[i][j] += p * (1 - p) * xi[i] * xi[j]
        for i in range(1, k):
            grad[i] += lam * w[i]
            hess[i][i] += lam
        step = _solve(hess, grad)
        if step is None:
            return None
        w = [a - b for a, b in zip(w, step)]
        if max(abs(s) for s in step) < 1e-8:
            break
    return w


class ContextLogistic(Method):
    """logit(P(up)) = a + b * logit(p_incumbent) + sum c_j * z_j(context). The sign of each fitted c_j is DISCOVERED: positive means the market tends to continue its recent move beyond what the incumbent
    forecast, negative means it tends to reverse. With too little past data, or a missing context value, the correction is the identity."""
    needs_regime = False

    def __init__(self, mid, features):
        self.id, self.features = mid, tuple(features)

    def fit(self, rows, ctx):
        use = [r for r in rows if r.get("feat") and all(r["feat"].get(f) is not None for f in self.features)]
        if len(use) < MIN_ROWS:
            return dict(identity=True, n=len(use))
        mu = {f: statistics.mean(r["feat"][f] for r in use) for f in self.features}
        sd = {f: statistics.pstdev(r["feat"][f] for r in use) or 1.0 for f in self.features}
        X = [[1.0, logit(r["p"])] + [(r["feat"][f] - mu[f]) / sd[f] for f in self.features] for r in use]
        w = ridge_logistic(X, [r["up"] for r in use])
        if w is None:
            return dict(identity=True, n=len(use))
        return dict(identity=False, n=len(use), w=w, mu=mu, sd=sd, reading={f: ("continuation" if w[2 + i] > 0 else "reversal") for i, f in enumerate(self.features)})

    def apply(self, params, row):
        if params.get("identity") or not row.get("feat") or any(row["feat"].get(f) is None for f in self.features):
            return row["p"]
        w = params["w"]
        z = w[0] + w[1] * logit(row["p"]) + sum(w[2 + i] * (row["feat"][f] - params["mu"][f]) / params["sd"][f] for i, f in enumerate(self.features))
        return min(CLIP[1], max(CLIP[0], sig(z)))


# ---- member-combination candidates (row["members"] = the individual member probabilities, row["p"] = the incumbent fused probability) ------------------------------------------------------
def _base(rows):
    return statistics.mean(r["up"] for r in rows) if rows else 0.5


def _brier(xs, ys):
    return statistics.mean((x - y) ** 2 for x, y in zip(xs, ys)) if xs else None


class MemberMethod(Method):
    def _ok(self, rows):
        return [r for r in rows if r.get("members")]

    def names(self, rows):
        return sorted(rows[0]["members"]) if rows else []


class RawMemberMean(MemberMethod):
    id = "members-raw-mean-1"

    def apply(self, params, row):
        return _clip(statistics.mean(row["members"].values())) if row.get("members") else row["p"]


class BaselineOnly(MemberMethod):
    id = "members-baseline-only-1"

    def fit(self, rows, ctx):
        rows = self._ok(rows)
        return dict(base=_base(rows), n=len(rows))

    def apply(self, params, row):
        return params["base"] if params.get("n") else row["p"]


class ReliabilityConditioned(MemberMethod):
    """Include a member only if, on matured past rows, its Brier beats the baseline's by a positive lower bound. Members that are individually weak but complementary are tested by the next candidate."""
    id = "members-reliability-1"
    Z = 1.0

    def fit(self, rows, ctx):
        rows = self._ok(rows)
        if len(rows) < MIN_ROWS:
            return dict(include=[], base=_base(rows), n=len(rows))
        b = _base(rows)
        inc = []
        for m in self.names(rows):
            d = [(b - r["up"]) ** 2 - (r["members"][m] - r["up"]) ** 2 for r in rows]
            if statistics.mean(d) - self.Z * statistics.pstdev(d) / math.sqrt(len(d) / 2) > 0:
                inc.append(m)
        return dict(include=inc, base=b, n=len(rows))

    def apply(self, params, row):
        if not row.get("members") or not params.get("n"):
            return row["p"]
        inc = params["include"]
        return _clip(statistics.mean(row["members"][m] for m in inc)) if inc else params["base"]


class IncrementalContribution(MemberMethod):
    """Weight each member by what it adds to the group: the matured-past Brier of the equal mean WITH the member minus WITHOUT it (positive part), shrunk toward the baseline by n/(n+168). A member that is
    weak alone but corrects the others' errors earns weight here, which the reliability rule above would deny."""
    id = "members-incremental-1"

    def fit(self, rows, ctx):
        rows = self._ok(rows)
        if len(rows) < MIN_ROWS:
            return dict(w={}, base=_base(rows), n=len(rows))
        names = self.names(rows)
        ys = [r["up"] for r in rows]
        full = _brier([statistics.mean(r["members"].values()) for r in rows], ys)
        gain = {}
        for m in names:
            wo = _brier([statistics.mean(v for k, v in r["members"].items() if k != m) for r in rows], ys)
            gain[m] = max(0.0, wo - full)
        tot = sum(gain.values())
        return dict(w={m: g / tot for m, g in gain.items()} if tot > 0 else {}, base=_base(rows), n=len(rows), gain=gain)

    def apply(self, params, row):
        if not row.get("members") or not params.get("n"):
            return row["p"]
        if not params["w"]:
            return params["base"]
        raw = sum(params["w"][m] * row["members"][m] for m in params["w"])
        k = params["n"] / (params["n"] + 168.0)
        return _clip(k * raw + (1 - k) * params["base"])


class UncertaintyEligibility(MemberMethod):
    """A member must have enough matured evidence (>= 100 rows) AND a past Brier no worse than the baseline's to be eligible; eligible members are weighted by inverse past Brier; the result shrinks toward
    the baseline by n/(n+168). Too little evidence keeps the member out rather than trusting it because it is available."""
    id = "members-eligibility-1"

    def fit(self, rows, ctx):
        rows = self._ok(rows)
        b = _base(rows)
        if len(rows) < 100:
            return dict(w={}, base=b, n=len(rows))
        bb = _brier([b] * len(rows), [r["up"] for r in rows])
        w = {}
        for m in self.names(rows):
            bm = _brier([r["members"][m] for r in rows], [r["up"] for r in rows])
            if bm <= bb:
                w[m] = 1 / max(bm, 1e-6)
        tot = sum(w.values())
        return dict(w={m: v / tot for m, v in w.items()} if tot else {}, base=b, n=len(rows))

    def apply(self, params, row):
        if not row.get("members") or not params.get("n"):
            return row["p"]
        if not params["w"]:
            return params["base"]
        raw = sum(params["w"][m] * row["members"][m] for m in params["w"])
        k = params["n"] / (params["n"] + 168.0)
        return _clip(k * raw + (1 - k) * params["base"])


class Stacked(MemberMethod):
    """Regularised logistic stacking on the members' logits, fitted on matured past rows only. Not a convex combination: it can output a bearish probability from unanimously bullish members."""
    id = "members-stack-1"

    def fit(self, rows, ctx):
        rows = self._ok(rows)
        if len(rows) < MIN_ROWS:
            return dict(identity=True, n=len(rows))
        names = self.names(rows)
        mu = {m: statistics.mean(logit(r["members"][m]) for r in rows) for m in names}
        sd = {m: statistics.pstdev(logit(r["members"][m]) for r in rows) or 1.0 for m in names}
        X = [[1.0] + [(logit(r["members"][m]) - mu[m]) / sd[m] for m in names] for r in rows]
        w = ridge_logistic(X, [r["up"] for r in rows])
        return dict(identity=True, n=len(rows)) if w is None else dict(identity=False, n=len(rows), w=w, names=names, mu=mu, sd=sd)

    def apply(self, params, row):
        if params.get("identity") or not row.get("members"):
            return row["p"]
        z = params["w"][0] + sum(params["w"][1 + i] * (logit(row["members"][m]) - params["mu"][m]) / params["sd"][m] for i, m in enumerate(params["names"]))
        return min(CLIP[1], max(CLIP[0], sig(z)))


def member_candidates():
    from .methods import Incumbent
    return [Incumbent(), RawMemberMean(), BaselineOnly(), ReliabilityConditioned(), IncrementalContribution(), UncertaintyEligibility(), Stacked()]


def context_candidates(features=("ret_6", "ret_24", "drawdown_42")):
    from .methods import Incumbent
    return [Incumbent(), ContextLogistic("context-logistic-1", features), ContextLogistic("context-short-1", ("ret_2", "ret_6", "vol_12"))]
