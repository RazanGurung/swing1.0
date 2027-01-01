# Promotion and rollback

* A proposal-derived Fusion challenger runs in its own shadow portfolio. It cannot touch the primary portfolio, Central, the frozen baseline or any real-money control.
* When the independent evaluator reports `VALIDATED_IMPROVEMENT` with the frozen minimums, the candidate becomes `PROMOTION_ELIGIBLE` (stage `AWAITING_AUTHORIZATION`) and nothing else happens. **Promotion of correction-derived challengers is not enabled in this release.** It requires the `correction_promotion_authorised` flag, set by a person.
* With that flag, promotion switches the Fusion paper `primary_portfolio_id`; the previous primary keeps running for comparison.
* Monitoring compares the promoted primary with its predecessor. `FUSION_UNDERPERFORMING` over the frozen minimum matched decisions rolls back automatically and records `PROMOTED` before `ROLLED_BACK` even when both fall within one synchronisation interval.
* Verified end to end on synthetic evidence by `fusion-lab/tests/test_e2e_correction.py` (rejection, duplicate recognition, validation without self-promotion, authorised promotion, deterioration, rollback). The evaluator reports in that test are fixtures; real prospective evidence cannot be accelerated.
