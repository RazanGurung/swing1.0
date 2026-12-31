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

## Experience, packets, model accountability and the open-question agenda (`brain_experience.py`, read-only)

* **Point-in-time experience** (`retrieve`). For a decision at time T, the nearest past decisions by number of matching decision-time features (closed vocabulary, no embeddings, no model), counting only outcomes **known by T** (the position had settled, or the abstention's counterfactual existed), never the reflection's own timestamp. The neighbourhood is always shown beside the overall base rate, and fewer than 10 trade outcomes is flagged `INSUFFICIENT` (shown, not trusted).
* **Evidence packets from real records** (`decision_packet`). `PRE_DECISION` carries specialist forecasts, context, the skills that were active **at that time** (`active_as_of`) and the retrieved experience, and never the outcome; `POST_DECISION_REFLECTION` adds the matured outcome and the measured reflection under their true evidence classes. The packet builder itself refuses to carry a later fact into a pre-decision packet (tested by offering it one).
* **Reasoning-model accountability** (`model_accountability`). Per `id@digest` and role, from recorded assessments: usable / truncated / malformed rates, downgraded claims, fabricated references, median seconds, and evidence ids only that model pointed at. A replaced model version is accounted separately. `value_added` is **always `NOT_MEASURED`**: whether any model made a decision better needs comparative experiments that are not built, and a count of usable output is not that.
* **Open-question agenda** (`open_questions`). The reflections' unanswerable questions aggregated by missing input ("no usable 1x counterfactual" for N of M decisions). A gap in the record, not a hypothesis; it runs and proposes nothing.

## Acceptance scenario (`tests/test_brain_acceptance.py`), against the 23-step requirement

Run through `brain_learning.run` only, on seeded synthetic populations. **Demonstrated:** history absorbed by bounded ticks; every resolved decision reflected with open questions; specialists scored (informative ones beat a coin, noise ones do not); a weakness and a strength nobody described discovered and validated on later data; skills matched to new decisions at decision time and their effect measured prospectively on annotated decisions; model replacement changes nothing learned; later deterioration suspends a skill with its whole history kept; a real-then-vanishing pattern is retired rather than left active; and with no signal in the data the system **refuses** (no skill, no fabricated explanation).

**Not demonstrated, because the capability is not built:** a Fusion correction generated from a skill; a first correction failing and being remembered as a *correction*; a materially different alternative correction succeeding; a shadow challenger competing against the frozen incumbent; the independent promotion gate; authorised promotion and rollback of a policy. Skills are advisory here and are not connected to Fusion's existing candidate and promotion lifecycle. Those steps are `NOT_IMPLEMENTED`, not skipped quietly. Also not built: independent directional judgment by Fusion (master phase 7), and the real-data regression cases A-D as investigation fixtures (their historical figures are recorded in the specification as snapshots and nothing here hard-codes them).

## Enabling and entry points

* Flag: `fusion_meta.brain_learning_enabled` (default absent = off). When on, `analysis.run` calls `brain_learning.run` inside the existing analysis transaction (bounded: at most 50 reflections per tick; mining only when nothing is pending validation and at least 100 new observations have arrived since the last pass), and `Engine.record` annotates new primary decisions. No new scheduler, daemon, unit or database.
* Tables (m005, all append-only by trigger): `brain_reflections`, `brain_specialist_outcomes`, `brain_skills`, `brain_skill_versions`, `brain_skill_events`, `brain_skill_applications`. A reflection is keyed by `(decision, version)`, so a revised method writes beside the old rows.
* Rollback: set the flag off (or delete it). The tables stay, unread.

## What the tests show, and what they do not

On seeded synthetic populations in Fusion's real schema (108 new tests across this increment; Fusion suite 323/323, replay-lab 142/142):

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
* Not wired: `decision_packet` exists and is tested, but nothing on a schedule builds packets or calls a model; reasoning stays disabled. Nothing yet turns an `OPEN` question into an experiment.

## Status

| Capability | Status |
|---|---|
| Post-decision reflection (trades and abstentions), symmetric, evidence-gated | `COMPLETE_AND_TESTED` (synthetic and real-engine fixtures) |
| Specialist accountability (Brier, hit rate, decisive correct/wrong, by regime) | `COMPLETE_AND_TESTED`; real-data results `IMPLEMENTED_AWAITING_REAL_EVIDENCE` |
| Skill discovery, one-shot validation, remembered rejection, refinement, suspension | `COMPLETE_AND_TESTED` on synthetic data; `IMPLEMENTED_AWAITING_REAL_EVIDENCE` |
| Annotation before outcomes, prospective report | `COMPLETE_AND_TESTED`; needs real decisions |
| Skills influencing decisions | `REQUIRES_EXPLICIT_ACTIVATION` and an approved protocol; `NOT_IMPLEMENTED` by design |
| Point-in-time experience retrieval; real-record evidence packets; open-question agenda | `COMPLETE_AND_TESTED` |
| Reasoning-model reliability accounting | `COMPLETE_AND_TESTED`; real data `IMPLEMENTED_AWAITING_REAL_EVIDENCE` |
| Reasoning-model value added | `NOT_IMPLEMENTED` (always reported `NOT_MEASURED`); needs the comparative experiments |
| Open questions → experiments | `NOT_IMPLEMENTED` (agenda only) |
| Skills → Fusion correction candidates → promotion | `NOT_IMPLEMENTED`; `BLOCKED_BY_EXISTING_CONTRACT` (promotion needs the frozen protocol's gates) |
| Dashboard / API | `NOT_IMPLEMENTED` |
