"""Independent improvement verification and the sealed holdout. This module reads only recorded paired outcomes; it contains no learning, runner or portfolio code.

A comparison is paired by opportunity (asset, slot): the challenger's and the incumbent's CONSERVATIVE net result for the same decision slot (an opportunity one side skipped counts as 0 for
that side: no exposure). The statistic is the mean paired difference with a seeded time-block bootstrap (blocks keep neighbouring slots together because markets are autocorrelated),
adjusted for the number of comparisons (Holm). Historical evidence can reach at most AWAITING_PROSPECTIVE_VALIDATION: the 16 prospective weeks the validation protocol demands cannot
be satisfied by replay, and candle-bounded outcomes (not confirmable) can never rise above HISTORICAL_DIAGNOSTIC_ONLY."""
import random

from . import config as C

CLASSES = ("INSUFFICIENT_EVIDENCE", "NO_IMPROVEMENT", "HISTORICAL_DIAGNOSTIC_ONLY", "HISTORICAL_IMPROVEMENT_CANDIDATE", "AWAITING_PROSPECTIVE_VALIDATION")


def paired(challenger, incumbent):
    """Each side: {(asset, slot): conservative net pnl}. Returns sorted [(slot, diff)] over the union of opportunities (missing = no exposure = 0)."""
    keys = sorted(set(challenger) | set(incumbent), key=lambda k: (k[1], k[0]))
    return [(k[1], challenger.get(k, 0.0) - incumbent.get(k, 0.0)) for k in keys]


def block_bootstrap(diffs, resamples, block, seed):
    """Seeded circular time-block bootstrap of the mean. Returns (mean, lo95, hi95, p_not_better) where p is the share of resampled means <= 0."""
    n = len(diffs)
    if n == 0:
        return None
    rnd = random.Random(seed)
    mean = sum(diffs) / n
    means = []
    for _ in range(resamples):
        total, taken = 0.0, 0
        while taken < n:
            start = rnd.randrange(n)
            for j in range(min(block, n - taken)):
                total += diffs[(start + j) % n]
                taken += 1
        means.append(total / n)
    means.sort()
    return mean, means[int(0.025 * resamples)], means[int(0.975 * resamples) - 1], sum(1 for m in means if m <= 0) / resamples


def holm(pvalues, alpha=0.05):
    """Holm-Bonferroni: {name: rejected?}."""
    order = sorted(pvalues, key=pvalues.get)
    out, rejecting = {}, True
    for i, name in enumerate(order):
        rejecting = rejecting and pvalues[name] <= alpha / (len(order) - i)
        out[name] = rejecting
    return out


def compare(challenger, incumbent, protocol, seed=0, confirmable_fraction=0.0, n_comparisons=1, walk_forward_ok=False):
    """Classify one challenger-versus-incumbent comparison with the protocol's own class names. `confirmable_fraction` is the share of the challenger's exposed opportunities whose outcome is a
    confirmable class; `walk_forward_ok` is whether the same improvement held on every walk-forward fold. The ladder stops at AWAITING_PROSPECTIVE_VALIDATION by construction."""
    imp = protocol["improvement"]
    pairs = paired(challenger, incumbent)
    diffs = [d for _, d in pairs]
    n = len(diffs)
    out = dict(opportunities=n, seed=seed, confirmable_fraction=round(confirmable_fraction, 4), comparisons=n_comparisons, walk_forward_ok=walk_forward_ok,
               prospective_requirement=f"{imp['min_prospective_weeks_validated']} validated prospective weeks; replay can never supply them")
    if n < imp["min_independent_opportunities"]:
        return dict(out, classification="INSUFFICIENT_EVIDENCE", reason=f"{n} paired opportunities; at least {imp['min_independent_opportunities']} are required")
    mean, lo, hi, p = block_bootstrap(diffs, imp["bootstrap_resamples"], imp["block"], seed)
    adj = min(1.0, p * n_comparisons)
    out.update(mean_diff_usd=round(mean, 6), ci95=[round(lo, 6), round(hi, 6)], p_not_better=round(p, 6), p_adjusted=round(adj, 6))
    if hi < 0 and min(1.0, (1 - p) * n_comparisons) <= 0.05:
        return dict(out, classification="HISTORICAL_REGRESSION", reason="the whole confidence interval of the paired difference is below zero")
    if mean <= 0 or lo <= 0 or adj > 0.05 or mean < imp["equivalence_margin_usd"] / 1000:
        return dict(out, classification="NO_MEASURABLE_IMPROVEMENT", reason="the paired improvement is not distinguishable from zero after the multiple-comparison adjustment")
    if walk_forward_ok and confirmable_fraction >= 0.5:
        return dict(out, classification="AWAITING_PROSPECTIVE_VALIDATION", reason="a historical improvement on confirmable outcomes that held in walk-forward; only prospective evidence can go further")
    if walk_forward_ok:
        return dict(out, classification="WALK_FORWARD_IMPROVEMENT", diagnostic_only=confirmable_fraction < 0.5, reason="held in walk-forward, but most outcomes are candle-bounded estimates, which cannot confirm an improvement")
    return dict(out, classification="HISTORICAL_IMPROVEMENT", diagnostic_only=confirmable_fraction < 0.5, reason="improved on the development period only; no walk-forward replication yet")


# ---- sealed holdout ---------------------------------------------------------------------------------------------------------------------
def windows(first_slot, last_slot, protocol):
    """Chronological development / embargo / sealed holdout split of decision slots. The holdout is the final fraction; the embargo is a gap of bars between them."""
    w = protocol["protocol_windows"]
    n = last_slot - first_slot + 1
    hold = int(n * w["sealed_holdout_fraction"])
    emb = w["embargo_bars"]
    dev_last = last_slot - hold - emb
    if dev_last - first_slot + 1 < w["min_warmup_bars"] // 4 or hold < 1:
        return None
    return dict(development=(first_slot, dev_last), embargo=(dev_last + 1, dev_last + emb), holdout=(last_slot - hold + 1, last_slot))


class HoldoutSealed(Exception):
    pass


def open_holdout(db, now, experiment_id, period, purpose):
    """The ONLY way to read a holdout slot. Every access is recorded permanently (the table is append-only); a holdout read for development purposes is refused, and a holdout that has been
    read for a final evaluation is exposed: the exposure count is part of every later report."""
    if purpose not in ("FINAL_EVALUATION", "AUDIT"):
        raise HoldoutSealed("the sealed holdout may only be opened for FINAL_EVALUATION or AUDIT, never to develop, tune or select a model")
    db.execute("INSERT INTO rp_holdout_access(experiment_id,period_start_ms,period_end_ms,purpose,at_ms) VALUES(?,?,?,?,?)", (experiment_id, period[0] * C.BAR_MS, period[1] * C.BAR_MS, purpose, now))


def exposure(db, period):
    """How many times any part of this holdout period has been opened, by purpose."""
    lo, hi = period[0] * C.BAR_MS, period[1] * C.BAR_MS
    rows = db.execute("SELECT purpose,count(*) FROM rp_holdout_access WHERE period_end_ms>=? AND period_start_ms<=? GROUP BY purpose", (lo, hi)).fetchall()
    return {r[0]: r[1] for r in rows}
