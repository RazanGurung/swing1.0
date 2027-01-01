# Learning from rejected decisions (Phases 5, 6, 8)

Branch `feature/jev-autonomous-central-brain`, commits `5e30a37` and `8056874`. Local only; deterministic; shadow-only. A rejected trade is still a decision and is investigated through the same path and evidence gate as an executed one.

## Decision quality versus outcome (`brain_investigation.classify`)

Each reflection is placed in a matrix of **financial outcome** × **was the decision supported by its own stored expectation**:

* financial: executed profit/loss/breakeven; rejected-profitable, avoided-loss, rejected-neutral/inconclusive; execution failure; unresolved.
* support: the action's stored expectation (`expected_value_usd` for a trade, the rejected alternative's `expected_value_unit` for an abstention) is positive for a trade, non-positive for an abstention.

Cells: `GOOD_DECISION_FAVOURABLE_OUTCOME`, `GOOD_DECISION_UNFAVOURABLE_OUTCOME` (bad luck: no punishment), `POOR_DECISION_FAVOURABLE_OUTCOME` (good luck: not reinforced), `POOR_DECISION_UNFAVOURABLE_OUTCOME`. Only a supported decision with a favourable outcome reinforces; only an unsupported one with an unfavourable outcome penalises. Execution failures, unconfirmed evidence, neutral results and missing expectations are **`UNJUDGED` recovery cases**, never verdicts.

## Per-decision investigation (`rejection_investigation`)

A fixed list of questions, each `ANSWERED` from the record or `OPEN` with the missing input named. Nothing is inferred from the outcome alone.

## Hindsight safeguards (`hindsight_report`)

Compared only against the **single predeclared comparator**: the rejected trade at 1×, net of costs, through the evidence gate (`NO_TRADE_ALT`). Best-in-hindsight leverage, direction, entry or exit are never computed or reported as achievable. Fewer than `min_n` (30) rejections with a reliable comparator is `INSUFFICIENT_EVIDENCE`. Otherwise the effective sample is shrunk by the lag-1 autocorrelation of the comparator within each asset (adjacent slots overlap), and `RESTRICTION_COST_SUPPORTED` needs a positive mean, `z > 2` on that effective sample, **and no caveat**. Caveats raised automatically: overlap (autocorrelation above 0.2), one asset supplying most of the evidence (above 70%), fewer than 60% of rejections having a reliable comparator, and a difference in stored expectation between rejections with and without reliable evidence (selection bias). The report states that it is one pooled comparison, that per-reason and per-regime comparisons are corrected elsewhere (`abstention_report`, skill validation), and that a positive average is evidence a bounded relaxation deserves an independent test, not a recommendation to be more aggressive.

## Specialist findings and evidence duplication

`specialist_findings`: per specialist and condition, corrected for the number of tests, `min_n` 40, otherwise `INSUFFICIENT`. `evidence_duplication`: counts exact repeats of an ordered run (window 6, at least three distinct values) of comparator values appearing under different opportunity ids (a copied block or replayed settlement); a high share (`DUPLICATION_SUSPECTED`) means the effective evidence is smaller than the row count, and a repeat is counted once, never as replication. The counting rules are structural rather than a function: accountability and reflection count once per `(asset, slot)` in the primary portfolio, so six specialist assessments are one opportunity, and the leverage counterfactuals of one decision are one opportunity, not several observations.

## Skills from rejected opportunities (`brain_skills`, population `ABSTAINED`)

Declarative `brain-skill-v1` over a closed feature vocabulary (`asset, regime, side, leverage_band, families, uncertainty, reason`). Two populations, mined and validated separately, so abstention learning continues with **zero completed trades**. See `SKILL_EVIDENCE_ELIGIBILITY.md`.

## Failed corrections (`brain_bridge.investigate_failures`, migration `m008`)

When a proposal a skill produced ends `REJECTED`, `ROLLED_BACK` or otherwise failed, a bounded investigation records the likely causes (`CAUSE_RULES`) and what could not be determined (`UNDETERMINABLE`), then does exactly one of: offer **one materially different alternative** (`materially_different`: a different mutation parameter or direction, not a re-sized copy), `RETAIN_INCUMBENT`, or `NO_FURTHER_ALTERNATIVE_WITHIN_BUDGET` after `MAX_DEPTH = 2` alternatives. Retaining the incumbent is a valid outcome. Alternatives enter through the **existing** inbox → `CR.normalise` → `CR.review` → `CR.ingest` → shadow-challenger path; this module adds no lifecycle and no promotion path.

## Reasoning triggers (`reasoning_triggers`)

Selects at most a few investigations where a model could add something (an open question a model could propose a hypothesis for). LLMs may only propose, challenge and synthesize; they cannot trade, change a policy or write a skill. Every routine case is handled deterministically, and learning continues with no model at all.

## Tests

`test_brain_investigation.py` (25), `test_brain_bridge.py` (17+6), `test_brain_abstention.py`, `test_brain_acceptance.py` (3). Synthetic populations with known structure; the no-signal case must refuse.

## Limits

* **LLM deliberation is not scheduled and no learning step calls it.** Only the trigger selector exists; the provider has never run against real Ollama.
* The accepted-to-challenger path is demonstrated to `accepted_unstarted` only; one test substitutes the universe check.
* Cross-asset harm detection (a correction that helps one asset and hurts another) is **not implemented**.
* Reflections of rejected decisions carry no `outcome_up`; directional outcomes come from reconciliation.
* Skills are never adopted: promotion needs the frozen 100-opportunity / 16-week protocol, which this branch neither implements nor bypasses. Adoption and rollback counts are therefore `not_measured`.

## Verify / rollback

`python -B -m unittest discover -s tests -p "test_brain_*.py"`. `m008` adds `brain_failure_investigations` (append-only, `IMMUTABLE_V8`); test on a copy. Rollback: unset `brain_challenger_bridge_enabled` and `brain_learning_enabled`.
