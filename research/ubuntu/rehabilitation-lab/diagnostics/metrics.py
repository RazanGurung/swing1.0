"""Predictive and financial metrics over labeled opportunities. Missing data stays missing (never zero)."""
from stats import brier, logloss, mean, ece, max_drawdown, profit_factor


def action(p):
    """Existing evaluator convention for the paper action implied by a probability."""
    return 1 if p >= .51 else -1 if p <= .49 else 0


def predictive(opps, probs=None):
    """opps: labeled Opp list. probs: optional parallel list of probabilities (defaults to the parent's p)."""
    rows = [(o, (probs[i] if probs is not None else o.p)) for i, o in enumerate(opps) if o.y is not None]
    n = len(rows)
    if not n:
        return dict(n=0)
    ps = [p for _, p in rows]
    ys = [o.y for o, _ in rows]
    pos = [(p, y) for p, y in zip(ps, ys) if y == 1]
    neg = [(p, y) for p, y in zip(ps, ys) if y == 0]
    tpr = mean(p > .5 for p, _ in pos) if pos else None
    tnr = mean(p <= .5 for p, _ in neg) if neg else None
    base_losses = [brier(o.base, o.y) for o, _ in rows]
    losses = [brier(p, y) for p, y in zip(ps, ys)]
    return dict(
        n=n, brier=mean(losses), baseline_brier=mean(base_losses), skill_vs_baseline=mean(b - l for b, l in zip(base_losses, losses)),
        logloss=mean(logloss(p, y) for p, y in zip(ps, ys)), baseline_logloss=mean(logloss(o.base, o.y) for o, _ in rows),
        accuracy=mean((p > .5) == bool(y) for p, y in zip(ps, ys)),
        balanced_accuracy=(mean([tpr, tnr]) if tpr is not None and tnr is not None else None),
        false_positive_rate=(1 - tnr) if tnr is not None else None, false_negative_rate=(1 - tpr) if tpr is not None else None,
        bias=mean(p - y for p, y in zip(ps, ys)), ece=ece(ps, ys), confidence=mean(abs(p - .5) for p in ps),
        base_rate=mean(ys), mean_p=mean(ps))


def financial(opps, probs=None, min_trades=30):
    """Matched paper results already priced (costs included) by the independent evaluator. Returns availability honestly."""
    series, trades, wins = [], 0, 0
    n_pay = 0
    for i, o in enumerate(opps):
        if o.pay is None or o.y is None:
            continue
        n_pay += 1
        a = action(probs[i] if probs is not None else o.p)
        v = o.pay.get(str(a))
        if v is None:
            continue
        series.append(v)
        if a != 0:
            trades += 1
            wins += v > 0
    if not n_pay:
        return dict(available=False, reason="no independently priced paper cases for this stream")
    out = dict(available=True, priced_cases=n_pay, trades=trades, net=sum(series), per_trade=(sum(series) / trades) if trades else None,
               win_rate=(wins / trades) if trades else None, profit_factor=profit_factor([v for v in series]) if trades else None,
               max_drawdown=max_drawdown(series), sufficient=trades >= min_trades,
               fees_slippage_funding="not separately recorded (pay is already net of independently priced costs)")
    return out
