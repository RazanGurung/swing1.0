"""Model accountability: do the members of the forecast set respond, contribute and add independent information, and is the model selection they record actually used?

Every function is a MEASUREMENT over records the archive already holds (the six member probabilities stored with each decision, the recorded selection metadata); none selects a winner, excludes a
member or changes a weight. Statistics are the existing ones (fusion-lab `stats`: block bootstrap, Brier) and the correlation machinery is `episodes.consensus` (within-outcome correlation, Kish
effective members), reused rather than rewritten. A weak model is not removed for being weak: a member that does not beat the base rate alone can still help the ensemble.

record = dict(slot, y (0/1 outcome of the forecast target), members {name: probability}, [traded: bool], [week])"""
import statistics

from . import episodes as EP

VERSION = "accountability-v1"
CLASSES = ("EXPECTED_STABILITY", "INFORMATIVE_DISCRETE_OUTPUT", "LOW_INFORMATION", "SLOW_RESPONSE", "STALE_INPUT", "FROZEN_MODEL", "INSUFFICIENT_EVIDENCE", "RESPONSIVE")
MATERIAL = 0.005                  # a change in probability smaller than this is not a response


def _brier(ps, ys):
    return statistics.mean((p - y) ** 2 for p, y in zip(ps, ys))


def responsiveness(series, outcomes=None, declared_discrete=False, stale_flags=None, min_n=30):
    """Is this member's output informative given how it behaves? A constant output is not automatically a defect: it is EXPECTED when the model is a declared baseline."""
    n = len(series)
    distinct = len({round(p, 9) for p in series})
    changes = [abs(b - a) for a, b in zip(series, series[1:])]
    material = sum(1 for c in changes if c >= MATERIAL)
    run = longest = 1
    for a, b in zip(series, series[1:]):
        run = run + 1 if abs(b - a) < MATERIAL else 1
        longest = max(longest, run)
    since = 0
    for c in reversed(changes):
        if c >= MATERIAL:
            break
        since += 1
    out = dict(n=n, distinct_values=distinct, variance=statistics.pvariance(series) if n > 1 else None, longest_constant_run=longest, slots_since_material_change=since,
               material_change_share=(material / len(changes)) if changes else None)
    gain = None
    if outcomes is not None and len(outcomes) == n and n:
        gain = _brier([statistics.mean(outcomes)] * n, outcomes) - _brier(series, outcomes)
        out["brier_gain_over_base_rate"] = gain
    if n < min_n:
        return dict(out, classification="INSUFFICIENT_EVIDENCE", reason=f"{n} observations < {min_n}")
    if stale_flags is not None and stale_flags and sum(1 for s in stale_flags if s) / len(stale_flags) >= 0.5:
        return dict(out, classification="STALE_INPUT", reason="at least half of the recorded inputs were stale")
    if distinct == 1:
        return dict(out, classification="EXPECTED_STABILITY" if declared_discrete else "FROZEN_MODEL",
                    reason="constant by design (declared baseline)" if declared_discrete else "constant output with no declared reason")
    if distinct <= 6 and gain is not None and gain > 0:
        return dict(out, classification="INFORMATIVE_DISCRETE_OUTPUT", reason="few distinct values and better than the base rate")
    if gain is not None and gain <= 0:
        return dict(out, classification="LOW_INFORMATION", reason="no better than the base rate")
    if out["material_change_share"] is not None and out["material_change_share"] < 0.02:
        return dict(out, classification="SLOW_RESPONSE", reason="the output almost never moves materially")
    return dict(out, classification="RESPONSIVE", reason="moves and, where outcomes are known, beats the base rate")


def identity_groups(records):
    """Members whose recorded outputs are identical on every record are ONE source of information (for example two families that both selected the same baseline)."""
    names = sorted(records[0]["members"])
    groups = {}
    for m in names:
        groups.setdefault(tuple(round(r["members"][m], 9) for r in records), []).append(m)
    return [sorted(g) for g in groups.values()]


def incremental_contribution(kit, records, block=6, resamples=300, confidence=0.95):
    """Does removing a source change the ensemble's Brier score? Equal-weight ensemble (the convex combination Fusion's own fusion reduces to when weights are equal). Sources that are
    identical copies are removed TOGETHER, otherwise a copy would look redundant simply because its twin remains."""
    ys = [r["y"] for r in records]
    groups = identity_groups(records)
    out = []
    for g in groups:
        keep = [m for m in sorted(records[0]["members"]) if m not in g]
        if not keep:
            continue
        with_all = [statistics.mean(r["members"].values()) for r in records]
        without = [statistics.mean(r["members"][m] for m in keep) for r in records]
        d = [(w - y) ** 2 - (a - y) ** 2 for w, a, y in zip(without, with_all, ys)]       # > 0 : the source reduces the error
        ci = kit.stats.block_bootstrap_mean(d, block, resamples, confidence, seed=("contribution", tuple(g), len(records)))
        mean_d = statistics.mean(d)
        alone = [statistics.mean(r["members"][m] for m in g) for r in records]
        base = _brier([statistics.mean(ys)] * len(ys), ys)
        beats_base = _brier(alone, ys) < base
        if ci is None:
            label = "INSUFFICIENT_EVIDENCE"
        elif ci[0] > 0:
            label = "COMPLEMENTARY_WEAK_SOURCE" if not beats_base else "CONTRIBUTES"
        elif ci[1] < 0:
            label = "DETRACTS"
        else:
            label = "NON_CONTRIBUTING_NOT_DISTINGUISHABLE"
        out.append(dict(sources=g, mean_brier_reduction=mean_d, interval=ci, standalone_beats_base_rate=beats_base, label=label,
                        note="a weak source is never excluded on its standalone score; this is the marginal effect on the ensemble only"))
    return out


def independence_by_population(records):
    """Effective independent members for each population separately. A selected-trades-only figure describes range-restricted data and is labelled so; it must not be generalised."""
    def rows(rs):
        return [r["members"] for r in rs]

    def one(name, rs):
        if len(rs) < 20:
            return dict(population=name, n=len(rs), status="INSUFFICIENT_EVIDENCE")
        c = EP.consensus(rows(rs), outcomes=[r["y"] for r in rs], population=name)
        ec = c.get("error_correlation", {})
        return dict(population=name, n=len(rs), prediction_effective_members=c["prediction_correlation"]["effective_independent_members"],
                    error_effective_members=ec.get("effective_independent_members"), within_outcome_mean_pairwise=ec.get("within_outcome_mean_pairwise"),
                    naive_mean_pairwise=ec.get("naive_mean_pairwise"), naive_note=ec.get("naive_note"), nominal_members=c["nominal_members"], members_with_no_variation=c["members_with_no_variation"])
    out = [one("ALL_OPPORTUNITIES", records)]
    if any("traded" in r for r in records):
        out.append(one("SELECTED_TRADES_ONLY", [r for r in records if r.get("traded")]))
        out.append(one("REJECTED_OPPORTUNITIES", [r for r in records if "traded" in r and not r["traded"]]))
    weeks = sorted({r["week"] for r in records if "week" in r})
    for w in weeks:
        out.append(one(f"WEEK_{w}", [r for r in records if r.get("week") == w]))
    return out


def selection_discrepancy(batches):
    """batch = dict(family, choice, baseline_name, consumed ('RAW'|'SELECTED'|'UNKNOWN')). Where selection is recorded but the consumer reads the raw output, the selection is advisory only.
    Families that both selected their baseline are one identity for independence accounting."""
    fam = {}
    for b in batches:
        g = fam.setdefault(b["family"], dict(batches=0, selected_baseline=0, consumed_raw=0, consumed_selected=0, consumed_unknown=0))
        g["batches"] += 1
        g["selected_baseline"] += 1 if b["choice"] == b["baseline_name"] else 0
        g["consumed_raw"] += b["consumed"] == "RAW"
        g["consumed_selected"] += b["consumed"] == "SELECTED"
        g["consumed_unknown"] += b["consumed"] == "UNKNOWN"
    for g in fam.values():
        g["selection_is_authoritative"] = None if g["consumed_unknown"] == g["batches"] else g["consumed_selected"] == g["batches"]
        g["discrepancy"] = g["selected_baseline"] > 0 and g["consumed_raw"] > 0
    all_base = bool(fam) and all(g["selected_baseline"] == g["batches"] for g in fam.values())
    return dict(per_family=fam, discrepancy=any(g["discrepancy"] for g in fam.values()), common_baseline_identity=all_base and len(fam) > 1,
                note="when every family selected its baseline the selected forecasts are copies of one reference and must be counted once")


# ---- controlled comparisons the research process may request from the historical replay ----------------------------------------------------------------------------------------------
COMPARISONS = (
    dict(id="RAW_MEMBERS", description="the existing raw member forecasts through Fusion's pipeline (the incumbent)"),
    dict(id="SELECTED_FORECASTS", description="each family's independently selected forecast"),
    dict(id="BASELINES_ONLY", description="the declared baselines only (the reference that carries no model skill)"),
    dict(id="SELECTED_ML_DETAILED_STRUCTURE", description="selected ML output with the detailed structure forecasts"),
    dict(id="RAW_ML_SELECTED_STRUCTURE", description="raw ML output with the selected structure forecasts"),
    dict(id="RELIABILITY_CONDITIONED", description="members included only while their recorded reliability supports it"),
    dict(id="INCREMENTAL_CONTRIBUTION_WEIGHTED", description="weights from each source's marginal contribution to the ensemble"),
)


def comparison_request(trigger, sources_digest):
    """The declarative request a model-selection question sends to the historical replay. It names the configurations and states that NO winner is chosen from the result."""
    return dict(kind="MODEL_COMBINATION_COMPARISON", trigger=trigger, configurations=[c["id"] for c in COMPARISONS], sources_digest=sources_digest, incumbent="RAW_MEMBERS",
                protocol="matched opportunities, same account and risk assumptions, chronological, no future information", selects_winner=False,
                interpretation="a comparison on the discovery population is selection-exposed; no configuration is activated from it and none becomes a champion without prospective validation")
