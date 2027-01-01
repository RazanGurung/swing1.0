# Integration gaps (missing, unconfirmed or shadow-only)

Separated into genuine missing integrations and missing evidence. Nothing here was repaired; repairs change behaviour and need a separately approved assignment.

## Missing integration (no consumer found in source)
| Producer | Expected consumer | Consequence |
|---|---|---|
| Leverage Exploration | Fusion | Leverage research cannot be changing Fusion's leverage; Fusion prices 1x-20x with its own model |
| LLM Reasoning | Fusion | Reasoning is advisory; it cannot change a decision |
| Trade Economics | Risk & Capital | The intended economics -> risk chain does not exist; economics enters Fusion's EV stage instead |

## Shadow by design
| Producer | Consumer | Note |
|---|---|---|
| Trade Economics | Fusion EV stage | Parameters are supported and default off; the primary portfolio is never changed by the economics engine |

## Read by the code, consumption unconfirmed at runtime
Every connection marked CONFIGURED in `CONNECTION_MATRIX.md`: the consumer reads it, but no publication proves use. The five Fusion inputs (weighting, regime, rehabilitation, risk, execution) become CONSUMPTION_CONFIRMED the moment Ubuntu publishes usage rows with `used > 0`. Knowledge is a known case of read-but-unused: it fails open when its policy is missing or stale.

## Not traced to a conclusion
Research questions -> corrections, corrections -> replay, replay -> shadow, promotion -> knowledge, market data -> regime. These were not followed to a reader or writer in this audit and are drawn as unknown, not as connected.

## Learning-loop gaps already documented elsewhere
Forecast accountability feeding rehabilitation, harm detection on the Fusion financial comparison, and independent specialist portfolios are not built (see `docs/unified-v3/ACCEPTANCE_MATRIX.md`).

## Update after the production reconciliation
- Specialist feedback (c31) is absent from the deployed rehabilitation release: an integration gap in production, present in this branch.
- Risk and execution were available on many decisions but the decision processing never reached them: connected is not consulted.
- Weighting had no eligible champion; its ablation differences reflect the conservative baseline, not a working component.
- Knowledge was consulted with an empty policy; promotion findings are not active knowledge.
- Correction pipeline: paired replay operates; standard experiment requests are capability-blocked; replay-to-shadow transfer is unproven; no validated improvement exists.
