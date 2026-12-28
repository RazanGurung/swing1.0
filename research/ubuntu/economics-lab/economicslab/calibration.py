"""Probability calibration. Pure and deterministic.

A sample is (time, p, y): `p` is the stated probability that the PREDICTED direction wins and `y` is 1 if it did. Candidates, in rising complexity and data need:
IDENTITY (never needs data), SHRUNK_LOGISTIC (logit-linear fit pulled toward identity by a ridge: empirical-Bayes style, safe on small samples), ISOTONIC (pool-adjacent-violators,
only with a large sample). Selection uses chronological folds with an embargo between train and test and prefers the SIMPLER model unless the more complex one is better on every
fold's pooled out-of-sample log loss by a margin. With little data the answer is therefore IDENTITY, labelled INSUFFICIENT_EVIDENCE, never a confident-looking curve.
A decision's own outcome never reaches its own calibration: `fit_best` only sees training samples and `apply` is a pure function of a stored model."""
import math

from . import economics_core as EC

EPS = 1e-6


def clip(p):
    return min(1 - EPS, max(EPS, p))


def brier(samples):
    return sum((p - y) ** 2 for _, p, y in samples) / len(samples) if samples else None


def log_loss(samples):
    return -sum(y * math.log(clip(p)) + (1 - y) * math.log(1 - clip(p)) for _, p, y in samples) / len(samples) if samples else None


def reliability(samples, bins=10, min_support=5):
    """Equal-width bins over the probability range actually used. Bins with fewer than `min_support` samples are kept but flagged, never silently merged or hidden."""
    if not samples:
        return []
    lo, hi = min(p for _, p, _ in samples), max(p for _, p, _ in samples)
    width = (hi - lo) / bins if hi > lo else 1.0
    out = []
    for i in range(bins):
        a, b = lo + i * width, lo + (i + 1) * width
        rows = [(p, y) for _, p, y in samples if (a <= p < b) or (i == bins - 1 and p == hi)]
        if not rows:
            continue
        n = len(rows)
        out.append(dict(low=a, high=b, n=n, mean_p=sum(p for p, _ in rows) / n, observed=sum(y for _, y in rows) / n, supported=n >= min_support))
    return out


def expected_calibration_error(samples, bins=10, min_support=5):
    rb = [b for b in reliability(samples, bins, min_support) if b["supported"]]
    n = sum(b["n"] for b in rb)
    return sum(b["n"] * abs(b["mean_p"] - b["observed"]) for b in rb) / n if n else None


def slope_intercept(samples, iters=50):
    """Unregularised logistic recalibration slope and intercept of y on logit(p) (the standard calibration slope/intercept). None when it cannot be identified."""
    if len(samples) < 10 or len({y for _, _, y in samples}) < 2:
        return None
    return _fit_logistic(samples, ridge=0.0, iters=iters)


def _fit_logistic(samples, ridge, iters=50):
    """Newton's method on logloss + ridge*((a)^2 + (b-1)^2)/2 over p' = sigmoid(a + b*logit(p)). Returns (intercept a, slope b). Deterministic."""
    a, b = 0.0, 1.0
    xs = [(EC.logit(clip(p)), y) for _, p, y in samples]
    for _ in range(iters):
        g0 = g1 = h00 = h01 = h11 = 0.0
        for x, y in xs:
            q = EC.sigmoid(a + b * x)
            w = max(q * (1 - q), 1e-9)
            r = q - y
            g0 += r
            g1 += r * x
            h00 += w
            h01 += w * x
            h11 += w * x * x
        g0 += ridge * a
        g1 += ridge * (b - 1.0)
        h00 += ridge
        h11 += ridge
        det = h00 * h11 - h01 * h01
        if abs(det) < 1e-12:
            break
        da, db = (g0 * h11 - g1 * h01) / det, (h00 * g1 - h01 * g0) / det
        a, b = a - da, b - db
        if abs(da) + abs(db) < 1e-10:
            break
    return a, b


def _pav(points):
    """Pool-adjacent-violators on (p, y) sorted by p. Returns a monotone step function as [(p_upper, value)]."""
    blocks = []
    for p, y in sorted(points):
        blocks.append([p, p, y, 1.0])
        while len(blocks) > 1 and blocks[-2][2] / blocks[-2][3] > blocks[-1][2] / blocks[-1][3] + 1e-15:
            b = blocks.pop()
            blocks[-1] = [blocks[-1][0], b[1], blocks[-1][2] + b[2], blocks[-1][3] + b[3]]
    return [(blk[1], blk[2] / blk[3]) for blk in blocks]


def fit(samples, method, protocol):
    """A stored, serialisable model: dict(method, params, n). Never contains test data."""
    n = len(samples)
    if method == "IDENTITY":
        return dict(method="IDENTITY", params={}, n=n)
    if method == "SHRUNK_LOGISTIC":
        a, b = _fit_logistic(samples, protocol["ridge_toward_identity"])
        return dict(method=method, params=dict(intercept=a, slope=min(max(b, 1 / protocol["max_slope"]), protocol["max_slope"])), n=n)
    if method == "ISOTONIC":
        return dict(method=method, params=dict(steps=_pav([(p, y) for _, p, y in samples])), n=n)
    raise ValueError(method)


def apply(model, p):
    p = clip(p)
    m = model["method"]
    if m == "IDENTITY":
        return p
    if m == "SHRUNK_LOGISTIC":
        return clip(EC.sigmoid(model["params"]["intercept"] + model["params"]["slope"] * EC.logit(p)))
    if m == "ISOTONIC":
        steps = model["params"]["steps"]
        for upper, v in steps:
            if p <= upper:
                return clip(v)
        return clip(steps[-1][1])
    raise ValueError(m)


def chronological_folds(samples, folds, embargo_bars, bar_ms):
    """Expanding-window folds in time order. Training ends `embargo_bars` before the test block starts so that outcomes overlapping the test period never train a model."""
    s = sorted(samples, key=lambda r: r[0])
    n = len(s)
    if n < folds + 1:
        return []
    cut = [n * (i + 1) // (folds + 1) for i in range(folds + 1)]
    out = []
    for i in range(folds):
        test = s[cut[i]:cut[i + 1]]
        if not test:
            continue
        t0 = test[0][0] - embargo_bars * bar_ms
        train = [r for r in s[:cut[i]] if r[0] <= t0]
        if train:
            out.append((train, test))
    return out


def select(samples, protocol, bar_ms=14_400_000):
    """Choose the simplest justified calibration. Returns dict(model, status, evidence) where evidence lists every candidate's out-of-sample log loss and why the choice was made."""
    n = len(samples)
    evidence = dict(n=n, candidates={})
    candidates = ["IDENTITY"]
    if n >= protocol["min_samples_logistic"]:
        candidates.append("SHRUNK_LOGISTIC")
    if n >= protocol["min_samples_isotonic"]:
        candidates.append("ISOTONIC")
    if len(candidates) == 1:
        return dict(model=fit(samples, "IDENTITY", protocol), status="INSUFFICIENT_EVIDENCE", evidence=dict(evidence, reason=f"{n} independent samples; the first non-identity method needs {protocol['min_samples_logistic']}"))
    folds = chronological_folds(samples, protocol["folds"], protocol["embargo_bars"], bar_ms)
    if not folds:
        return dict(model=fit(samples, "IDENTITY", protocol), status="INSUFFICIENT_EVIDENCE", evidence=dict(evidence, reason="no valid chronological fold"))
    scores = {}
    for c in candidates:
        pooled = []
        for train, test in folds:
            m = fit(train, c, protocol)
            pooled += [(t, apply(m, p), y) for t, p, y in test]
        scores[c] = dict(log_loss=log_loss(pooled), brier=brier(pooled), n_test=len(pooled))
    evidence["candidates"] = scores
    best = "IDENTITY"
    for c in candidates[1:]:
        if scores[c]["log_loss"] < scores[best]["log_loss"] - 0.0005:
            best = c
    status = "CALIBRATION_SUPPORTED" if best != "IDENTITY" else "IDENTITY_NOT_REJECTED"
    evidence["reason"] = f"{best} had the lowest pooled out-of-sample log loss" if best != "IDENTITY" else "no candidate beat identity out of sample by the required margin"
    return dict(model=fit(samples, best, protocol), status=status, evidence=evidence)


def report(samples, model=None, protocol=None):
    """Calibration report of stated probabilities (and, when a model is given, of its output) against outcomes."""
    protocol = protocol or dict(bins=10, min_bin_support=5)
    rows = samples if model is None else [(t, apply(model, p), y) for t, p, y in samples]
    si = slope_intercept(rows)
    n = len(rows)
    return dict(n=n, brier=brier(rows), log_loss=log_loss(rows), ece=expected_calibration_error(rows, protocol["bins"], protocol["min_bin_support"]),
                intercept=(si[0] if si else None), slope=(si[1] if si else None), directional_accuracy=(sum(y for _, _, y in rows) / n if n else None),
                bins=reliability(rows, protocol["bins"], protocol["min_bin_support"]))
