# Limitations

| Item | Status |
|---|---|
| Status reconciliation, reach screen, discovery, process scan, lifecycle contract | COMPLETE_AND_TESTED on synthetic fixtures; never run on production data |
| Duplicate evidence (`evidence.py`, m005 `ev_evidence_quarantine`) | COMPLETE_AND_TESTED; applied at ingestion (`CampaignV1`) and inside the adaptive learner; conflicting versions are all quarantined with a reason |
| Model accountability adapter (`memberarchive.py`) | COMPLETE_AND_TESTED against a real replay-produced Fusion DB (`fusion_decision_inputs`); NOT run on the real V1/V2 archives. The V1 weekly-JSON selection format was not visible: `selection_batches` reads a recognised `selection` field or returns UNAVAILABLE with a reason |
| Historical experiment registry | COMPLETE_AND_TESTED |
| Automatic bounded executor (`executor.py`) | COMPLETE_AND_TESTED on synthetic worlds through the real replay engine and Fusion; never run on a real archive |
| Autonomous cycle (`autonomy.py`, run by `promotionlab tick`) | COMPLETE_AND_TESTED synthetically; OFF by default (meta `autonomy_enabled`, a human switch); never run on Ubuntu |
| 7 comparison configurations (`replaylab/variants.py`) | COMPLETE_AND_TESTED; a configuration that cannot be built reports CANDIDATES_UNAVAILABLE, never a silent fallback |
| Rehabilitation lifecycle reconciliation (`rehab.py`) | COMPLETE_AND_TESTED against the rehab-lab source rules; the real model-id format is unverified (matching is by `models.asset`); a missing rehab DB means "no models", an unreadable one means wait |
| Optional LLM reasoning for questions | NOT_IMPLEMENTED (deferred) |
| Stateful replay on a real archive | UNTESTABLE_WITH_CURRENT_DATA locally (no archive) |
| Ubuntu deployment, production integration | not done, by instruction |
| Any scientifically established improvement | none; nothing here claims one |

Discovery produces associations; correlated sources are not independent evidence; candle-bounded results are estimates, never confirmation.

## Known limits of the autonomous cycle

- Replication measures the directional following-return of a group versus the rest. It is a proxy, not a financial result.
- Only asset, forecast_direction, utc_block and day_type are replay-evaluable; other discovery dimensions give REQUIRES_NEW_CAPABILITY.
- A Decision Evaluation question is not closed by these results (DE's database is not writable from promotion-lab). Closure is recorded in promotion-lab `ev_memory`; a DE-side reader is NOT_IMPLEMENTED.
- A global-parameter correction can harm assets outside the discovered group (it did in testing); the experiment measures this and the failure is remembered.
- A retained correction needs at least 20 independent differing opportunities and an interval above zero; both are unchanged defaults. A retained result is a hypothesis for prospective shadow only and is never promotion-eligible.
- Everything above was exercised on synthetic worlds that we planted. This shows that the machinery works, never that JEV can find real edge.
