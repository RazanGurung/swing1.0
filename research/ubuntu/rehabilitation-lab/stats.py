"""Deterministic statistics used by diagnosis and independent evaluation. Standard library only."""
import hashlib
import math
import random
from statistics import fmean

EPS = 1e-12


def mean(xs):
    xs = list(xs)
    return fmean(xs) if xs else None


def brier(p, y):
    return (p - y) ** 2


def logloss(p, y):
    return -math.log(max(EPS, p if y else 1 - p))


def clip(p, lo=1e-6, hi=1 - 1e-6):
    return min(hi, max(lo, p))


def logit(p):
    p = clip(p)
    return math.log(p / (1 - p))


def sigmoid(z):
    e = math.exp(-abs(z))
    return 1 / (1 + e) if z >= 0 else e / (1 + e)


def rng(seed):
    """Deterministic generator from any string/int seed (never time based)."""
    return random.Random(int(hashlib.sha256(str(seed).encode()).hexdigest()[:16], 16))


def group_blocks(items, key, size):
    """Group items into consecutive fixed-size time blocks by key(item). Returns ordered list of lists."""
    out = {}
    for it in items:
        out.setdefault(key(it) // size, []).append(it)
    return [out[k] for k in sorted(out)]


def sign_flip_p(xs, seed="sign", max_exact=16, draws=20000):
    """Two-sided (doubled) paired sign-flip p-value for 'mean(xs) > 0', as in the existing evaluators.

    Exact enumeration for up to 16 blocks, otherwise a seeded Monte-Carlo with a fixed number of draws."""
    xs = list(xs)
    n = len(xs)
    if n == 0:
        return 1.0
    obs = sum(xs)
    if n <= max_exact:
        totals = [0.0]
        for v in xs:
            totals = [s + sgn * v for s in totals for sgn in (-1, 1)]
        ge = sum(s >= obs - 1e-12 for s in totals)
        return min(1.0, 2 * ge / len(totals))
    g = rng(seed)
    ge = 0
    for _ in range(draws):
        s = sum(v if g.random() < .5 else -v for v in xs)
        ge += s >= obs - 1e-12
    return min(1.0, 2 * (ge + 1) / (draws + 1))


def block_bootstrap(blocks, statistic, resamples, seed, confidence=0.95):
    """Percentile interval of statistic(list_of_blocks) resampling whole blocks (dependence preserving)."""
    blocks = [b for b in blocks if b]
    if len(blocks) < 2:
        return None
    g = rng(seed)
    n = len(blocks)
    vals = []
    for _ in range(resamples):
        sample = [blocks[g.randrange(n)] for _ in range(n)]
        v = statistic(sample)
        if v is not None:
            vals.append(v)
    if not vals:
        return None
    vals.sort()
    a = (1 - confidence) / 2
    lo = vals[int(a * len(vals))]
    hi = vals[min(len(vals) - 1, int((1 - a) * len(vals)))]
    return lo, hi


def diff_bootstrap(blocks_a, blocks_b, resamples, seed, confidence=0.95):
    """Percentile interval of mean(a) - mean(b), resampling whole blocks inside each independent period."""
    blocks_a = [b for b in blocks_a if b]
    blocks_b = [b for b in blocks_b if b]
    if len(blocks_a) < 2 or len(blocks_b) < 2:
        return None
    g = rng(seed)
    vals = []
    for _ in range(resamples):
        ra = flat_mean([blocks_a[g.randrange(len(blocks_a))] for _ in blocks_a])
        rb = flat_mean([blocks_b[g.randrange(len(blocks_b))] for _ in blocks_b])
        vals.append(ra - rb)
    vals.sort()
    a = (1 - confidence) / 2
    return vals[int(a * len(vals))], vals[min(len(vals) - 1, int((1 - a) * len(vals)))]


def flat_mean(blocks):
    flat = [x for b in blocks for x in b]
    return fmean(flat) if flat else None


def platt_fit(ps, ys, ridge=1e-3, iters=40, weights=None):
    """Fit y ~ sigmoid(a*logit(p)+b) by ridge-stabilised Newton. Returns (a, b)."""
    zs = [logit(p) for p in ps]
    w = weights or [1.0] * len(zs)
    a, b = 1.0, 0.0
    for _ in range(iters):
        g0 = g1 = h00 = h01 = h11 = 0.0
        for z, y, wt in zip(zs, ys, w):
            p = sigmoid(a * z + b)
            r = wt * (y - p)
            v = wt * p * (1 - p)
            g0 += r * z
            g1 += r
            h00 += v * z * z
            h01 += v * z
            h11 += v
        g0 -= ridge * (a - 1.0)
        h00 += ridge
        h11 += ridge * 1e-3
        det = h00 * h11 - h01 * h01
        if det < 1e-12:
            break
        da = (g0 * h11 - g1 * h01) / det
        db = (h00 * g1 - h01 * g0) / det
        a += da
        b += db
        if abs(da) + abs(db) < 1e-9:
            break
    return a, b


def calibration_bins(ps, ys, bins=10):
    out = []
    for k in range(bins):
        lo, hi = k / bins, (k + 1) / bins
        sel = [(p, y) for p, y in zip(ps, ys) if (lo <= p < hi) or (k == bins - 1 and p == 1.0)]
        if sel:
            out.append(dict(lo=lo, hi=hi, n=len(sel), mean_p=fmean(p for p, _ in sel), rate=fmean(y for _, y in sel)))
    return out


def ece(ps, ys, bins=10):
    n = len(ps)
    if not n:
        return None
    return sum(b["n"] / n * abs(b["mean_p"] - b["rate"]) for b in calibration_bins(ps, ys, bins))


def max_drawdown(series):
    peak = 0.0
    cum = 0.0
    dd = 0.0
    for v in series:
        cum += v
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
    return dd


def profit_factor(series):
    win = sum(v for v in series if v > 0)
    loss = -sum(v for v in series if v < 0)
    if loss == 0:
        return None
    return win / loss


def digest(obj):
    import json
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()
