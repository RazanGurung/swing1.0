# Economics and risk (c13, c14, c15, c17)

- **c13** economics to Fusion: implemented in source (`is_economics_params`), default off, deployed presence unverified. Unchanged.
- **c14** economics to risk: classified NOT_REQUIRED_BY_DESIGN. Fusion prices each alternative itself. This is a recommendation for the owner to confirm, not a decision.
- **c15** risk to Fusion: exists; risk may only lower the leverage cap. Unchanged.
- **c17** execution to Fusion: exists; the pre-decision timing modules (`fusion_predecision.py`, `pre/`) are preserved and were not touched.

The expected-value gate was **not** relaxed to increase trading. No code changed in this area.
