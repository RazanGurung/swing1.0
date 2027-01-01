"""Synthetic historical studies in the exact on-disk format of the matched intelligence study and of the campaign batches. Synthetic and labelled so; they carry the same SHAPE of problems the real
study showed (a losing asset, weighting that moves nothing, limits that never bind, a legacy penalty that filters coin flips, a win rate near 50% with larger losses) at a smaller size."""
import hashlib
import json
import random
from pathlib import Path

ARMS = ("full", "missing", "neutral", "without_regime", "without_rehabilitation", "without_risk", "without_weighting")
FIRST, WIDTH = 122142, 42


def sha(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _arm(p, lev, side, pnl, reason, fb):
    a = dict(p=p, lev=lev, side=side, reason=reason, fallbacks=list(fb))
    if lev:
        a.update(low=pnl, high=pnl)
    return a


def make_study(directory, weeks=14, seed=11, eth_loser=False, trade_rate=0.03):
    """Returns the rows. `eth_loser` makes ETH trades persistently lose (a real, learnable problem); otherwise results are a fair coin with a larger loss than win."""
    rnd, rows_all = random.Random(seed), []
    d = Path(directory)
    d.mkdir(parents=True, exist_ok=True)
    for w in range(weeks):
        lo, rows = FIRST + w * WIDTH, []
        for s in range(lo, lo + WIDTH):
            for asset in ("BTC", "ETH"):
                p = 0.5 + (rnd.random() - 0.5) * 0.04
                trade = rnd.random() < trade_rate * (3 if asset == "ETH" else 0.2)
                if trade:
                    p = 0.5 + (0.07 + rnd.random() * 0.05) * rnd.choice([-1, 1])
                y = 1 if rnd.random() < 0.5 else 0
                side = 1 if p >= 0.5 else -1
                lev = rnd.choice([2, 3, 3, 4]) if trade else 0
                if trade:
                    lose = (asset == "ETH" and eth_loser and rnd.random() < 0.8) or rnd.random() < 0.5
                    pnl = -rnd.uniform(25, 60) if lose else rnd.uniform(15, 35)
                else:
                    pnl = None
                fb = ["REGIME_EVIDENCE_THIN"] if (trade and rnd.random() < 0.2) else []
                reason = None if trade else ("SCORE_BELOW_HURDLE" if rnd.random() < 0.07 else "EDGE_DOES_NOT_COVER_COSTS")
                dw = (rnd.random() - 0.5) * 0.0006
                miss_trade = trade and rnd.random() < 0.35
                wts = {m: 1 / 6 + (rnd.random() - 0.5) * 0.004 for m in ("activity", "combined", "levels", "price", "structure", "volume_reference")}
                t = sum(wts.values())
                wts = {k: v / t for k, v in wts.items()}
                arms = {}
                for a in ARMS:
                    pa = p + (dw if a == "without_weighting" else 0.0) - (0.0003 if a == "missing" else 0.0)
                    on = trade and (a != "missing" or miss_trade)
                    arms[a] = _arm(pa, lev if on else 0, side if on else 0, pnl if on else None, None if on else (reason or "EDGE_DOES_NOT_COVER_COSTS"), fb if a != "missing" else ["REGIME_UNAVAILABLE", "WEIGHTING_MISSING"])
                caps = [5, 5] if (trade or reason == "SCORE_BELOW_HURDLE") else [4, 4]
                used = ["regime", "rehabilitation", "weighting"] + (["risk"] if (trade or reason == "SCORE_BELOW_HURDLE") else [])
                rows.append(dict(arms=arms, asset=asset, caps=caps, regime=rnd.choice(["bearish_high", "sideways_high", "sideways_normal"]), regime_n=0, slot=s, used=used, weight_fallback=None, weights=wts, y=y))
        wk = dict(chain=sha(["chain", w]), checksum=sha(rows), rows=rows, summary={}, training={})
        (d / f"week-{lo}.json").write_text(json.dumps(wk), encoding="utf-8")
        rows_all += [dict(r, week=lo) for r in rows]
    arms = {}
    for a in ARMS:
        tr = [r for r in rows_all if r["arms"][a]["lev"] > 0]
        arms[a] = dict(brier=sum((r["arms"][a]["p"] - r["y"]) ** 2 for r in rows_all) / len(rows_all), trades=len(tr), high=sum(r["arms"][a]["high"] for r in tr), low=sum(r["arms"][a]["low"] for r in tr),
                       matched=len(rows_all), changed_action=0, changed_probability=0, full_brier_gain=0.0)
    summ = dict(arms=arms, chain=sha(["study", seed]), source=sha(["source", seed]), n=len(rows_all), weeks=weeks, scope="synthetic historical discovery, independent overlapping opportunities; no portfolio returns or promotion",
                execution="UNTESTABLE_NO_POSITION_SPECIFIC_EVIDENCE", knowledge="UNTESTABLE_NO_AS_OF_RULE_HISTORY", rehabilitation="ELIGIBILITY_VS_0.5_ONLY", risk="HARD_LIMITS_ONLY_NO_DEPTH", weighting="LONG_TERM_WEEKLY_REFIT")
    (d / "summary.json").write_text(json.dumps(summ), encoding="utf-8")
    return rows_all


def make_campaign(directory, rows_all, sealed_extra=0):
    """V1 batch files over the SAME opportunities (campaign and study share forecasts and outcomes), plus optional batches inside the holdout."""
    d = Path(directory)
    d.mkdir(parents=True, exist_ok=True)
    by = {}
    for r in rows_all:
        by.setdefault(r["week"], []).append(r)
    for lo, rs in by.items():
        (d / f"{lo}.json").write_text(json.dumps(dict(source="x", scores=[dict(slot=r["slot"], asset=r["asset"], p=r["arms"]["missing"]["p"], up=r["y"]) for r in rs])), encoding="utf-8")
    last = max(by) + WIDTH
    for k in range(sealed_extra):
        lo = last + k * WIDTH
        (d / f"{lo}.json").write_text(json.dumps(dict(source="x", scores=[dict(slot=lo, asset="BTC", p=0.5, up=1)])), encoding="utf-8")
    (d / "plan.json").write_text(json.dumps(dict(first=FIRST, source="x")), encoding="utf-8")
    return last
