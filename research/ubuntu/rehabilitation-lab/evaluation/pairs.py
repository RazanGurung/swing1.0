"""Matched-opportunity comparisons shared by historical screening and the independent prospective review.

A row is dict(slot, y, p_parent, p_cand, p_base, abstained, regime, pay). All comparisons are paired on identical
opportunities; abstentions are scored with the baseline fallback so coverage cannot inflate gains."""
from diagnostics.metrics import action
from stats import brier, logloss, mean, block_bootstrap, flat_mean, max_drawdown


def row_gain(r):
    return brier(r["p_parent"], r["y"]) - brier(r["p_cand"], r["y"])


def consecutive_blocks(values, size):
    return [values[i:i + size] for i in range(0, len(values), size) if len(values[i:i + size]) >= max(2, size // 2)]


def summarize(rows, proto, seed, block_n=42, resamples=None, epsilon=1e-10):
    rows = [r for r in rows if r.get("y") is not None]
    n = len(rows)
    if not n:
        return dict(n=0)
    gains = [row_gain(r) for r in rows]
    res = resamples or proto["historical"]["bootstrap_resamples"]
    ci = block_bootstrap(consecutive_blocks(gains, block_n), flat_mean, res, seed, proto["diagnosis"]["confidence"])
    abst = sum(bool(r.get("abstained")) for r in rows)
    out = dict(
        n=n, gain=mean(gains), interval=ci, coverage=1 - abst / n, changed=sum(abs(r["p_parent"] - r["p_cand"]) > epsilon for r in rows),
        brier_parent=mean(brier(r["p_parent"], r["y"]) for r in rows), brier_candidate=mean(brier(r["p_cand"], r["y"]) for r in rows),
        logloss_gain=mean(logloss(r["p_parent"], r["y"]) - logloss(r["p_cand"], r["y"]) for r in rows),
        bias_parent=mean(r["p_parent"] - r["y"] for r in rows), bias_candidate=mean(r["p_cand"] - r["y"] for r in rows),
        first_slot=rows[0]["slot"], last_slot=rows[-1]["slot"])
    out["regimes"] = regime_table(rows, gains, proto["protected_metrics"]["min_regime_n"])
    out["financial"] = financial(rows, proto["protected_metrics"]["min_trades_for_financial"])
    return out


def regime_table(rows, gains, min_n):
    tab = {}
    for r, g in zip(rows, gains):
        for dim, val in (r.get("regime") or {}).items():
            if val == "UNKNOWN":
                continue
            tab.setdefault(f"{dim}:{val}", []).append(g)
    return {k: dict(n=len(v), gain=mean(v)) for k, v in sorted(tab.items()) if len(v) >= min_n}


def financial(rows, min_trades):
    priced = [r for r in rows if r.get("pay")]
    if not priced:
        return dict(available=False)
    series = {}
    for who in ("p_parent", "p_cand"):
        vals, trades = [], 0
        for r in priced:
            a = action(r[who])
            v = r["pay"].get(str(a))
            if v is None:
                continue
            vals.append(v)
            trades += a != 0
        series[who] = dict(net=sum(vals), trades=trades, max_drawdown=max_drawdown(vals))
    return dict(available=True, priced=len(priced), sufficient=min(series["p_parent"]["trades"], series["p_cand"]["trades"]) >= min_trades,
                parent=series["p_parent"], candidate=series["p_cand"])


def protected_failures(s, proto):
    """Names of protected metrics the candidate materially worsened (empty list = acceptable)."""
    pm = proto["protected_metrics"]
    bad = []
    if s.get("logloss_gain") is not None and s["logloss_gain"] < -pm["max_logloss_worsening"]:
        bad.append("log_loss")
    if s.get("bias_parent") is not None and abs(s["bias_candidate"]) > abs(s["bias_parent"]) + pm["max_bias_worsening"]:
        bad.append("calibration_bias")
    for name, t in (s.get("regimes") or {}).items():
        if t["gain"] < -pm["max_regime_worsening"]:
            bad.append("regime:" + name)
    f = s.get("financial") or {}
    if f.get("available") and f.get("sufficient"):
        pd, cd = f["parent"]["max_drawdown"], f["candidate"]["max_drawdown"]
        if pd > 0 and cd > pd * (1 + pm["max_drawdown_worsening_fraction"]):
            bad.append("max_drawdown")
        if f["candidate"]["net"] < f["parent"]["net"] and f["candidate"]["net"] < 0:
            bad.append("net_paper_result")
    return bad
