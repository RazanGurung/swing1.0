# Autonomy verification

What the local tests show: given recorded evidence and no further instruction, the pipeline discovers a planted weakness that no template names, writes competing explanations, screens proposals for reachability, records a first correction that has no behavioural effect, and generates a different second experiment whose result is TRY_ALTERNATIVE_EXPLANATION, with lineage kept and no production change (`tests/test_experiment.py`, lifecycle rehearsal; `tests/test_discovery_flow.py`).

What they do not show: that JEV finds real weaknesses, or improves. Every population is synthetic, and the planted structure was written by us. The 14 audited failures are used as regression fixtures; because they were discussed at length, reproducing them is not evidence of independence. Independence needs unseen cases supplied by Codex.

Measurements for the acceptance campaign (Codex): discovery independence, research independence, correction independence, learning independence, financial improvement on unseen evidence. An outcome of "no reliable improvement" is acceptable.
