"""Small, dependency-free statistics: moving-block bootstrap, Holm correction, Brier / log loss, expanding quantile helpers."""
import hashlib
import math
import random
from bisect import bisect_left, insort


def digest(obj):
    return hashlib.sha256(repr(obj).encode()).hexdigest()


def mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else None


def stdev(xs):
    xs = list(xs)
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def brier(p, y):
    return (p - y) ** 2


def logloss(p, y, eps=1e-9):
    p = min(1 - eps, max(eps, p))
    return -(y * math.log(p) + (1 - y) * math.log(1 - p))


def block_bootstrap_mean(values, block, resamples, confidence, seed):
    """Moving-block bootstrap interval for the mean of a time series. Returns (low, high) or None when there are too few observations for two blocks.
    The seed is derived from the data identity, so a repeated run gives the same interval."""
    n = len(values)
    if n < 2 * block or block < 1:
        return None
    rnd = random.Random(int(hashlib.sha256(str(seed).encode()).hexdigest()[:12], 16))
    nblocks = n // block
    starts = n - block + 1
    means = []
    for _ in range(resamples):
        total = 0.0
        for _ in range(nblocks):
            s = rnd.randrange(starts)
            total += sum(values[s:s + block])
        means.append(total / (nblocks * block))
    means.sort()
    a = (1 - confidence) / 2
    return means[int(a * (resamples - 1))], means[int((1 - a) * (resamples - 1))]


def holm(pvalues):
    """Holm step-down adjusted p-values (same order as the input)."""
    idx = sorted(range(len(pvalues)), key=lambda i: pvalues[i])
    adj, run = [None] * len(pvalues), 0.0
    for rank, i in enumerate(idx):
        run = max(run, min(1.0, (len(pvalues) - rank) * pvalues[i]))
        adj[i] = run
    return adj


def bootstrap_p_le_zero(values, block, resamples, seed):
    """One-sided bootstrap p-value that the block-bootstrap mean is <= 0 (small = evidence the mean is positive)."""
    n = len(values)
    if n < 2 * block:
        return None
    rnd = random.Random(int(hashlib.sha256(str(seed).encode()).hexdigest()[:12], 16))
    nblocks, starts, le = n // block, n - block + 1, 0
    for _ in range(resamples):
        t = 0.0
        for _ in range(nblocks):
            s = rnd.randrange(starts)
            t += sum(values[s:s + block])
        if t <= 0:
            le += 1
    return (le + 1) / (resamples + 1)


class Expanding:
    """Expanding empirical distribution that only contains values added strictly before the query (causal percentiles)."""

    def __init__(self):
        self.v = []

    def rank(self, x):
        return bisect_left(self.v, x) / len(self.v) if self.v else None

    def add(self, x):
        insort(self.v, x)

    def __len__(self):
        return len(self.v)
