from math import isfinite
from statistics import mean


def safe_divide(a, b):
    return a / b if b else None


def classification_metrics(tp, fp, tn, fn):
    counts = (tp, fp, tn, fn)

    if any(type(x) is not int or x < 0 for x in counts):
        raise ValueError("Counts must be non-negative integers")

    return {
        "sample_size": sum(counts),
        "accuracy": safe_divide(tp + tn, sum(counts)),
        "precision": safe_divide(tp, tp + fp),
        "recall": safe_divide(tp, tp + fn),
        "specificity": safe_divide(tn, tn + fp),
        "f1": safe_divide(2 * tp, 2 * tp + fp + fn),
        "false_positive_rate": safe_divide(fp, fp + tn),
        "false_negative_rate": safe_divide(fn, fn + tp),
    }


def trade_metrics(net_returns_r):
    returns = list(net_returns_r)

    if not all(isfinite(r) for r in returns):
        raise ValueError("Returns must be finite")

    wins = [r for r in returns if r > 0]
    losses = [r for r in returns if r < 0]
    breakeven = [r for r in returns if r == 0]

    return {
        "sample_size": len(returns),
        "wins": len(wins),
        "losses": len(losses),
        "breakeven": len(breakeven),
        "win_rate": safe_divide(len(wins), len(returns)),
        "average_win_r": mean(wins) if wins else None,
        "average_loss_r": mean(losses) if losses else None,
        "expectancy_r": mean(returns) if returns else None,
        "profit_factor": safe_divide(
            sum(wins), abs(sum(losses))
        ),
        "total_return_r": sum(returns),
    }
