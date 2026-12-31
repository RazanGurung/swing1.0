# Central Brain — post-decision reflection, specialist accountability and persistent skills

Branch `feature/jev-autonomous-central-brain`. Local only; nothing pushed, merged, deployed or contacted on Ubuntu. Everything below is deterministic: it needs no model and writes only append-only `brain_*` tables (migration `m005`, additive). It is **off by default** and **shadow-only when on**: it can annotate and measure, it can never change a decision, a position, a policy or a threshold.

## What it is for

The question the project owner asked is whether JEV can look at an outcome, profit or loss, raise questions, and keep what it learns. This is that loop, built on what Fusion already records (decisions, inputs, positions, results, attributions, counterfactuals, mistakes), not a second pipeline:

1. **Reflect** (`brain_reflection.py`). Every resolved primary-portfolio decision gets a reflection: measurements, a fixed set of questions each answered from the record or marked `OPEN` with the missing input named, and competing explanations marked `CONSISTENT` / `NOT_CONSISTENT` / `UNTESTABLE`. A profit and a loss take exactly the same path and the same evidence gate (`correction.evidence_gate`). Rejected trades are reflected on too (`REJECTED_PROFITABLE`, `AVOIDED_LOSS`), through the same gate; a counterfactual with blocking flags is `INCONCLUSIVE`, never a missed opportunity. One outcome is weak evidence about its cause, so a reflection says what was measured and never promotes itself to a rule.
2. **Hold specialists accountable** (`record_specialist_outcomes`, `accountability`). Per specialist per decision: what it called, whether that was right, its Brier score, and whether removing it would have flipped the fused side (a forecast-level leave-one-out; later pipeline stages are not re-run). Decisions are counted once per `(asset, slot)` in the PRIMARY portfolio; the frozen and ablation portfolios decide the same opportunities and are never counted as replication. Fewer than `min_n` outcomes is `INSUFFICIENT`, never ranked. LEDGER outcomes are strong; POSITION_PATH (price move over the life of a possibly cut-short position) is weaker, labelled, and excluded unless asked for.
3. **Discover skills** (`brain_skills.py`). A skill is a declarative statement over a closed vocabulary of decision-time features (`asset, regime, side, leverage_band, families, uncertainty`): realised return on margin has been reliably lower (`CAUTION`) or higher (`STRENGTH`) than for comparable decisions. The miner is told nothing about which features matter. Every candidate tested counts toward a Holm correction, survivors need a block-bootstrap interval excluding zero and a minimum effect, and a new skill must still hold on decisions that no existing skill already explains (a diluted slice of a stronger skill is not proposed).
4. **Validate once, on later data.** The first 30 matching observations after the discovery window plus a two-slot embargo are used, at a size fixed in advance. Too few → `INSUFFICIENT_EVIDENCE` (recorded once). The verdict is final; later favourable data cannot reverse a rejection. A rejected specification is remembered by digest and never proposed again.
5. **Evolve.** A validated skill can be refined by a further condition inside its own population; the child is a new version of the same skill (lineage kept), is validated against the rest of the parent's population, and supersedes the parent only if it validates. A failed refinement is rejected and remembered; the parent stays active.
6. **Monitor.** A validated skill is `SUSPENDED` (history kept) when later data reverse it significantly, or when the whole interval of its later effect sits on the weak side of half the validated effect. Never on a small sample; never when stable.
7. **Annotate before outcomes.** At decision time, active skills that match are recorded in `brain_skill_applications` (primary portfolio only). That is the only prospective evidence; the validation window is not. `prospective_report` compares matched vs unmatched outcomes of annotated decisions.

`VALIDATED_SHADOW` is as far as this module can take a skill. A skill never influences a decision. Letting one do so requires the existing promotion protocol, which this build neither implements nor bypasses.

Skills are independent of every reasoning model: replacing, removing or disabling a model changes no skill (tested). Active skills reach a reasoning packet as facts labelled `ACTIVE_SKILL (advisory, shadow only)`; a model may reason about them but cannot create, approve or rewrite one.

## Enabling and entry points

* Flag: `fusion_meta.brain_learning_enabled` (default absent = off). When on, `analysis.run` calls `brain_learning.run` inside the existing analysis transaction (bounded: at most 50 reflections per tick; mining only when nothing is pending validation and at least 100 new observations have arrived since the last pass), and `Engine.record` annotates new primary decisions. No new scheduler, daemon, unit or database.
* Tables (m005, all append-only by trigger): `brain_reflections`, `brain_specialist_outcomes`, `brain_skills`, `brain_skill_versions`, `brain_skill_events`, `brain_skill_applications`. A reflection is keyed by `(decision, version)`, so a revised method writes beside the old rows.
* Rollback: set the flag off (or delete it). The tables stay, unread.

## What the tests show, and what they do not

On seeded synthetic populations in Fusion's real schema (87 new tests this increment; Fusion suite 302/302, replay-lab 142/142):

* Given a hidden planted structure (one `CAUTION` conjunction, one `STRENGTH` conjunction) the miner proposed **exactly those two** with effects near the planted ones, and nothing redundant. Through the scheduled loop it found and validated them incrementally on later data, then suspended the `CAUTION` skill when its direction reversed.
* On populations with **no** structure it proposed nothing: 4 populations in the committed test, and 40 further seeds in a one-off check against the final code (0 proposals, 0 validated). That is an estimate of the false-positive rate under this generator, not a guarantee for real markets.
* Refinement found a planted nested effect and did not invent one when absent; a refinement whose effect stopped was rejected and the parent kept.
* Duplicated frozen-portfolio rows, unconfirmed evidence, and evidence-incomplete counterfactuals changed no count and created no skill.

**This is not evidence that JEV has become a better trader.** The populations are synthetic, generated by a process the author wrote; the thresholds (`min_dev_n 20`, `min_val_n 30`, `min_effect 0.05`, `alpha 0.05`, embargo two slots) are this build's choices, not validated against real data; real returns are fatter-tailed and more serially dependent than the generator. On real data the number of decisions is small (a few per day per asset): at the default sizes a pattern needs on the order of 100 resolved trades to be proposed and another ~30 matching ones to be validated, so skills will appear slowly, and most candidates will be `INSUFFICIENT_EVIDENCE` for a long time. That is the intended behaviour.

## Known limitations (stated, not hidden)

* The feature vocabulary is the six decision-time features above. A weakness that lives elsewhere (entry timing, exit rule, forecast calibration within a regime) is outside what a skill can express; reflections still record those measurements, and the existing `fusion_mistakes_v2` routes handle them.
* Leave-one-out `flips_side` is forecast-level only.
* Skills measure return on margin of Fusion's own executed trades. They say nothing about rejected opportunities, which are reflected on but not mined.
* A suspended skill is not re-validated automatically; it stays `SUSPENDED` until a person decides (or `retire`).
* Mining uses all data observed so far as its discovery window, repeated as new evidence arrives. Each pass has its own Holm family, so false proposals accumulate across passes; the one-shot validation and its Bonferroni correction are the protection, and the rate above is the measured consequence under the generator, nothing more.
* `analysis.run` is the only place the loop runs, and it returns early when the simulation library is unavailable. In that case nothing is reflected until it returns (no data is lost: reflection reads recorded rows).
* Not wired: skills do not feed decision-time reasoning packets automatically (`packet_facts` exists, but no scheduled packet builder calls it), and nothing yet turns an `OPEN` question into an experiment.

## Status

| Capability | Status |
|---|---|
| Post-decision reflection (trades and abstentions), symmetric, evidence-gated | `COMPLETE_AND_TESTED` (synthetic and real-engine fixtures) |
| Specialist accountability (Brier, hit rate, decisive correct/wrong, by regime) | `COMPLETE_AND_TESTED`; real-data results `IMPLEMENTED_AWAITING_REAL_EVIDENCE` |
| Skill discovery, one-shot validation, remembered rejection, refinement, suspension | `COMPLETE_AND_TESTED` on synthetic data; `IMPLEMENTED_AWAITING_REAL_EVIDENCE` |
| Annotation before outcomes, prospective report | `COMPLETE_AND_TESTED`; needs real decisions |
| Skills influencing decisions | `REQUIRES_EXPLICIT_ACTIVATION` and an approved protocol; `NOT_IMPLEMENTED` by design |
| Reasoning-model accountability (value added) | `NOT_IMPLEMENTED`: only reliability counts exist; value needs the comparative experiments |
| Open questions → experiments | `NOT_IMPLEMENTED` |
| Dashboard / API | `NOT_IMPLEMENTED` |
