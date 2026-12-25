"""Pinned mirror of the existing trackb-ml directional model definition (features, label, logistic fit).

This is a *copy for replay and candidate training*; the production files are never imported or touched.
`reproduce()` verifies at runtime that this mirror refits the parent's stored coefficients before any refit-type
candidate is allowed, so a drift between this mirror and production disables refits instead of silently diverging."""
import csv
import math
from statistics import fmean, median, pstdev

from configuration import B, LAG, ML_FAMILY_COLUMNS, ML_TRAIN, ML_FOLD, BASE


def probability(x, b):
    z = sum(a * v for a, v in zip(x, b, strict=True))
    e = math.exp(-abs(z))
    return 1 / (1 + e) if z >= 0 else e / (1 + e)


def logistic(rows, lam=1.0, weights=None):
    """Newton/IRLS identical to production when lam=1 and weights=None. rows: [(vector, y)]."""
    n = len(rows[0][0])
    b = [0.] * n
    w = weights or [1.0] * len(rows)
    for _ in range(40):
        h = [[(lam if (i == j and i > 0) else 0.) for j in range(n)] + [-lam * b[i] if i else 0.] for i in range(n)]
        for (x, y), wt in zip(rows, w):
            p = probability(x, b)
            for i, a in enumerate(x):
                line = h[i]
                line[n] += wt * a * (y - p)
                v = wt * a * p * (1 - p)
                for j, xv in enumerate(x):
                    line[j] += v * xv
        for i in range(n):
            pivot = h[i][i]
            if pivot < 1e-12:
                raise ValueError("Singular fit")
            h[i] = [v / pivot for v in h[i]]
            for j in range(n):
                if i != j:
                    h[j] = [a - h[j][i] * v for a, v in zip(h[j], h[i])]
        b = [v + line[n] for v, line in zip(b, h)]
        if max(abs(line[n]) for line in h) < 1e-8:
            return b
    raise ValueError("Nonconvergent fit")


def vector(x, m):
    return [1] + [(x[j] - mu) / sd for j, mu, sd in m["scale"]]


def fit_family(rows, cols, lam=1.0, window=None, half_life=None, class_weight=None, fold=ML_FOLD):
    """rows: [(slot, x, y)] oldest first. Returns a model dict like production {'scale','b','adjust'}.

    Production semantics: coefficients from rows[:-fold], probability correction from the last `fold` rows."""
    if window:
        rows = rows[-window:]
    train, cal = rows[:-fold], rows[-fold:]
    m = {"scale": []}
    for j in cols:
        values = [x[j] for _, x, _ in train]
        m["scale"].append((j, fmean(values), pstdev(values) or 1))
    weights = None
    if half_life or class_weight:
        weights = []
        last = train[-1][0]
        pos = sum(y for _, _, y in train) or 1
        neg = (len(train) - pos) or 1
        for slot, _, y in train:
            wt = 0.5 ** ((last - slot) / half_life) if half_life else 1.0
            if class_weight:
                wt *= (len(train) / (2 * (pos if y else neg)))
            weights.append(wt)
    m["b"] = logistic([(vector(x, m), y) for _, x, y in train], lam=lam, weights=weights)
    residual = fmean(y - probability(vector(x, m), m["b"]) for _, x, y in cal)
    m["adjust"] = max(-.05, min(.05, residual * .5))
    return m


def fit_models(rows, **kw):
    """Fit the three production families with identical hyper-parameters. Returns {family: model}."""
    return {k: fit_family(rows, cols, **kw) for k, cols in ML_FAMILY_COLUMNS.items()}


def predict_key(model, x, key):
    fam = key.replace("_adjusted", "")
    m = model[fam]
    q = probability(vector(x, m), m["b"])
    return min(.999, max(.001, q + m["adjust"])) if key.endswith("_adjusted") else q


def features_from_bars(bars, i, slot_of):
    """Production feature definition. bars: slot -> [t,o,h,l,c,v,...]; slot_of: slot -> availability slot."""
    w = [bars.get(j) for j in range(i - 20, i + 1)]
    if not all(w) or any(slot_of[j] > i + 1 for j in range(i - 20, i + 1)):
        return None
    last = w[-1]
    base = median(b[5] for b in w[:-1])
    if base <= 0:
        return None
    r = [math.log(w[k][4] / w[k - 1][4]) for k in range(-6, 0)]
    return (r[-1], sum(r), (last[4] - last[1]) / (last[2] - last[3] or 1),
            math.log1p(last[5] / base), math.sqrt(fmean(v * v for v in r)))


def label_from_bars(bars, i, slot_of):
    if all(j in bars and slot_of[j] <= i + 4 for j in (i + 2, i + 3)):
        return int(bars[i + 3][4] > bars[i + 2][1])
    return None


def load_samples(bar_rows, seed_path, asset, cut):
    """Build [(slot, x, y)] for slots with i+4<=cut using the existing eligibility rules.

    bar_rows: iterable of (slot, seen_ms, bar_list) already restricted to the asset (first observation only)."""
    bars, slot_of = {}, {}
    if seed_path:
        with open(seed_path, newline="") as src:
            for r in csv.DictReader(src):
                if r["symbol"] != asset:
                    continue
                j = int(r["open_time_ms"]) // B
                bars[j] = [j * B] + [float(r[k]) for k in ("open", "high", "low", "close", "volume")]
                slot_of[j] = j + 1
    for j, seen, bar in bar_rows:
        bars[j] = list(bar)
        slot_of[j] = (seen - LAG + B - 1) // B
    out = []
    for i in sorted(bars):
        if i + 4 > cut:
            continue
        y = label_from_bars(bars, i, slot_of)
        if y is None:
            continue
        x = features_from_bars(bars, i, slot_of)
        if x:
            out.append((i, x, y))
    return out


def reproduce(rows, parent_models, last_slot, tolerance=1e-6):
    """True when fitting rows with production hyper-parameters reproduces the stored parent coefficients."""
    upto = [r for r in rows if r[0] <= last_slot][-ML_TRAIN:]
    if len(upto) < ML_TRAIN:
        return False, "insufficient history to reproduce the parent fit"
    try:
        fitted = fit_models(upto)
    except ValueError as err:
        return False, str(err)
    for fam, m in fitted.items():
        p = parent_models.get(fam)
        if not p:
            return False, f"parent version has no {fam} model"
        if len(p["b"]) != len(m["b"]) or any(abs(a - b) > tolerance * max(1, abs(b)) for a, b in zip(m["b"], p["b"])):
            return False, f"coefficients differ for {fam}"
        if abs(m["adjust"] - p["adjust"]) > tolerance:
            return False, f"probability correction differs for {fam}"
    return True, "parent fit reproduced within tolerance"


def replay(rows, key, n_blocks, gap=6, fold=ML_FOLD, train=ML_TRAIN):
    """Out-of-sample HISTORICAL replay of the production-configured model: rolling-origin fits, each tested on the next block.

    Returns [(slot, x, y, p_parent, baseline)]. This is reconstructed history and is never presented as prospective evidence."""
    cols = ML_FAMILY_COLUMNS[key.replace("_adjusted", "")]
    out = []
    start = len(rows) - n_blocks * fold
    if start < train:
        return out
    for k in range(n_blocks):
        a = start + k * fold
        test = rows[a:a + fold]
        first = test[0][0]
        tr = [s for s in rows[:a] if s[0] + gap <= first][-train:]
        if len(tr) < train:
            continue
        m = fit_family(tr, cols)
        base = fmean(y for _, _, y in tr)
        for slot, x, y in test:
            q = probability(vector(x, m), m["b"])
            p = min(.999, max(.001, q + m["adjust"])) if key.endswith("_adjusted") else q
            out.append((slot, x, y, p, base))
    return out
