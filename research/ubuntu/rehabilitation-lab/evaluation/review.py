"""Independent candidate evaluation. This module never sees how a candidate was generated, only matched predictions and
the frozen protocol. A review is run exactly once per fixed window; interim looks produce progress, never a verdict."""
from configuration import (V_INTEGRITY, V_SHADOW, V_INSUFFICIENT, V_IMPROVED, V_DEGRADED, V_NO_IMPROVEMENT, V_INCONCLUSIVE, B)
from evaluation import pairs
from stats import block_bootstrap, flat_mean, mean, sign_flip_p


def weekly_blocks(rows, start, block_ms, n_blocks):
    blocks = [[] for _ in range(n_blocks)]
    for r in rows:
        k = (r["target_open_ms"] - start) // block_ms
        if 0 <= k < n_blocks:
            blocks[k].append(r)
    return blocks


def review(rows, start_ms, now_ms, proto, *, family_size, incidents, seed):
    """Return dict(verdict, ...). rows: shadow rows with target_open_ms, y, p_parent, p_cand, p_base, abstained, regime, pay."""
    sh = proto["shadow"]
    end = start_ms + sh["min_blocks"] * sh["block_ms"]
    out = dict(window_start_ms=start_ms, window_end_ms=end, protocol=proto["version"], family_size=family_size)
    if incidents:
        return dict(out, verdict=V_INTEGRITY, reasons=["unresolved integrity incident on candidate inputs: " + "; ".join(incidents[:3])])
    if now_ms < end + 4 * B + 3_600_000:
        return dict(out, verdict=V_SHADOW, reasons=["fixed review window has not completed; no interim verdict is issued"])
    blocks = weekly_blocks(rows, start_ms, sh["block_ms"], sh["min_blocks"])
    sizes = [len(b) for b in blocks]
    in_window = [r for b in blocks for r in b]
    s = pairs.summarize(in_window, proto, seed, block_n=sh["min_labels_per_block"], resamples=sh["bootstrap_resamples"],
                        epsilon=sh["change_epsilon"])
    out.update(labels_by_block=sizes, summary=s)
    if any(n < sh["min_labels_per_block"] for n in sizes):
        return dict(out, verdict=V_INSUFFICIENT,
                    reasons=[f"{sum(n < sh['min_labels_per_block'] for n in sizes)} of {sh['min_blocks']} weekly blocks have fewer than "
                             f"{sh['min_labels_per_block']} matched labels"])
    if s["changed"] < sh["min_changed"]:
        return dict(out, verdict=V_INSUFFICIENT, reasons=[f"only {s['changed']} materially different predictions; {sh['min_changed']} required"])
    means = [mean(pairs.row_gain(r) for r in b) for b in blocks]
    margin = proto["margin"]
    alpha = proto["eligibility"]["alpha"] / max(1, family_size)
    p_up = sign_flip_p([m - margin for m in means], seed + ":up")
    p_down = sign_flip_p([-m - margin for m in means], seed + ":down")
    ci = block_bootstrap([[m] for m in means], flat_mean, sh["bootstrap_resamples"], seed + ":ci", proto["diagnosis"]["confidence"])
    all_gains = [pairs.row_gain(r) for r in in_window]
    sd = (sum((g - s["gain"]) ** 2 for g in all_gains) / max(1, len(all_gains) - 1)) ** .5
    out.update(block_means=means, mean_block_gain=mean(means), p_improvement=p_up, p_deterioration=p_down, alpha_adjusted=alpha,
               interval=ci, effect_size=(s["gain"] / sd) if sd else None, protected_failures=pairs.protected_failures(s, proto))
    reasons = []
    if p_up <= alpha and mean(means) >= margin:
        if s["coverage"] < sh["min_coverage"]:
            reasons.append(f"coverage {s['coverage']:.2f} below {sh['min_coverage']}")
        reasons += ["protected metric worsened: " + x for x in out["protected_failures"]]
        return dict(out, verdict=V_INCONCLUSIVE if reasons else V_IMPROVED,
                    reasons=reasons or [f"paired Brier gain {s['gain']:+.5f}, p={p_up:.4f} <= {alpha:.4f} (family-adjusted)"])
    if p_down <= alpha:
        return dict(out, verdict=V_DEGRADED, reasons=[f"paired Brier deterioration {s['gain']:+.5f}, p={p_down:.4f} <= {alpha:.4f}"])
    inside = sign_flip_p([margin - m for m in means], seed + ":eq_lo") <= alpha and sign_flip_p([margin + m for m in means], seed + ":eq_hi") <= alpha
    if inside:
        return dict(out, verdict=V_NO_IMPROVEMENT, reasons=["paired difference is practically equivalent to the parent"])
    return dict(out, verdict=V_INCONCLUSIVE, reasons=["difference neither significant nor practically equivalent"])
