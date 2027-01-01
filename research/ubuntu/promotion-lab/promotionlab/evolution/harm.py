"""Does a correction that helps on average hurt somewhere else? A pure judgement over recorded per-block (or per-opportunity) improvements, split by asset or regime.

Convention: every value is (candidate - incumbent) on a measure where HIGHER IS BETTER (Brier improvement, net return). A subgroup is judged on its own evidence, with a
Holm correction across the subgroups tested, so one asset's gain is never allowed to hide another asset's loss, and an untested subgroup is reported as untested rather than as safe.

  HARM_DETECTED          the interval lies below zero and the multiplicity-corrected p-value meets alpha
  BENEFIT                the interval lies above zero and the multiplicity-corrected p-value meets alpha
  NOT_DISTINGUISHABLE    enough evidence to test, but neither harm nor benefit is established
  INSUFFICIENT_EVIDENCE  fewer than MIN_N observations: no claim either way

Deployment is a separate statement from support. A correction supported for one asset only, when the receiving protocol cannot apply a correction to one asset, is reported as
SUPPORTED_BUT_NOT_DEPLOYABLE. Nothing here relaxes a promotion threshold or approves anything."""
import random
import statistics

MIN_N = 8
ALPHA = 0.05
RESAMPLES = 2000
SEED = 20261231
HARM, BENEFIT, NOTDIST, INSUFF = "HARM_DETECTED", "BENEFIT", "NOT_DISTINGUISHABLE", "INSUFFICIENT_EVIDENCE"


def _boot(xs, rng):
    n = len(xs)
    means = sorted(sum(xs[rng.randrange(n)] for _ in range(n)) / n for _ in range(RESAMPLES))
    return dict(lo=means[int(0.025 * RESAMPLES)], hi=means[int(0.975 * RESAMPLES) - 1], p_improve=sum(1 for m in means if m <= 0) / RESAMPLES,
                p_harm=sum(1 for m in means if m >= 0) / RESAMPLES)


def _holm(ps):
    order = sorted(ps, key=lambda k: ps[k])
    m, out, run = len(order), {}, 0.0
    for i, k in enumerate(order):
        run = max(run, min(1.0, (m - i) * ps[k]))
        out[k] = run
    return out


def assess(groups, overall, *, scoped_consumable=False, min_n=MIN_N, alpha=ALPHA, measure="improvement"):
    """groups: {name: [diffs]}; overall: [diffs] for the whole population the correction would apply to."""
    rng = random.Random(SEED)
    tested = {k: v for k, v in groups.items() if len(v) >= min_n}
    boots = {k: _boot(list(v), rng) for k, v in sorted(tested.items())}
    adj_harm = _holm({k: b["p_harm"] for k, b in boots.items()})
    adj_gain = _holm({k: b["p_improve"] for k, b in boots.items()})
    rows = {}
    for k in sorted(groups):
        v = groups[k]
        if k not in tested:
            rows[k] = dict(n=len(v), verdict=INSUFF, mean=statistics.mean(v) if v else None, note=f"{len(v)} observations; at least {min_n} are needed to test this subgroup")
            continue
        b = boots[k]
        verdict = HARM if b["hi"] < 0 and adj_harm[k] < alpha else BENEFIT if b["lo"] > 0 and adj_gain[k] < alpha else NOTDIST
        rows[k] = dict(n=len(v), mean=statistics.mean(v), ci95=[b["lo"], b["hi"]], p_harm_adjusted=adj_harm[k], p_improve_adjusted=adj_gain[k], verdict=verdict)
    ov = list(overall)
    if len(ov) >= min_n:
        ob = _boot(ov, random.Random(SEED))
        overall_row = dict(n=len(ov), mean=statistics.mean(ov), ci95=[ob["lo"], ob["hi"]],
                           verdict=HARM if ob["hi"] < 0 and ob["p_harm"] < alpha else BENEFIT if ob["lo"] > 0 and ob["p_improve"] < alpha else NOTDIST)
    else:
        overall_row = dict(n=len(ov), mean=statistics.mean(ov) if ov else None, verdict=INSUFF)
    harmed = sorted(k for k, r in rows.items() if r["verdict"] == HARM)
    gained = sorted(k for k, r in rows.items() if r["verdict"] == BENEFIT)
    untested = sorted(k for k, r in rows.items() if r["verdict"] == INSUFF)
    masked = bool(harmed) and (overall_row.get("mean") or 0) > 0
    total = max(len(ov), 1)
    scoped = {k: dict(mean_effect_on_population=sum(groups[k]) / total, others_unchanged=True) for k in gained if not harmed or k not in harmed}
    if harmed and not gained:
        deployment, why = "GLOBAL_HARMFUL", f"harm is established in {', '.join(harmed)} and no subgroup shows a supported benefit"
    elif harmed:
        deployment = "SUPPORTED_BUT_NOT_DEPLOYABLE" if not scoped_consumable else "SCOPED_DEPLOYABLE:" + ",".join(gained)
        why = (f"a global change harms {', '.join(harmed)} while {', '.join(gained)} gains; " +
               ("the receiving protocol cannot apply a correction to one asset or regime, so the scoped form is supported but cannot be deployed" if not scoped_consumable
                else "the scoped form can be proposed through the existing receiver"))
    elif overall_row["verdict"] == BENEFIT and not untested:
        deployment, why = "GLOBAL_SUPPORTED", "no tested subgroup is harmed and the population as a whole benefits"
    elif overall_row["verdict"] == BENEFIT:
        deployment, why = "GLOBAL_SUPPORTED_SUBGROUPS_UNTESTED", f"no harm is established, but {', '.join(untested)} could not be tested; that is an absence of evidence, not of harm"
    else:
        deployment, why = "NO_SUPPORTED_CORRECTION", "neither the population nor any subgroup shows a supported benefit"
    return dict(measure=measure, overall=overall_row, groups=rows, harmed=harmed, benefiting=gained, untested=untested, masked_harm=masked, scoped_options=scoped,
                deployment=deployment, reason=why, blocks_global_promotion=bool(harmed),
                note="a subgroup that could not be tested is reported as untested; it is never counted as safe")
