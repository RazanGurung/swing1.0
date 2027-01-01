# Historical experiment contract

`promotionlab/evolution/experiment.py`, tables `ev_experiment_requests` and `ev_experiment_results` (migration 4, append-only).

Flow: `validate` -> `assess` -> register request -> execute -> record result. Identity is a digest of what is asked, so a duplicate returns the recorded result and never re-executes. A request registered but unfinished is recovered, not repeated.

Refused before registration: any window touching the sealed holdout (start 123894); leverage above 20; a training cutoff after the evaluation cutoff (future information); an unknown origin class. Candle-based settlement is labelled CANDLE_BOUNDED_ESTIMATE and unconfirmable; a request that needs execution-grade evidence is not satisfied by candles and the level is never lowered silently. Every stored response has `promotion_eligible=False` and `authorises_production=False`, forced by `normalise` whatever an executor returns.

Not built: an executor connecting this registry to replay-lab. The contract is complete; running real experiments through it is NOT_IMPLEMENTED.
