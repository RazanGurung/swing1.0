"""Interpretable empirical learning for leverage and margin selection. No black box, no generated code.

Evidence unit: one independent OPPORTUNITY. All ~370 alternatives settled for it are cells of ONE example (they share one price path and are strongly dependent); a cell count is never
a sample count. `n_eff` is the Kish effective sample size of recency weights over opportunities.

Estimation: a hierarchy of contexts (pooled -> asset -> asset+direction -> +volatility -> +regime). At each level the cell's weighted mean, downside semi-deviation, liquidation rate and
variance are shrunk toward the next coarser level with weight n_eff / (n_eff + kappa); the root shrinks toward the conservative prior (do not trade / 1% adverse move). Recency uses an
exponential half-life, kept as running sums so replaying history is linear. A decision at time t sees only examples whose last scenario had settled at or before t (no leakage).

Utility (fraction of reference equity):  mean  - lambda_dd * downside - lambda_liq * P(liq) * margin/ref - lambda_unc * standard_error.  NO TRADE (utility 0) wins unless a cell's
utility exceeds the hurdle with enough effective evidence."""
import math

from configuration import canonical

LEVELS = ("pooled", "asset", "asset_side", "asset_side_vol", "asset_side_vol_regime")
DAY = 86_400_000


def ctx_keys(asset, side, vol, regime):
    return ["*", asset, f"{asset}|{side}", f"{asset}|{side}|{vol}", f"{asset}|{side}|{vol}|{regime}"]


class Learner:
    """Running, recency-weighted sufficient statistics per (context key, cell key). Add examples in non-decreasing `known_ms` order."""

    def __init__(self, halflife_days, t_ref=0):
        self.hl = halflife_days * DAY
        self.t_ref = t_ref         # times are measured from here so the exponential scale never overflows
        self.agg = {}              # (ctxkey, cell) -> [sw, swx, swxx, swd2, swl, sw2]
        self.opps = set()          # opportunities that contributed at least one usable cell: the only count a claim may use
        self.n_empty = 0           # examples that carried no usable cell: counted for transparency, never as evidence

    @property
    def n_examples(self):
        return len(self.opps)

    def _scale(self, t):
        return 2.0 ** ((t - self.t_ref) / self.hl)

    def add(self, keys, known_ms, cells, oid=None):
        """An example with no usable cell adds nothing (it never moves a statistic or the example count). `oid` makes the count idempotent: an opportunity is one example however many times
        (original settlement, a later recovered outcome) it contributes cells."""
        if not cells:
            self.n_empty += 1
            return
        a = self._scale(known_ms)
        for cell, (x, liq) in cells.items():
            d2 = min(x, 0.0) ** 2
            for k in keys:
                s = self.agg.setdefault((k, cell), [0.0] * 6)
                s[0] += a
                s[1] += a * x
                s[2] += a * x * x
                s[3] += a * d2
                s[4] += a * liq
                s[5] += a * a
        self.opps.add(oid if oid is not None else ("anon", len(self.opps)))

    def level_stats(self, key, cell):
        s = self.agg.get((key, cell))
        if not s or s[0] <= 0:
            return None
        sw, swx, swxx, swd2, swl, sw2 = s
        n = sw * sw / sw2 if sw2 > 0 else 0.0
        m = swx / sw
        return dict(n=n, mean=m, var=max(0.0, swxx / sw - m * m), down=math.sqrt(swd2 / sw), pliq=swl / sw)

    def estimate(self, keys, cell, prior, kappa, min_n):
        """Shrunk estimate for one cell. `prior` = (mean, var, downside, pliq) conservative values. Returns dict(mean, var, down, pliq, n_eff, level)."""
        m, v, d, pl = prior
        best_level, n_best = None, 0.0
        for lvl, k in zip(LEVELS, keys):
            st = self.level_stats(k, cell)
            if st is None:
                continue
            w = st["n"] / (st["n"] + kappa)
            m, v, d, pl = w * st["mean"] + (1 - w) * m, w * st["var"] + (1 - w) * v, w * st["down"] + (1 - w) * d, w * st["pliq"] + (1 - w) * pl
            if st["n"] >= min_n:
                best_level, n_best = lvl, st["n"]
            elif best_level is None:
                n_best = max(n_best, st["n"])
        return dict(mean=m, var=v, down=d, pliq=pl, n_eff=n_best, level=best_level)


def prior_for(notional, ref, lev):
    """Conservative prior for an unseen cell: no expected gain, a 1% adverse move on the notional, a liquidation chance growing with leverage."""
    adverse = notional / ref * 0.01
    return (0.0, adverse * adverse, adverse, min(1.0, 0.01 * lev))


def utility(est, margin, ref, p):
    se = math.sqrt(est["var"] / max(1.0, est["n_eff"] + 1.0))
    return est["mean"] - p["lambda_dd"] * est["down"] - p["lambda_liq"] * est["pliq"] * (margin / ref) - p["lambda_unc"] * se, se


def allowed(policy, scenario, base_margin):
    """Which of the opportunity's own feasible scenarios a policy family may choose among."""
    fam = policy.get("family", "grid")
    keys = scenario["cells"]
    if fam == "equal_risk":
        return [k for k in keys if k.startswith("R:")]
    g = [k for k in keys if k.startswith("G:")]
    if "fixed_margin_usd" in policy:
        g = [k for k in g if k.split(":")[2] == str(int(round(policy["fixed_margin_usd"])))]
    if "fixed_leverage" in policy:
        g = [k for k in g if k.split(":")[1] == str(int(policy["fixed_leverage"]))]
    if fam == "grid" and "fixed_margin_usd" not in policy and "fixed_leverage" not in policy:
        g = g + [k for k in keys if k.startswith("N:")]
    return g


def decide(learner, policy, opp, ref):
    """opp: dict(asset, side, vol, regime, cells={cellkey: dict(scenario_id, leverage, margin_usd, notional_usd)}). Returns the choice and the evidence behind it.
    Missing evidence is never a reason to trade: with n_eff below the minimum the choice is NO_TRADE."""
    keys = ctx_keys(opp["asset"], opp["side"], opp["vol"], opp["regime"])
    pooled_n = 0.0
    scored = []
    for ck in allowed(policy, opp, None):
        sc = opp["cells"][ck]
        est = learner.estimate(keys, ck, prior_for(sc["notional_usd"], ref, sc["leverage"]), policy["kappa"], policy["min_n_eff"])
        pooled_n = max(pooled_n, est["n_eff"])
        if est["level"] is None:
            continue                                         # no level has enough independent opportunities for this cell
        u, se = utility(est, sc["margin_usd"], ref, policy)
        scored.append((u, ck, est, se))
    if not scored:
        return dict(action="NO_TRADE", reason="insufficient effective evidence", n_eff=pooled_n, candidates=0)
    scored.sort(key=lambda x: (-x[0], x[1]))
    u, ck, est, se = scored[0]
    if u <= policy["hurdle"]:
        return dict(action="NO_TRADE", reason="no alternative clears the hurdle after risk and uncertainty penalties", n_eff=est["n_eff"], best_utility=u, best_cell=ck, candidates=len(scored))
    sc = opp["cells"][ck]
    return dict(action="TRADE", cell=ck, scenario_id=sc["scenario_id"], leverage=sc["leverage"], margin_usd=sc["margin_usd"], predicted_utility=u, predicted_mean=est["mean"], predicted_pliq=est["pliq"],
                uncertainty=se, n_eff=est["n_eff"], level=est["level"], candidates=len(scored))
