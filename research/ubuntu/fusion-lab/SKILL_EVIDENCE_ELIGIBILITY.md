# Skill evidence eligibility

Branch `feature/jev-autonomous-central-brain`. Which evidence may create, validate, monitor or suspend a persistent skill, and which may not. Code: `brain_skills.py` (protocol `PROTOCOL`), `brain_reflection.py`, `brain_bridge.py`. Skills are JEV-owned, declarative (`brain-skill-v1`), advisory and **shadow-only**; they never alter a decision, policy, threshold or promotion state.

## What counts as an observation

One observation is one `(asset, slot)` decision in the **primary** portfolio, once. Not counted as additional observations: the frozen and ablation portfolios (they decide the same opportunities), the six specialist assessments of one opportunity, and the leverage counterfactuals of one decision. A reflection enters a skill's evidence only if `evidence_confirmed = 1` (it passed `correction.evidence_gate`, the same gate for profit and loss). Counterfactuals carrying blocking flags are `INCONCLUSIVE` and are excluded, never read as a missed or avoided result.

## Two populations, evaluated separately

| population | feeds from | measure |
|---|---|---|
| `EXECUTED` | settled trades | realised `return_on_margin` |
| `ABSTAINED` | `REJECTED_PROFITABLE`, `AVOIDED_LOSS`, `REJECTED_NEUTRAL` reflections | the 1× `NO_TRADE_ALT` comparator's `alternative_return_on_margin`, net of costs |

An `ABSTAINED` skill is learned and validated without any executed trade, so Fusion can investigate excessive abstention with zero completed trades. The two populations are never pooled and a result in one is never evidence for the other.

## Discovery → validation → monitoring (frozen constants, `PROTOCOL`)

* **Discovery** on an older window: a candidate needs `min_dev_n = 20` matching and `min_rest_n = 20` comparison observations, at most `max_conditions = 2` conditions over the closed vocabulary (`asset, regime, side, leverage_band, families, uncertainty, reason`), a Holm correction across at most `max_candidates_tested = 400` candidates, `alpha = 0.05`, a block-bootstrap (`block = 3`, 600 resamples, 95%) interval excluding zero, and `min_effect = 0.05`. A slice that is merely a diluted part of an existing stronger skill is not proposed. At most `max_proposals_per_run = 3`.
* **Validation, once, on later data**: the first `min_val_n = 30` matching observations after the discovery cutoff plus an embargo of two slots (`embargo_ms`), size fixed in advance, no peeking, no optional stopping. Too few is `INSUFFICIENT_EVIDENCE` (recorded once). The verdict is final: later favourable data cannot reverse a rejection. A rejected specification is remembered by digest and never proposed again.
* **Monitoring**: a `VALIDATED_SHADOW` skill is `SUSPENDED` (history kept) when the next `monitor_n = 30` observations reverse it significantly, or when its whole later interval sits on the weak side of half the validated effect. Never on a small sample, never when stable.
* **Refinement**: a further condition inside the parent's population creates a child version of the same skill (lineage kept); it supersedes the parent only if it validates against the rest of the parent's population. A failed refinement is remembered and the parent stays.

States: `PROPOSED`, `VALIDATED_SHADOW`, `REJECTED`, `INSUFFICIENT_EVIDENCE`, `SUSPENDED`, `RETIRED`, `SUPERSEDED`. `VALIDATED_SHADOW` is the ceiling. Reaching production influence requires the frozen promotion protocol (100 matched prospective opportunities, 16 prospective weeks, an independently validated positive interval, paper-only), which this branch neither implements nor bypasses.

## Evidence that is explicitly NOT eligible

The validation window as prospective evidence (only decisions annotated by `brain_skill_applications` *before* their outcomes count as prospective); historical or replayed data for promotion; hindsight-optimal leverage/direction/entry/exit; the sealed holdout (slot 123894, never accessed); any LLM output as a measurement; duplicate runs (`evidence_duplication`); a counterfactual with blocking flags; an opportunity whose Central/specialist outcome is `PENDING_EVIDENCE` or `INCOMPATIBLE` for the measure being tested.

## Failed skills

A skill that fails (or whose bridged correction fails) is investigated once by `brain_bridge.investigate_failures`: it offers at most `MAX_DEPTH = 2` materially different alternatives, then `RETAIN_INCUMBENT` or `NO_FURTHER_ALTERNATIVE_WITHIN_BUDGET`. Retaining the incumbent is a valid result.

## Independence from reasoning models

Replacing, removing or disabling any model changes no skill (tested). Models see active skills only as facts labelled advisory and shadow-only, and cannot create, approve or rewrite one.

## Limits

Model version is not recorded per specialist input, so specialist-level skills partition by name only. Adoption/rollback counts are `not_measured`. All validation results so far are on synthetic populations with known structure, plus a no-signal case that must (and does) refuse.

## Verify

`python -B -m unittest discover -s tests -p "test_brain_skills.py"`, `test_brain_abstention.py`, `test_brain_acceptance.py`.
