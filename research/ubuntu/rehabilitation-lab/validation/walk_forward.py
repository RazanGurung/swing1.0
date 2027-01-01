"""Walk-forward (rolling-origin) validation. Parameters of every fold are re-estimated on data strictly before that fold."""
from backtesting.splits import fold_bounds
from candidates import library
from configuration import ML_TRAIN, ML_FOLD, ML_FAMILY_COLUMNS
from diagnostics.regimes import tag
from evaluation import pairs
from source_adapters import ml_model
from source_adapters.base import Opp
from stats import mean


def _row(o, p_cand, abstained):
    return dict(slot=o.slot, y=o.y, p_parent=o.p, p_cand=p_cand, p_base=o.base, abstained=abstained, regime=o.regime, pay=o.pay)


def posthoc_folds(spec, opps, proto):
    """opps: tagged labeled Opp list (chronological). Returns (folds, reason_if_none)."""
    h = proto["historical"]
    gap = h["purge_slots"] + h["embargo_slots"]
    bounds = fold_bounds(len(opps), h["walk_forward_folds"], h["min_fold_size"])
    if not bounds:
        return None, f"fewer than {h['min_fold_size']} opportunities per fold would be available"
    folds = []
    for k, (a, b) in enumerate(bounds):
        test = opps[a:b]
        first = test[0].slot
        train = [o for o in opps[:a] if o.slot + gap <= first]
        if len(train) < 100:
            return None, "insufficient training opportunities before the first fold"
        try:
            fitted = library.fit(spec, train)
        except library.CandidateError as err:
            return None, str(err)
        rows = []
        for o in test:
            q, ab = library.predict(spec, fitted, o)
            rows.append(_row(o, q, ab))
        folds.append(dict(fold=k, train_n=len(train), first_slot=first, last_slot=test[-1].slot, rows=rows))
    return folds, None


def refit_folds(spec, key, samples, proto, region_end_slot):
    """samples: [(slot,x,y)] historical rows; only slots < region_end_slot are used (the monitored period stays untouched).

    Returns (folds, holdout_block_rows, reason). The parent comparator is the production fit (verified reproducible) refitted
    at the same origin on the same window, so both models see identical information."""
    h = proto["historical"]
    gap = h["purge_slots"] + h["embargo_slots"]
    region = [s for s in samples if s[0] + gap <= region_end_slot]
    n_blocks = h["walk_forward_folds"] + 1
    need = ML_TRAIN + n_blocks * ML_FOLD
    if len(region) < need:
        return None, None, f"historical region has {len(region)} samples, {need} are needed"
    fam = key.replace("_adjusted", "")
    cols = ML_FAMILY_COLUMNS[fam]
    blocks = []
    start = len(region) - n_blocks * ML_FOLD
    for k in range(n_blocks):
        a = start + k * ML_FOLD
        blocks.append((a, a + ML_FOLD))
    folds, holdout = [], None
    for k, (a, b) in enumerate(blocks):
        test = region[a:b]
        first = test[0][0]
        train = [s for s in region[:a] if s[0] + gap <= first][-ML_TRAIN:]
        if len(train) < ML_TRAIN:
            return None, None, "insufficient history before a fold"
        try:
            parent = ml_model.fit_family(train, cols)
            fitted = library.fit(spec, None, rows=train, key=key)
        except (ValueError, library.CandidateError) as err:
            return None, None, f"training failed: {err}"
        base = mean(y for _, _, y in train)
        opps = []
        for slot, x, y in test:
            p = _predict(parent, x, key)
            opps.append(Opp(slot=slot, issued_ms=0, version=0, p=p, base=base, x=x, y=y))
        tagged = tag(opps)
        rows = []
        for o in tagged:
            q, ab = library.predict(spec, fitted, o)
            rows.append(_row(o, q, ab))
        item = dict(fold=k, train_n=len(train), first_slot=first, last_slot=test[-1][0], rows=rows)
        if k == n_blocks - 1:
            holdout = item
        else:
            folds.append(item)
    return folds, holdout, None


def _predict(model, x, key):
    q = ml_model.probability(ml_model.vector(x, model), model["b"])
    return min(.999, max(.001, q + model["adjust"])) if key.endswith("_adjusted") else q


def judge(folds, proto, seed):
    """Walk-forward pass/fail from fold results using the frozen protocol thresholds."""
    h, pm = proto["historical"], proto["protected_metrics"]
    summaries = [pairs.summarize(f["rows"], proto, f"{seed}:f{f['fold']}", block_n=21, resamples=200) for f in folds]
    gains = [s["gain"] for s in summaries]
    pooled = pairs.summarize([r for f in folds for r in f["rows"]], proto, seed + ":pooled")
    positive = sum(g > 0 for g in gains) / len(gains)
    reasons = []
    if positive < h["min_positive_fold_fraction"]:
        reasons.append(f"only {positive:.0%} of folds improved on the parent")
    if pooled["gain"] < proto["margin"]:
        reasons.append(f"pooled paired Brier gain {pooled['gain']:+.5f} is below the {proto['margin']} margin")
    if min(gains) < -pm["max_regime_worsening"]:
        reasons.append(f"worst fold deteriorated by {-min(gains):.5f}")
    if pooled["coverage"] < proto["shadow"]["min_coverage"]:
        reasons.append(f"coverage {pooled['coverage']:.2f} below {proto['shadow']['min_coverage']}")
    for name in pairs.protected_failures(pooled, proto):
        reasons.append("protected metric worsened: " + name)
    return dict(passed=not reasons, reasons=reasons, positive_fold_fraction=positive, pooled=pooled,
                folds=[dict(fold=f["fold"], n=s["n"], gain=s["gain"], first_slot=f["first_slot"], last_slot=f["last_slot"],
                            train_n=f["train_n"]) for f, s in zip(folds, summaries)])
